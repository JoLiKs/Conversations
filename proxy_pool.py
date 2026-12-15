"""Route Cursor SDK traffic through the local proxy rotator, with failover.

Cursor refuses the server's own region ("not available in your region"). The
SDK makes its real API calls from a Node bridge subprocess, so each bridge is
started with HTTPS_PROXY pointing at proxy_rotator.py on 127.0.0.1. Only the
bridges get these variables: the rest of the app talks to the network directly.

There are SLOTS bridges, one per concurrent call. Each one names its slot in
the proxy URL, and the rotator gives every slot its own upstream, so parallel
interviews are spread over different free proxies.

with_failover() runs one Cursor call on a free slot. On a region refusal, a
proxy/network error, a failed run or a dead upstream (silent tunnel and
failing fresh TLS probes through it) it tells the rotator to drop that upstream,
restarts the slot's bridge and retries the same call through the next one,
within a time budget. If every attempt fails it raises CursorUnavailable,
which the app turns into the maintenance response.
"""
import json
import logging
import os
import queue
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import quote

log = logging.getLogger("proxy_pool")

ROTATOR_URL = os.environ.get("CPROXY_URL", "http://127.0.0.1:18080")
ENABLED = os.environ.get("CPROXY_DISABLE", "") != "1"
SLOTS = int(os.environ.get("CPROXY_SLOTS", "4"))
MAX_ATTEMPTS = int(os.environ.get("CPROXY_ATTEMPTS", "4"))
# Silence alone is normal (the model may think for a minute before the first
# byte of a long JSON). After PROBE_AFTER seconds of silence the rotator probes
# the slot's upstream with a fresh TLS handshake; two failed probes in a row
# mean the upstream is dead and the call moves on.
PROBE_AFTER = float(os.environ.get("CPROXY_PROBE_AFTER", "20"))
PROBE_EVERY = float(os.environ.get("CPROXY_PROBE_EVERY", "10"))
PROBE_FAILS = int(os.environ.get("CPROXY_PROBE_FAILS", "2"))
DEADLINE = float(os.environ.get("CPROXY_DEADLINE", "165"))           # gunicorn --timeout is 180

_EXEC = ThreadPoolExecutor(max_workers=SLOTS * 3, thread_name_prefix="cursor-call")
_tls = threading.local()
_free = queue.Queue()
_clients = {}
_clients_lock = threading.Lock()
_installed = False


class CursorUnavailable(RuntimeError):
    """Cursor could not be reached through any proxy."""


class CursorRunError(RuntimeError):
    """A run ended with status error/cancelled/expired and no text."""


_REGION_MARKERS = ("not available in your region",)
_TRANSPORT_MARKERS = (
    "fetch failed", "econnreset", "econnrefused", "etimedout", "ehostunreach",
    "enetunreach", "eai_again", "socket hang up", "proxy", "tunnel", "bad gateway",
    "502", "503", "service unavailable", "unavailable", "deadline", "timed out",
    "timeout", "network", "tls", "certificate", "connection", "stream",
)
_NOT_TRANSPORT = ("already has active run", "agent not found", "invalid user api key")


def _chain(exc):
    seen = set()
    cur = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        yield cur
        cur = cur.__cause__ or cur.__context__


def is_region_error(exc) -> bool:
    return any(m in str(e).lower() for e in _chain(exc) for m in _REGION_MARKERS)


def is_cursor_unavailable(exc) -> bool:
    """True when the app should show maintenance (not blame the key or the user)."""
    return any(isinstance(e, CursorUnavailable) for e in _chain(exc)) or is_region_error(exc)


def should_rotate(exc) -> bool:
    """Errors a different egress can fix."""
    if any(m in str(e).lower() for e in _chain(exc) for m in _NOT_TRANSPORT):
        return False
    for e in _chain(exc):
        if isinstance(e, (CursorRunError, TimeoutError, ConnectionError)):
            return True
        names = {c.__name__ for c in type(e).__mro__}
        if names & {"NetworkError", "APITimeoutError", "InternalServerError"}:
            return True
        text = str(e).lower()
        if any(m in text for m in _REGION_MARKERS + _TRANSPORT_MARKERS):
            return True
    return False


def _proxy_url(slot: str) -> str:
    scheme, _, rest = ROTATOR_URL.partition("://")
    return f"{scheme}://{slot}:x@{rest}"


def install() -> None:
    """Make every cursor-sdk bridge use the rotator, and calls use slot clients."""
    global _installed
    if _installed or not ENABLED:
        return
    from cursor_sdk import _agent, _bridge

    original_env = _bridge._bridge_subprocess_env

    def _env_with_proxy():
        env = dict(original_env())
        env["HTTPS_PROXY"] = env["https_proxy"] = _proxy_url(getattr(_tls, "slot", None) or "default")
        env.pop("HTTP_PROXY", None)
        env.pop("http_proxy", None)
        env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost,::1"
        env["NODE_USE_ENV_PROXY"] = "1"
        return env

    _bridge._bridge_subprocess_env = _env_with_proxy

    original_default = _agent._default_client

    def _slot_or_default():
        client = getattr(_tls, "client", None)
        return client if client is not None else original_default()

    _agent._default_client = _slot_or_default
    for i in range(1, SLOTS + 1):
        _free.put(f"s{i}")
    _installed = True


