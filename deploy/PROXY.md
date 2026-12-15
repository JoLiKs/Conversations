# Cursor calls through proxies

The server's region is sometimes refused by Cursor ("not available in your region").
All Cursor SDK traffic therefore goes through free proxies outside that region:

- `proxy_rotator.py` – local CONNECT proxy on 127.0.0.1:18080 (`cproxy-rotator.service`).
  Each SDK bridge names its slot in the proxy URL; every slot gets its own upstream,
  so parallel interviews use different proxies. A tunnel that fails to open moves to
  the next upstream at once.
- `proxy_pool.py` – starts one SDK bridge per slot (4) with HTTPS_PROXY set only for
  the bridge, and wraps every Cursor call (`with_failover`): on a region refusal, a
  network error, a failed run or an upstream silent for 30 s it drops that upstream,
  restarts the slot's bridge and repeats the call (up to 4 attempts, 165 s total).
  If nothing works, the app shows the maintenance message.
- `proxy_refresh.py` – `cproxy-refresh.timer`, every 4 minutes: re-checks the pool with
  the real key (TLS verification on, region accepted) and refills it from Tor circuits
  and public lists. Pool: `data/proxy_pool.json`, temporary bans: `data/proxy_bad.json`
  (not in git).
- Tor: `apt install tor obfs4proxy snowflake-client`, then append
  `torrc-conversation.conf` to /etc/tor/torrc.

Install the units from this folder into /etc/systemd/system, then
`systemctl enable --now cproxy-rotator cproxy-refresh.timer`.
