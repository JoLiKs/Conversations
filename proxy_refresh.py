#!/usr/bin/env python3
"""Refill and re-validate the proxy pool used for Cursor API calls.

The server sits in a region Cursor refuses, so every Cursor call goes through
proxy_rotator.py, which picks upstreams from data/proxy_pool.json. This script
(run by cproxy-refresh.timer) keeps that file filled with proxies that really
reach the Cursor API: TLS with certificate verification on, and the API key
accepted from that egress (no "not available in your region").

Candidates: local Tor SOCKS circuits (if Tor runs) and public free proxy lists.
"""
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
POOL_PATH = os.path.join(DATA_DIR, "proxy_pool.json")
BAD_PATH = os.path.join(DATA_DIR, "proxy_bad.json")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")

TARGET = int(os.environ.get("CPROXY_TARGET", "8"))       # keep at least this many
MIN_OK = int(os.environ.get("CPROXY_MIN_OK", "5"))       # below this, scrape lists
MAX_LATENCY = float(os.environ.get("CPROXY_MAX_LATENCY", "6"))
SCREEN_LIMIT = int(os.environ.get("CPROXY_SCREEN_LIMIT", "900"))
# More than ~40 parallel connects makes the hoster drop new outgoing connections.
WORKERS = int(os.environ.get("CPROXY_WORKERS", "30"))

# Countries Cursor serves poorly or not at all, plus the server's own region.
EXCLUDE = {"RU", "BY", "CN", "IR", "KP", "SY", "CU", "HK", "MO"}

# Tor gives each SOCKS username its own circuit (IsolateSOCKSAuth), so these are
# three independent exits.
LOCAL = [
    ("socks5h://c1:x@127.0.0.1:9050", "tor"),
    ("socks5h://c2:x@127.0.0.1:9050", "tor"),
    ("socks5h://c3:x@127.0.0.1:9050", "tor"),
]
CHECK_URL = "https://api.cursor.com/v0/me"
CHECK_URL2 = "https://api2.cursor.sh/"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def api_key():
    return (load_json(SETTINGS_PATH, {}).get("cursor_api_key") or os.environ.get("CURSOR_API_KEY") or "").strip()


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def norm(url):
    url = url.strip()
    if url.startswith("socks5://"):
        url = "socks5h://" + url[len("socks5://"):]
    return url


def gather():
    """Return {url: {"country": cc or "", "source": name}} from public lists."""
    out = {}

    def add(url, cc, src):
        url = norm(url)
        if not re.match(r"^(http|socks5h)://\d{1,3}(\.\d{1,3}){3}:\d{2,5}$", url):
            return
        cc = (cc or "").upper()
        if cc in EXCLUDE:
            return
        if url not in out or (cc and not out[url]["country"]):
            out[url] = {"country": cc, "source": src}

    try:
        d = json.loads(fetch("https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&proxy_format=protocolipport&format=json"))
        for p in d.get("proxies", []):
            if p.get("protocol") in ("http", "socks5") and p.get("alive", True):
                add(p.get("proxy", ""), (p.get("ip_data") or {}).get("countryCode"), "proxyscrape")
    except Exception as e:
        log("proxyscrape failed:", e)
    try:
        for page in (1, 2):
            d = json.loads(fetch(f"https://proxylist.geonode.com/api/proxy-list?limit=500&page={page}&sort_by=lastChecked&sort_type=desc"))
            for p in d.get("data", []):
                for proto in p.get("protocols", []):
                    if proto in ("http", "https", "socks5"):
                        scheme = "socks5h" if proto == "socks5" else "http"
                        add(f"{scheme}://{p['ip']}:{p['port']}", p.get("country"), "geonode")
    except Exception as e:
        log("geonode failed:", e)
    for url, scheme, src in (
        ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/all.txt", None, "monosans"),
        ("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt", "socks5h", "speedx"),
        ("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt", "http", "speedx"),
        ("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/all/data.txt", None, "proxifly"),
    ):
        try:
            for line in fetch(url).splitlines():
                line = line.strip()
                if not line:
                    continue
                add(line if scheme is None else f"{scheme}://{line}", "", src)
        except Exception as e:
            log(src, "failed:", e)
    return out