def _client_for(slot: str):
    from cursor_sdk import Client

    with _clients_lock:
        client = _clients.get(slot)
        if client is None:
            prev = getattr(_tls, "slot", None)
            _tls.slot = slot
            try:
                client = Client.launch_bridge(workspace=os.getcwd())
            finally:
                _tls.slot = prev
            _clients[slot] = client
        return client


def _reset_client(slot: str) -> None:
    """Kill the slot's bridge: aborts calls stuck in it; relaunched on next use."""
    with _clients_lock:
        client = _clients.pop(slot, None)
    if client is not None:
        threading.Thread(target=_close_quietly, args=(client,), daemon=True).start()


def _close_quietly(client):
    try:
        client.close()
    except Exception:
        pass


def _get(path: str, timeout: float = 3):
    with urllib.request.urlopen(ROTATOR_URL + path, timeout=timeout) as r:
        return json.loads(r.read())


def claim(slot: str) -> dict:
    return _get("/_claim?slot=" + quote(slot))


def probe(slot: str) -> dict:
    return _get("/_probe?slot=" + quote(slot), timeout=15)


def status(slot: str = "") -> dict:
    return _get("/_status" + ("?slot=" + quote(slot) if slot else ""))


def rotate(reason: str, slot: str = "", used: str = "") -> None:
    if not ENABLED:
        return
    try:
        url = f"{ROTATOR_URL}/_rotate?slot={quote(slot)}&from={quote(used)}&reason={quote(reason[:180])}"
        with urllib.request.urlopen(urllib.request.Request(url, method="POST", data=b""), timeout=3) as r:
            log.warning("proxy rotated [%s] (%s): %s", slot, reason[:120], r.read()[:200].decode("utf-8", "replace"))
    except Exception as e:
        log.error("proxy rotate failed (%s): %s", reason[:120], e)


def _run_in_slot(fn, slot):
    _tls.slot = slot
    _tls.client = _client_for(slot)
    try:
        return fn()
    finally:
        _tls.client = None
        _tls.slot = None


def current_slot() -> str:
    return getattr(_tls, "slot", None) or ""


def with_failover(fn, label: str):
    """Run fn() on a free slot; on errors another proxy can fix, rotate and retry."""
    if not ENABLED:
        return fn()
    start = time.monotonic()
    try:
        slot = _free.get(timeout=max(1.0, DEADLINE - 30))
    except queue.Empty:
        raise CursorUnavailable(f"{label}: all {SLOTS} proxy slots busy")
    try:
        last = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            remaining = DEADLINE - (time.monotonic() - start)
            if remaining < 8:
                break
            try:
                used = claim(slot).get("current") or ""
            except Exception:
                used = ""
            t0 = time.monotonic()
            fut = _EXEC.submit(_run_in_slot, fn, slot)
            stalled = None
            max_idle = 0.0
            probe_fails = 0
            last_probe = 0.0
            while True:
                done, _ = wait([fut], timeout=2)
                if done:
                    try:
                        result = fut.result()
                    except Exception as e:
                        if not should_rotate(e):
                            raise
                        last = e
                        log.warning("%s [%s] attempt %d failed (%s: %s)", label, slot, attempt, type(e).__name__, str(e)[:200])
                        break
                    if attempt > 1:
                        log.warning("%s [%s] succeeded on attempt %d after %.1fs", label, slot, attempt, time.monotonic() - start)
                    if max_idle >= 10:
                        log.warning("%s [%s] done in %.1fs, longest upstream silence %.0fs", label, slot, time.monotonic() - t0, max_idle)
                    return result
                elapsed = time.monotonic() - t0
                if elapsed > remaining:
                    stalled = f"no answer in {elapsed:.0f}s"
                else:
                    try:
                        idle = status(slot).get("idle")
                    except Exception:
                        idle = None
                    if idle is not None:
                        max_idle = max(max_idle, min(idle, elapsed))
                        if idle < PROBE_AFTER:
                            probe_fails = 0
                        elif time.monotonic() - last_probe >= PROBE_EVERY:
                            last_probe = time.monotonic()
                            try:
                                pr = probe(slot)
                            except Exception as e:
                                pr = {"ok": False, "error": str(e)}
                            if pr.get("ok"):
                                probe_fails = 0
                            else:
                                probe_fails += 1
                                log.warning("%s [%s] probe failed after %.0fs silence: %s", label, slot, idle, pr.get("error"))
                                if probe_fails >= PROBE_FAILS:
                                    stalled = f"upstream silent for {idle:.0f}s and probes fail"
                if stalled:
                    last = TimeoutError(f"{label}: {stalled}")
                    log.warning("%s [%s] attempt %d stalled (%s)", label, slot, attempt, stalled)
                    break
            try:
                used = status(slot).get("current") or used
            except Exception:
                pass
            rotate(f"{label}: {type(last).__name__}: {str(last)[:120]}", slot, used)
            _reset_client(slot)
        raise CursorUnavailable(f"{label}: Cursor unreachable through proxies: {last}") from last
    finally:
        _free.put(slot)
