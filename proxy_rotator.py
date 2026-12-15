#!/usr/bin/env python3
"""Local HTTP CONNECT proxy with upstream failover, only for Cursor API calls.

Cursor refuses this server's region, so each cursor-sdk bridge (a Node
subprocess, see proxy_pool.py) is started with
HTTPS_PROXY=http://<slot>:x@127.0.0.1:18080. The slot name arrives in
Proxy-Authorization and every slot gets its own upstream from
data/proxy_pool.json (filled by proxy_refresh.py), spread so that parallel
calls do not all hang on one slow free proxy. If an upstream cannot open a
tunnel, the next one is tried at once, inside the same CONNECT.

Control endpoints (only from 127.0.0.1):
  POST /_rotate?slot=s1&from=<upstream>&reason=...
        mark that upstream bad, close its tunnels; every slot that used it
        moves to another one (the app calls this on a region refusal,
        a network error or a stalled call)
  GET  /_claim?slot=s1   the app is about to use an idle slot: give it its
                          own upstream if it shares one while a free one exists
  GET  /_probe?slot=s1   fresh TLS handshake to Cursor through the slot's
                          upstream (tells a dead upstream from a slow answer)
  GET  /_status[?slot=s1]
        JSON: the slot's upstream, seconds since it last received data,
        open tunnels; pool sizes
"""
import asyncio
import base64
import ipaddress
import json
import logging
import os
import ssl
import struct
import subprocess
import time
from urllib.parse import parse_qs, urlsplit

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
POOL_PATH = os.environ.get("CPROXY_POOL", os.path.join(DATA_DIR, "proxy_pool.json"))
BAD_PATH = os.environ.get("CPROXY_BAD", os.path.join(DATA_DIR, "proxy_bad.json"))
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = int(os.environ.get("CPROXY_PORT", "18080"))
CONNECT_TIMEOUT = float(os.environ.get("CPROXY_CONNECT_TIMEOUT", "8"))
MAX_TRIES = int(os.environ.get("CPROXY_MAX_TRIES", "6"))
REFILL_UNIT = os.environ.get("CPROXY_REFILL_UNIT", "cproxy-refresh.service")
LOW_WATER = 3            # fewer live upstreams than this: start a refill at once
BAD_TTL_CONNECT = 300    # upstream could not open a tunnel
BAD_TTL_ROTATE = 1800    # app reported region refusal / failure / stall through it
ALLOWED_PORTS = {443}
PROBE_TIMEOUT = float(os.environ.get("CPROXY_PROBE_TIMEOUT", "10"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("cproxy")


class Pool:
    def __init__(self):
        self.mtime = 0.0
        self.entries = []
        self.bad = {}
        self.slot_up = {}     # slot -> upstream url
        self.last_rx = {}     # slot -> time data last came from the upstream
        self.open = {}        # slot -> open tunnels
        self.slot_tunnels = {}  # slot -> set of writers (to move an idle slot)
        self.tunnels = {}     # upstream url -> set of writers
        self._last_refill = 0.0
        try:
            with open(BAD_PATH, encoding="utf-8") as f:
                now = time.time()
                self.bad = {u: t for u, t in json.load(f).items() if t > now}
        except Exception:
            self.bad = {}

    def _save_bad(self):
        tmp = BAD_PATH + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.bad, f)
            os.replace(tmp, BAD_PATH)
        except Exception as e:
            log.warning("cannot save bad list: %s", e)

    def reload(self):
        try:
            m = os.path.getmtime(POOL_PATH)
        except OSError:
            return
        if m == self.mtime:
            return
        try:
            with open(POOL_PATH, encoding="utf-8") as f:
                self.entries = [p["url"] for p in json.load(f).get("proxies", [])]
            self.mtime = m
            log.info("pool reloaded: %d upstreams", len(self.entries))
        except Exception as e:
            log.warning("pool reload failed: %s", e)

    def request_refill(self):
        now = time.time()
        if not REFILL_UNIT or now - self._last_refill < 60:
            return
        self._last_refill = now
        log.warning("few live upstreams left, starting %s", REFILL_UNIT)
        try:
            subprocess.Popen(["systemctl", "start", "--no-block", REFILL_UNIT],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            log.warning("cannot start refill: %s", e)

    def alive(self):
        self.reload()
        now = time.time()
        self.bad = {u: t for u, t in self.bad.items() if t > now}
        live = [u for u in self.entries if u not in self.bad]
        if len(live) < LOW_WATER:
            self.request_refill()
        return live

    def candidates(self, slot):
        """Upstreams to try for this slot, best first."""
        live = self.alive()
        if not live:
            # Everything is marked bad: still try them, soonest-to-expire first.
            return sorted((u for u in self.entries if u in self.bad), key=lambda u: self.bad[u])
        mine = self.slot_up.get(slot)
        if mine in live:
            return [mine] + [u for u in live if u != mine]
        # Least-shared upstream first (pool order = latency order breaks ties).
        load = {u: 0 for u in live}
        for s, u in self.slot_up.items():
            if s != slot and u in load:
                load[u] += 1
        return sorted(live, key=lambda u: (load[u], live.index(u)))

    def claim(self, slot):
        """Called by the app when a slot is idle (no call in flight on it).

        Moves the slot to its own upstream if it shares one with another slot
        while a free live upstream exists, or if its upstream left the pool.
        Only this idle slot's tunnels are closed; the bridge reconnects.
        """
        live = self.alive()
        mine = self.slot_up.get(slot)
        if not live:
            return mine
        load = {u: 0 for u in live}
        for s, u in self.slot_up.items():
            if s != slot and u in load:
                load[u] += 1
        best = min(live, key=lambda u: (load[u], live.index(u)))
        if mine in live and not (load[mine] > 0 and load[best] == 0):
            return mine
        self.slot_up[slot] = best
        closed = 0
        for w in list(self.slot_tunnels.pop(slot, ())):
            try:
                w.close()
                closed += 1
            except Exception:
                pass
        log.info("slot %s moved %s -> %s (closed %d idle tunnels)", slot, mine, best, closed)
        return best

    def mark_bad(self, url, ttl, reason):
        if not url:
            return
        self.bad[url] = time.time() + ttl
        self._save_bad()
        for s in [s for s, u in self.slot_up.items() if u == url]:
            del self.slot_up[s]
        log.warning("upstream %s marked bad for %ds: %s", url, ttl, reason)
        for w in list(self.tunnels.pop(url, ())):
            try:
                w.close()
            except Exception:
                pass


POOL = Pool()


async def _read_http_head(reader):
    return await reader.readuntil(b"\r\n\r\n")


async def open_upstream(url, host, port):
    u = urlsplit(url)
    reader, writer = await asyncio.open_connection(u.hostname, u.port)
    try:
        if u.scheme == "http":
            req = f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n"
            if u.username:
                cred = base64.b64encode(f"{u.username}:{u.password or ''}".encode()).decode()
                req += f"Proxy-Authorization: Basic {cred}\r\n"
            writer.write((req + "\r\n").encode())
            await writer.drain()
            head = await _read_http_head(reader)
            status = head.split(b"\r\n", 1)[0].split()
            if len(status) < 2 or status[1] != b"200":
                raise ConnectionError(f"upstream CONNECT refused: {head[:60]!r}")
        elif u.scheme in ("socks5", "socks5h"):
            writer.write(b"\x05\x01\x02" if u.username else b"\x05\x01\x00")
            await writer.drain()
            ver, method = await reader.readexactly(2)
            if ver != 5 or method not in (0, 2):
                raise ConnectionError("socks5 method rejected")
            if method == 2:
                un, pw = (u.username or "").encode(), (u.password or "").encode()
                writer.write(b"\x01" + bytes([len(un)]) + un + bytes([len(pw)]) + pw)
                await writer.drain()
                if (await reader.readexactly(2))[1] != 0:
                    raise ConnectionError("socks5 auth failed")
            hb = host.encode()
            writer.write(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + struct.pack(">H", port))
            await writer.drain()
            rep = await reader.readexactly(4)
            if rep[1] != 0:
                raise ConnectionError(f"socks5 connect failed code {rep[1]}")
            if rep[3] == 1:
                await reader.readexactly(6)
            elif rep[3] == 4:
                await reader.readexactly(18)
            else:
                ln = (await reader.readexactly(1))[0]
                await reader.readexactly(ln + 2)
        else:
            raise ConnectionError(f"unsupported upstream scheme {u.scheme}")
        return reader, writer
    except Exception:
        writer.close()
        raise


async def probe(slot):
    """Open a fresh TLS connection to Cursor through the slot's upstream.

    Silence on a tunnel is normal while the model thinks; a failed probe is
    what tells a dead upstream from a slow answer.
    """
    url = POOL.slot_up.get(slot)
    if not url:
        return {"ok": False, "error": "slot has no upstream"}
    t = time.time()
    try:
        async def _go():
            r, w = await open_upstream(url, "api2.cursor.sh", 443)
            try:
                await w.start_tls(ssl.create_default_context(), server_hostname="api2.cursor.sh")
            finally:
                w.close()
        await asyncio.wait_for(_go(), PROBE_TIMEOUT)
        return {"ok": True, "upstream": url, "ms": int((time.time() - t) * 1000)}
    except Exception as e:
        return {"ok": False, "upstream": url, "error": f"{type(e).__name__}: {e}"[:200]}


async def pipe(src, dst, slot=None):
    try:
        while True:
            data = await src.read(65536)
            if not data:
                break
            if slot is not None:
                POOL.last_rx[slot] = time.time()
            dst.write(data)
            await dst.drain()
    except Exception:
        pass
    finally:
        try:
            dst.close()
        except Exception:
            pass


def _respond(writer, code, text, body=b"", ctype="text/plain"):
    writer.write(
        f"HTTP/1.1 {code} {text}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body
    )


def _slot_from_head(head: bytes) -> str:
    for raw in head.split(b"\r\n")[1:]:
        name, _, value = raw.partition(b":")
        if name.strip().lower() == b"proxy-authorization":
            parts = value.strip().split(None, 1)
            if len(parts) == 2 and parts[0].lower() == b"basic":
                try:
                    return base64.b64decode(parts[1]).decode("utf-8", "replace").split(":", 1)[0][:32] or "default"
                except Exception:
                    pass
    return "default"


def _status(slot=None):
    live = POOL.alive()
    out = {"alive": len(live), "pool": len(POOL.entries), "bad": len(POOL.bad),
           "slots": dict(POOL.slot_up)}
    if slot:
        cands = POOL.candidates(slot)
        last = POOL.last_rx.get(slot)
        out.update(slot=slot, current=POOL.slot_up.get(slot) or (cands[0] if cands else None),
                   idle=round(time.time() - last, 1) if last else None, tunnels=POOL.open.get(slot, 0))
    return out


async def handle(reader, writer):
    peer = writer.get_extra_info("peername")
    try:
        if not peer or not ipaddress.ip_address(peer[0]).is_loopback:
            writer.close()
            return
        head = await asyncio.wait_for(_read_http_head(reader), 15)
        line = head.split(b"\r\n", 1)[0].decode("latin-1")
        method, target, _ = line.split(" ", 2)
        if method != "CONNECT":
            u = urlsplit(target)
            q = parse_qs(u.query)
            slot = (q.get("slot") or [""])[0][:32]
            if u.path == "/_rotate" and method == "POST":
                reason = (q.get("reason") or ["app"])[0][:200]
                used = (q.get("from") or [""])[0] or POOL.slot_up.get(slot) or ""
                rotated = None
                # Several calls may report the same upstream: only the first counts.
                if used and used not in POOL.bad:
                    POOL.mark_bad(used, BAD_TTL_ROTATE, f"rotate[{slot}]: {reason}")
                    rotated = used
                POOL.slot_up.pop(slot, None)
                _respond(writer, 200, "OK", json.dumps({"rotated_from": rotated, **_status(slot)}).encode(), "application/json")
            elif u.path == "/_claim" and slot:
                cur = POOL.claim(slot)
                _respond(writer, 200, "OK", json.dumps({"current": cur, **_status(slot)}).encode(), "application/json")
            elif u.path == "/_probe" and slot:
                _respond(writer, 200, "OK", json.dumps(await probe(slot)).encode(), "application/json")
            elif u.path == "/_status":
                _respond(writer, 200, "OK", json.dumps(_status(slot)).encode(), "application/json")
            else:
                _respond(writer, 405, "Method Not Allowed")
            await writer.drain()
            writer.close()
            return
        slot = _slot_from_head(head)
        host, _, port_s = target.rpartition(":")
        port = int(port_s)
        if port not in ALLOWED_PORTS or not host:
            _respond(writer, 403, "Forbidden")
            await writer.drain()
            writer.close()
            return
        up = used = None
        for url in POOL.candidates(slot)[:MAX_TRIES]:
            # Reserve before connecting, so slots opening tunnels at the same
            # moment pick different upstreams.
            POOL.slot_up[slot] = url
            try:
                up = await asyncio.wait_for(open_upstream(url, host.strip("[]"), port), CONNECT_TIMEOUT)
                used = url
                break
            except Exception as e:
                POOL.slot_up.pop(slot, None)
                POOL.mark_bad(url, BAD_TTL_CONNECT, f"connect {host} [{slot}]: {type(e).__name__}: {e}")
        if up is None:
            log.error("no upstream could open %s:%d for %s", host, port, slot)
            _respond(writer, 502, "Bad Gateway", b"no working upstream proxy")
            await writer.drain()
            writer.close()
            return
        if getattr(POOL, "_logged", {}).get(slot) != used:
            POOL.__dict__.setdefault("_logged", {})[slot] = used
            log.info("slot %s -> %s", slot, used)
        POOL.slot_up[slot] = used
        ur, uw = up
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        POOL.last_rx[slot] = time.time()
        bucket = POOL.tunnels.setdefault(used, set())
        bucket.update((writer, uw))
        mine = POOL.slot_tunnels.setdefault(slot, set())
        mine.update((writer, uw))
        POOL.open[slot] = POOL.open.get(slot, 0) + 1
        try:
            await asyncio.gather(pipe(reader, uw), pipe(ur, writer, slot))
        finally:
            POOL.open[slot] = max(0, POOL.open.get(slot, 1) - 1)
            bucket.discard(writer)
            bucket.discard(uw)
            mine.discard(writer)
            mine.discard(uw)
    except Exception as e:
        log.debug("client error: %s", e)
        try:
            writer.close()
        except Exception:
            pass


async def main():
    POOL.reload()
    server = await asyncio.start_server(handle, LISTEN_HOST, LISTEN_PORT)
    log.info("listening on %s:%d", LISTEN_HOST, LISTEN_PORT)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