def curl(proxy, url, timeout, key=None):
    """Return (http_code, seconds, body). Certificate verification stays on."""
    args = ["curl", "-s", "-m", str(timeout), "--connect-timeout", str(min(timeout, 6)),
            "-x", proxy, "-w", "\n%{http_code} %{time_total}", "-K", "-", url]
    cfg = ""
    if key:
        cfg = 'user = "%s:"\n' % key.replace('"', "")
    try:
        p = subprocess.run(args, input=cfg, capture_output=True, text=True, timeout=timeout + 5)
    except Exception:
        return 0, 99.0, ""
    body, _, tail = p.stdout.rpartition("\n")
    try:
        code, secs = tail.split()
        return int(code), float(secs), body
    except Exception:
        return 0, 99.0, ""


def screen(proxy):
    """Cheap check without the key: the tunnel works and TLS verifies."""
    code, secs, body = curl(proxy, CHECK_URL, 8)
    if code == 401 and "Invalid User API Key" in body:
        return secs
    return None


def validate(proxy, key):
    """Full check with the key: Cursor accepts this egress (not region-blocked)."""
    code, secs, body = curl(proxy, CHECK_URL, 12, key)
    if code != 200 or "apiKeyName" not in body:
        reason = "region" if "not available in your region" in body else f"http {code}"
        return None, reason
    code2, secs2, _ = curl(proxy, CHECK_URL2, 12)
    if code2 != 200:
        return None, f"api2 http {code2}"
    return round(max(secs, secs2), 2), "ok"


def main():
    key = api_key()
    if not key:
        log("no Cursor API key in settings, nothing to validate")
        return 1
    now = time.time()
    bad = {u: t for u, t in load_json(BAD_PATH, {}).items() if t > now}
    pool = load_json(POOL_PATH, {}).get("proxies", [])
    meta = {p["url"]: p for p in pool}
    meta = {u: e for u, e in meta.items() if e.get("source") not in ("tor", "warp") or u in dict(LOCAL)}
    for url, src in LOCAL:
        meta.setdefault(url, {"url": url, "country": "", "source": src})

    def check(entry):
        url = entry["url"]
        if url in bad:
            return entry, None, "marked bad by rotator"
        lat, reason = validate(url, key)
        return entry, lat, reason

    good = []
    with ThreadPoolExecutor(16) as ex:
        for entry, lat, reason in ex.map(check, list(meta.values())):
            if lat is not None and lat <= MAX_LATENCY:
                entry.update(latency=lat, checked=int(time.time()))
                good.append(entry)
            elif entry["source"] != "tor" or reason != "http 0":
                log("drop", entry["url"], entry.get("source"), reason)
    log(f"revalidated: {len(good)} ok of {len(meta)}")

    if len(good) < MIN_OK or "--full" in sys.argv:
        cands = gather()
        have = {g["url"] for g in good}
        urls = [u for u in cands if u not in have and u not in bad]
        # Known countries first (non-excluded), then unknown ones, random within groups.
        random.shuffle(urls)
        # proxyscrape/geonode entries (checked recently, country known) first.
        urls.sort(key=lambda u: 0 if cands[u]["country"] else 1)
        urls = urls[:SCREEN_LIMIT]
        log(f"screening {len(urls)} public candidates")
        passed = []
        with ThreadPoolExecutor(WORKERS) as ex:
            for i in range(0, len(urls), 150):
                chunk = urls[i:i + 150]
                for u, secs in zip(chunk, ex.map(screen, chunk)):
                    if secs is not None and secs <= MAX_LATENCY:
                        passed.append((secs, u))
                if len(passed) >= TARGET * 3:
                    break
        passed.sort()
        log(f"screen passed: {len(passed)}")
        need = max(TARGET * 2, TARGET - len(good))
        with ThreadPoolExecutor(16) as ex:
            batch = [{"url": u, "country": cands[u]["country"], "source": cands[u]["source"]} for _, u in passed[: need * 3]]
            for entry, lat, reason in ex.map(check, batch):
                if lat is not None and lat <= MAX_LATENCY:
                    entry.update(latency=lat, checked=int(time.time()))
                    good.append(entry)
                else:
                    log("reject", entry["url"], entry["country"] or "??", reason)

    good.sort(key=lambda e: e["latency"])
    save_json(POOL_PATH, {"updated": int(time.time()), "proxies": good})
    log(f"pool: {len(good)} proxies:", ", ".join(f"{e['url']} {e['country'] or '??'} {e['latency']}s" for e in good[:12]))
    return 0 if good else 2


if __name__ == "__main__":
    sys.exit(main())
