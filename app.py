import hashlib
import json
import logging
import os
import secrets
import tempfile
import threading
import time
import uuid
from collections import deque
from datetime import timedelta
from typing import Deque, Dict, Optional, Tuple
from urllib.parse import urlsplit

from dotenv import load_dotenv

load_dotenv()

from flask import (
    Blueprint,
    Flask,
    abort,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.middleware.proxy_fix import ProxyFix

from cursor_recruiter import (
    build_debrief_prompt,
    build_resume_prompt,
    build_system_prompt,
    build_turn_prompt,
    fallback_close,
    is_cursor_unavailable,
    is_provider_auth_error,
    normalize_duration,
    opening_message,
    parse_debrief,
    prime_agent,
    quiz_turn,
    recruiter_reply_ok,
    recruiter_turn,
    repair_turn_prompt,
    strip_verdict,
)
from quiz_content import ENGLISH_LEVELS
from quiz_content import QUESTIONS as QUIZ_QUESTIONS
from quiz_content import bank_question_texts as quiz_bank_texts
from quiz_content import build_quiz_explain_prompt
from quiz_content import build_quiz_prompt
from quiz_content import build_quiz_verdict_prompt
from quiz_content import normalize_english_level
from quiz_content import normalize_quiz_count
from quiz_content import normalize_quiz_subject
from quiz_content import parse_quiz
from quiz_content import parse_quiz_explain
from quiz_content import parse_quiz_verdict
from quiz_content import question_count as quiz_question_count
from sheet_content import GROUPS as SHEET_GROUPS
from sheet_content import topic_count as sheet_topic_count

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
LOCKOUTS_PATH = os.path.join(DATA_DIR, "admin_lockouts.json")
BANS_PATH = os.path.join(DATA_DIR, "user_bans.json")
WORKSPACES_DIR = os.path.join(DATA_DIR, "workspaces")

PUBLIC_ORIGIN = "https://ralovich.com"
PUBLIC_URL = PUBLIC_ORIGIN + "/conversation/"
SHEET_URL = PUBLIC_ORIGIN + "/sheet"
QUIZ_URL = PUBLIC_ORIGIN + "/quiz"

ADMIN_SESSIONS_PATH = os.path.join(DATA_DIR, "admin_sessions.json")

# No default: without CONVERSATION_ADMIN_PASSWORD the admin panel is disabled.
ADMIN_PASSWORD = (os.environ.get("CONVERSATION_ADMIN_PASSWORD") or "").strip()
ADMIN_FAIL_LIMIT = 3
ADMIN_FAIL_WINDOW = 24 * 3600
ADMIN_LOCK_SECONDS = 24 * 3600
ADMIN_LOCK_MAX_SECONDS = 30 * 24 * 3600
ADMIN_STRIKE_RESET_SECONDS = 30 * 24 * 3600
ADMIN_GLOBAL_FAIL_LIMIT = 30
ADMIN_GLOBAL_WINDOW = 24 * 3600
ADMIN_SESSION_SECONDS = 7 * 24 * 3600
ADMIN_LOCK_COOKIE = "conversation_admin_lock"
LIVE_SECONDS = 20
THINKING_STALE_SECONDS = 200
KEY_REJECT_TTL = 600
EMPTY_WORKSPACE_MAX_AGE = 3600
log = logging.getLogger("conversation")

LANGUAGES = [
    "Python",
    "JavaScript",
    "TypeScript",
    "Java",
    "Go",
    "C#",
    "Kotlin",
    "PHP",
    "Rust",
    "C++",
    "SQL",
    "SMM",
    "Системный аналитик",
    "Сисадмин",
    "DevOps",
    "English",
]
GRADES = ["Intern", "Junior", "Middle", "Senior", "Lead"]

_settings_lock = threading.Lock()
_state_lock = threading.Lock()
_lockouts_lock = threading.Lock()
_bans_lock = threading.Lock()
_lockouts_cache: Dict[str, dict] = {}
_global_fails: list = []
_lockouts_loaded = False
_admin_sessions_lock = threading.Lock()
_bans_cache: Dict[str, dict] = {}
_bans_loaded = False


def _ensure_data_dir() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(WORKSPACES_DIR, exist_ok=True)


def _normalize_settings(data: dict) -> dict:
    key = str(data.get("cursor_api_key") or "")
    show = data.get("show_sheet")
    return {
        "cursor_api_key": key,
        "show_sheet": bool(show) if show is not None else False,
    }


def load_settings() -> dict:
    _ensure_data_dir()
    with _settings_lock:
        if not os.path.isfile(SETTINGS_PATH):
            return _normalize_settings({})
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                return _normalize_settings({})
            return _normalize_settings(data)
        except (OSError, json.JSONDecodeError):
            return _normalize_settings({})


def save_settings(data: dict) -> None:
    _ensure_data_dir()
    with _settings_lock:
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, SETTINGS_PATH)


def sheet_visible() -> bool:
    return bool(load_settings().get("show_sheet"))


def get_api_key() -> str:
    key = (load_settings().get("cursor_api_key") or "").strip()
    if key:
        return key
    return (os.environ.get("CURSOR_API_KEY") or "").strip()


_key_reject_lock = threading.Lock()
_key_reject: Dict[str, float] = {}
# Persisted so a restart does not forget that the provider rejected the key.
# Only a sha256 fingerprint of the key is stored; a different key never matches.
KEY_STATUS_PATH = os.path.join(DATA_DIR, "key_status.json")
_key_reject_loaded = False


def _key_fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _save_key_reject_locked() -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if not _key_reject:
            if os.path.exists(KEY_STATUS_PATH):
                os.remove(KEY_STATUS_PATH)
            return
        fp, at = next(iter(_key_reject.items()))
        tmp = KEY_STATUS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"rejected_fp": fp, "at": at}, f)
        os.replace(tmp, KEY_STATUS_PATH)
    except OSError:
        log.exception("Could not persist key status")


def _load_key_reject_locked() -> None:
    global _key_reject_loaded
    if _key_reject_loaded:
        return
    _key_reject_loaded = True
    try:
        with open(KEY_STATUS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        fp, at = str(data.get("rejected_fp") or ""), float(data.get("at") or 0)
        if fp and time.time() - at <= KEY_REJECT_TTL:
            _key_reject[fp] = at
        else:
            os.remove(KEY_STATUS_PATH)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError):
        log.exception("Could not read key status")


def mark_key_rejected(key: str) -> None:
    if not key:
        return
    with _key_reject_lock:
        _load_key_reject_locked()
        _key_reject.clear()
        _key_reject[_key_fingerprint(key)] = time.time()
        _save_key_reject_locked()
    log.error("Cursor API rejected the configured key; showing maintenance until it is replaced")


def key_rejected(key: str) -> bool:
    if not key:
        return False
    with _key_reject_lock:
        _load_key_reject_locked()
        if not _key_reject:
            return False
        fp = _key_fingerprint(key)
        at = _key_reject.get(fp)
        if at is None:
            # The key was replaced: forget the old verdict.
            _key_reject.clear()
            _save_key_reject_locked()
            return False
        if time.time() - at > KEY_REJECT_TTL:
            _key_reject.clear()
            _save_key_reject_locked()
            return False
        return True


def usable_api_key() -> str:
    """The key, or "" when it is missing or was just rejected by the provider."""
    key = get_api_key()
    if not key or key_rejected(key):
        return ""
    return key


def req_spoken(state: Optional[dict] = None) -> str:
    if state and state.get("spoken") in ("ru", "en"):
        return state["spoken"]
    data = request.get_json(silent=True) or {}
    value = str(data.get("spoken") or data.get("ui") or "ru").strip().lower()
    return "en" if value == "en" else "ru"


def tr(ru: str, en: str, spoken: str) -> str:
    return en if spoken == "en" else ru


def maintenance_response(spoken: str = "ru"):
    return jsonify(
        {
            "error": tr(
                "Сейчас идут технические работы. Загляните чуть позже.",
                "Maintenance in progress. Please come back a bit later.",
                spoken,
            ),
            "code": "maintenance",
        }
    ), 503


def dash_clean(value):
    """Replace the em dash with the en dash in model output (recursively)."""
    if isinstance(value, str):
        return value.replace("\u2014", "\u2013")
    if isinstance(value, list):
        return [dash_clean(v) for v in value]
    if isinstance(value, dict):
        return {k: dash_clean(v) for k, v in value.items()}
    return value


class RateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: Dict[Tuple[str, str], Deque[float]] = {}

    def hit(self, bucket: str, key: str, limit: int, window: float) -> bool:
        now = time.time()
        with self._lock:
            q = self._hits.get((bucket, key))
            if q is None:
                q = deque()
                self._hits[(bucket, key)] = q
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self._hits) > 20000:
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] > 3600]:
                    self._hits.pop(k, None)
            return True


_limiter = RateLimiter()

# (limit, window seconds) per client IP; values a real candidate never reaches.
RATE_LIMITS = {
    "start": (15, 600),
    "message": (40, 300),
    "current": (120, 300),
    "debrief": (10, 600),
    "quiz_generate": (10, 3600),
    "quiz_explain": (60, 600),
    "quiz_verdict": (10, 600),
}
GLOBAL_START_LIMIT = (300, 3600)


def rate_limited(bucket: str, spoken: str = "ru"):
    limit, window = RATE_LIMITS[bucket]
    if _limiter.hit(bucket, client_ip(), limit, window):
        return None
    return jsonify(
        {
            "error": tr(
                "Слишком много запросов подряд. Подождите несколько минут и попробуйте снова.",
                "Too many requests in a row. Wait a few minutes and try again.",
                spoken,
            ),
            "code": "rate_limited",
        }
    ), 429


def valid_sid(sid: str) -> bool:
    return bool(sid) and len(sid) == 32 and all(c in "0123456789abcdef" for c in sid)


def state_path(sid: str) -> str:
    return os.path.join(WORKSPACES_DIR, sid, "state.json")


def _read_interview_unlocked(sid: str) -> Optional[dict]:
    path = state_path(sid)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _write_interview_unlocked(state: dict) -> None:
    sid = state.get("sid")
    if not sid:
        return
    now = time.time()
    if not state.get("created_at"):
        state["created_at"] = now
    state["updated_at"] = now
    cwd = os.path.join(WORKSPACES_DIR, sid)
    os.makedirs(cwd, exist_ok=True)
    path = state_path(sid)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def load_interview(sid: str) -> Optional[dict]:
    if not valid_sid(str(sid or "")):
        return None
    return _read_interview_unlocked(str(sid))


def save_interview(state: dict) -> None:
    with _state_lock:
        _write_interview_unlocked(state)


def patch_interview(sid: str, **fields) -> Optional[dict]:
    if not valid_sid(sid):
        return None
    with _state_lock:
        state = _read_interview_unlocked(sid)
        if not state:
            return None
        state.update(fields)
        _write_interview_unlocked(state)
        return state


def mutate_interview(sid: str, mutator) -> Optional[dict]:
    if not valid_sid(sid):
        return None
    with _state_lock:
        state = _read_interview_unlocked(sid)
        if not state:
            return None
        mutator(state)
        _write_interview_unlocked(state)
        return state


def current_interview() -> Optional[dict]:
    data = request.get_json(silent=True) or {}
    for candidate in (data.get("sid"), session.get("interview_sid")):
        sid = str(candidate or "")
        if not valid_sid(sid):
            continue
        state = load_interview(sid)
        if state:
            return state
    return None


def _file_mtime(sid: str) -> float:
    try:
        return os.path.getmtime(state_path(sid))
    except OSError:
        return 0.0


def interview_is_live(state: dict, now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    seen = state.get("last_seen")
    try:
        seen_ts = float(seen)
    except (TypeError, ValueError):
        return False
    return (now - seen_ts) <= LIVE_SECONDS


def interview_summary(state: dict, now: Optional[float] = None) -> dict:
    now = time.time() if now is None else now
    messages = state.get("messages") if isinstance(state.get("messages"), list) else []
    preview = ""
    for msg in reversed(messages):
        if isinstance(msg, dict) and (msg.get("text") or "").strip():
            preview = str(msg.get("text") or "").strip().replace("\n", " ")
            if len(preview) > 140:
                preview = preview[:137] + "…"
            break
    created = state.get("created_at")
    updated = state.get("updated_at")
    last_seen = state.get("last_seen")
    try:
        created_ts = float(created) if created is not None else _file_mtime(str(state.get("sid") or ""))
    except (TypeError, ValueError):
        created_ts = _file_mtime(str(state.get("sid") or ""))
    try:
        updated_ts = float(updated) if updated is not None else created_ts
    except (TypeError, ValueError):
        updated_ts = created_ts
    try:
        seen_ts = float(last_seen) if last_seen is not None else None
    except (TypeError, ValueError):
        seen_ts = None
    verdict = state.get("verdict") or None
    status = state.get("status") or ("ended" if verdict else "listening")
    return {
        "sid": state.get("sid"),
        "language": state.get("language") or "",
        "grade": state.get("grade") or "",
        "spoken": state.get("spoken") or "ru",
        "verdict": verdict,
        "status": status,
        "live": interview_is_live(state, now),
        "created_at": created_ts,
        "updated_at": updated_ts,
        "last_seen": seen_ts,
        "message_count": len(messages),
        "preview": preview,
        "ip": state.get("ip") or "",
        "banned": is_user_banned(state.get("ip") or ""),
        "client_stage": state.get("client_stage") or "",
        "duration": state.get("duration") or "fast",
    }


def interview_detail(state: dict) -> dict:
    now = time.time()
    data = interview_summary(state, now)
    messages = []
    for msg in state.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role") or ""
        if role not in ("recruiter", "candidate"):
            continue
        item = {"role": role, "text": str(msg.get("text") or "")}
        ts = msg.get("ts")
        try:
            item["ts"] = float(ts)
        except (TypeError, ValueError):
            pass
        messages.append(item)
    data["messages"] = messages
    return data


def list_interviews() -> list:
    _ensure_data_dir()
    items = []
    now = time.time()
    try:
        names = os.listdir(WORKSPACES_DIR)
    except OSError:
        return []
    for name in names:
        if not valid_sid(name):
            continue
        state = _read_interview_unlocked(name)
        if not state:
            continue
        if not state.get("sid"):
            state["sid"] = name
        items.append(interview_summary(state, now))
    items.sort(key=lambda row: float(row.get("updated_at") or 0), reverse=True)
    return items


def _load_lockouts() -> Dict[str, dict]:
    """Per-IP admin login state, persisted in data/admin_lockouts.json.

    {"ips": {ip: {"fails": n, "last_fail": ts, "until": ts, "strikes": k, "last_lock": ts}},
     "global": [fail timestamps]}
    The old format {ip: until} is still understood.
    """
    global _lockouts_loaded
    if _lockouts_loaded:
        return _lockouts_cache
    try:
        with open(LOCKOUTS_PATH, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            ips = raw.get("ips") if isinstance(raw.get("ips"), dict) else None
            if ips is None:
                ips = {k: v for k, v in raw.items() if k != "global"}
            for ip, rec in ips.items():
                if isinstance(rec, dict):
                    _lockouts_cache[str(ip)] = {
                        "fails": int(rec.get("fails") or 0),
                        "last_fail": float(rec.get("last_fail") or 0),
                        "until": float(rec.get("until") or 0),
                        "strikes": int(rec.get("strikes") or 0),
                        "last_lock": float(rec.get("last_lock") or 0),
                    }
                else:
                    try:
                        until = float(rec)
                    except (TypeError, ValueError):
                        continue
                    _lockouts_cache[str(ip)] = {
                        "fails": 0,
                        "last_fail": 0.0,
                        "until": until,
                        "strikes": 1,
                        "last_lock": until - ADMIN_LOCK_SECONDS,
                    }
            glob = raw.get("global")
            if isinstance(glob, list):
                _global_fails.extend(float(x) for x in glob if isinstance(x, (int, float)))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    _lockouts_loaded = True
    return _lockouts_cache


def _persist_lockouts() -> None:
    _ensure_data_dir()
    now = time.time()
    keep = {}
    for ip, rec in _lockouts_cache.items():
        recent_fail = now - rec.get("last_fail", 0) < ADMIN_FAIL_WINDOW and rec.get("fails", 0) > 0
        locked = rec.get("until", 0) > now
        strike_memory = now - rec.get("last_lock", 0) < ADMIN_STRIKE_RESET_SECONDS and rec.get("strikes", 0) > 0
        if recent_fail or locked or strike_memory:
            keep[ip] = rec
    _lockouts_cache.clear()
    _lockouts_cache.update(keep)
    _global_fails[:] = [ts for ts in _global_fails if now - ts < ADMIN_GLOBAL_WINDOW]
    tmp = LOCKOUTS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"ips": keep, "global": _global_fails}, fh)
    os.replace(tmp, LOCKOUTS_PATH)


def ip_lock_until(ip: str) -> Optional[float]:
    with _lockouts_lock:
        rec = _load_lockouts().get(ip)
        if not rec:
            return None
        until = rec.get("until", 0)
        if until > time.time():
            return until
        return None


def global_lock_until() -> Optional[float]:
    """Too many failed logins from all addresses together: freeze the login form."""
    with _lockouts_lock:
        _load_lockouts()
        now = time.time()
        recent = [ts for ts in _global_fails if now - ts < ADMIN_GLOBAL_WINDOW]
        if len(recent) >= ADMIN_GLOBAL_FAIL_LIMIT:
            recent.sort()
            return recent[len(recent) - ADMIN_GLOBAL_FAIL_LIMIT] + ADMIN_GLOBAL_WINDOW
        return None


def register_login_fail(ip: str) -> Tuple[int, Optional[float]]:
    """Count a failed login. Returns (attempts left, lock deadline or None)."""
    now = time.time()
    with _lockouts_lock:
        _load_lockouts()
        rec = _lockouts_cache.setdefault(
            ip, {"fails": 0, "last_fail": 0.0, "until": 0.0, "strikes": 0, "last_lock": 0.0}
        )
        if now - rec.get("last_fail", 0) > ADMIN_FAIL_WINDOW:
            rec["fails"] = 0
        rec["fails"] = rec.get("fails", 0) + 1
        rec["last_fail"] = now
        _global_fails.append(now)
        until = None
        if rec["fails"] >= ADMIN_FAIL_LIMIT:
            if now - rec.get("last_lock", 0) > ADMIN_STRIKE_RESET_SECONDS:
                rec["strikes"] = 0
            rec["strikes"] = rec.get("strikes", 0) + 1
            duration = min(ADMIN_LOCK_SECONDS * (2 ** (rec["strikes"] - 1)), ADMIN_LOCK_MAX_SECONDS)
            until = now + duration
            rec["until"] = until
            rec["last_lock"] = now
            rec["fails"] = 0
        remaining = max(ADMIN_FAIL_LIMIT - rec["fails"], 0) if until is None else 0
        _persist_lockouts()
    return remaining, until


def clear_login_fails(ip: str) -> None:
    with _lockouts_lock:
        _load_lockouts()
        rec = _lockouts_cache.get(ip)
        if rec:
            rec["fails"] = 0
            _persist_lockouts()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _load_admin_sessions() -> Dict[str, float]:
    try:
        with open(ADMIN_SESSIONS_PATH, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            return {str(k): float(v) for k, v in raw.items() if isinstance(v, (int, float))}
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_admin_sessions(items: Dict[str, float]) -> None:
    _ensure_data_dir()
    tmp = ADMIN_SESSIONS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(items, fh)
    os.replace(tmp, ADMIN_SESSIONS_PATH)


def issue_admin_token() -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _admin_sessions_lock:
        items = {k: v for k, v in _load_admin_sessions().items() if v > now}
        items[_token_hash(token)] = now + ADMIN_SESSION_SECONDS
        _save_admin_sessions(items)
    return token


def admin_token_valid(token: str) -> bool:
    if not token:
        return False
    with _admin_sessions_lock:
        exp = _load_admin_sessions().get(_token_hash(token))
    return bool(exp and exp > time.time())


def revoke_admin_token(token: str) -> None:
    if not token:
        return
    with _admin_sessions_lock:
        items = _load_admin_sessions()
        if items.pop(_token_hash(token), None) is not None:
            _save_admin_sessions(items)


def _load_user_bans() -> Dict[str, dict]:
    global _bans_loaded
    if _bans_loaded:
        return _bans_cache
    try:
        with open(BANS_PATH, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            for ip, meta in raw.items():
                if not ip:
                    continue
                if isinstance(meta, dict):
                    _bans_cache[str(ip)] = meta
                else:
                    _bans_cache[str(ip)] = {"blocked_at": time.time()}
    except (OSError, json.JSONDecodeError):
        pass
    _bans_loaded = True
    return _bans_cache


def _persist_user_bans() -> None:
    _ensure_data_dir()
    tmp = BANS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(_bans_cache, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, BANS_PATH)


def normalize_ip(ip: str) -> str:
    return (ip or "").strip()


def is_bannable_ip(ip: str) -> bool:
    value = normalize_ip(ip)
    return bool(value) and value.lower() not in ("unknown", "none")


def is_user_banned(ip: str) -> bool:
    value = normalize_ip(ip)
    if not value:
        return False
    with _bans_lock:
        return value in _load_user_bans()


def ban_user_ip(ip: str, extra: Optional[dict] = None) -> dict:
    value = normalize_ip(ip)
    if not is_bannable_ip(value):
        raise ValueError("no_ip")
    record = {
        "blocked_at": time.time(),
        "ip": value,
    }
    if extra:
        record.update({k: v for k, v in extra.items() if v not in (None, "")})
    with _bans_lock:
        _load_user_bans()
        _bans_cache[value] = record
        _persist_user_bans()
    return record


def unban_user_ip(ip: str) -> bool:
    value = normalize_ip(ip)
    with _bans_lock:
        _load_user_bans()
        if value not in _bans_cache:
            return False
        _bans_cache.pop(value, None)
        _persist_user_bans()
    return True


def attach_client_ip(state: dict) -> None:
    ip = normalize_ip(client_ip())
    if not ip or ip.lower() in ("unknown", "none"):
        return
    existing = normalize_ip(state.get("ip") or "")
    if not existing or existing.lower() in ("unknown", "none"):
        state["ip"] = ip


def list_user_bans() -> list:
    with _bans_lock:
        items = list(_load_user_bans().values())
    items.sort(key=lambda row: float(row.get("blocked_at") or 0), reverse=True)
    return items


def password_matches(given: str) -> bool:
    left = given.encode("utf-8")
    right = ADMIN_PASSWORD.encode("utf-8")
    if len(left) != len(right):
        secrets.compare_digest(right, right)
        return False
    return secrets.compare_digest(left, right)


def client_ip() -> str:
    # nginx overwrites X-Forwarded-For with $remote_addr and ProxyFix (1 hop) turns it
    # into remote_addr. Client-supplied CF-Connecting-IP / True-Client-IP are ignored.
    return request.remote_addr or "unknown"


SECRET_KEY = (os.environ.get("CONVERSATION_SECRET_KEY") or "").strip()
if not SECRET_KEY:
    logging.basicConfig()
    log.critical("CONVERSATION_SECRET_KEY is not set (.env). Refusing to start without a session secret.")
    raise RuntimeError("CONVERSATION_SECRET_KEY is not set")

app = Flask(__name__)
app.config["SECRET_KEY"] = SECRET_KEY
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("CONVERSATION_COOKIE_SECURE", "1") != "0"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(seconds=ADMIN_SESSION_SECONDS)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=0, x_port=0, x_prefix=0)

CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    # favicon: ralovich.com/favicon.ico redirects to the main site ralovich.by
    "img-src 'self' data: https://ralovich.by; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


@app.after_request
def _security_headers(resp):
    resp.headers.setdefault("Content-Security-Policy", CSP)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.is_secure:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return resp


bp = Blueprint(
    "conv",
    __name__,
    url_prefix="/conversation",
    template_folder="templates",
    static_folder="static",
    static_url_path="/static",
)


def admin_session_ok() -> bool:
    if not ADMIN_PASSWORD:
        return False
    return admin_token_valid(str(session.get("admin_token") or ""))


def admin_disabled_page():
    html = render_template(
        "admin_login.html",
        disabled=True,
        error="Админка отключена: на сервере не задан пароль (CONVERSATION_ADMIN_PASSWORD в .env).",
    )
    return make_response(html, 503)


def require_admin_api():
    if not ADMIN_PASSWORD:
        return jsonify({"error": "Админка отключена: не задан пароль", "code": "disabled"}), 503
    if not admin_session_ok():
        return jsonify({"error": "Unauthorized", "code": "auth"}), 401
    if request.method == "POST" and not csrf_ok():
        return jsonify({"error": "Сессия устарела. Обновите страницу.", "code": "csrf"}), 403
    return None


def csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def origin_ok() -> bool:
    origin = request.headers.get("Origin")
    if not origin:
        ref = request.headers.get("Referer")
        if not ref:
            return True
        parts = urlsplit(ref)
        origin = f"{parts.scheme}://{parts.netloc}"
    if origin == "null":
        return False
    return origin.rstrip("/") == request.host_url.rstrip("/")


def csrf_ok() -> bool:
    if not origin_ok():
        return False
    expected = session.get("csrf_token") or ""
    given = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    if not expected or not given:
        return False
    return secrets.compare_digest(str(expected), str(given))


@app.context_processor
def _inject_csrf():
    return {"csrf_token": csrf_token}


def _lock_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(str(app.config["SECRET_KEY"]), salt="admin-lock")


def cookie_is_locked() -> bool:
    token = request.cookies.get(ADMIN_LOCK_COOKIE)
    if not token:
        return False
    try:
        data = _lock_serializer().loads(token, max_age=ADMIN_LOCK_MAX_SECONDS)
        if not data.get("locked"):
            return False
        until = data.get("until")
        if until is None:
            return True
        return float(until) > time.time()
    except (BadSignature, SignatureExpired, Exception):
        return False


def apply_lock_cookie(resp, seconds: Optional[int] = None):
    seconds = int(seconds or ADMIN_LOCK_SECONDS)
    token = _lock_serializer().dumps({"locked": True, "until": time.time() + seconds})
    resp.set_cookie(
        ADMIN_LOCK_COOKIE,
        token,
        max_age=seconds,
        httponly=True,
        samesite="Lax",
        path="/conversation/admin",
        secure=bool(app.config["SESSION_COOKIE_SECURE"]),
    )
    return resp


def admin_is_locked() -> bool:
    if cookie_is_locked():
        return True
    if ip_lock_until(client_ip()) is not None:
        return True
    return global_lock_until() is not None


def locked_admin_response(until: Optional[float] = None):
    until = until or ip_lock_until(client_ip()) or global_lock_until()
    remaining = int(max((until or (time.time() + ADMIN_LOCK_SECONDS)) - time.time(), 0))
    days = remaining // 86400
    hours = (remaining % 86400) // 3600
    minutes = (remaining % 3600) // 60
    html = render_template("admin_locked.html", days=days, hours=hours, minutes=minutes)
    resp = make_response(html, 403)
    apply_lock_cookie(resp, remaining)
    return resp


@bp.before_request
def _guard_admin_lock():
    if "interview" in session:
        session.pop("interview", None)
    path = request.path or ""
    if path.startswith("/conversation/admin"):
        if not ADMIN_PASSWORD:
            if "/admin/api/" in path:
                return jsonify({"error": "Админка отключена: не задан пароль", "code": "disabled"}), 503
            return admin_disabled_page()
        if admin_is_locked():
            if "/admin/api/" in path:
                return jsonify({"error": "Доступ к админке заблокирован", "code": "locked"}), 403
            return locked_admin_response()
        return None
    if path.startswith("/conversation/api/") and is_user_banned(client_ip()):
        return jsonify({"error": "Доступ закрыт", "code": "banned"}), 403
    return None


@bp.after_request
def _seo_headers(resp):
    path = request.path or ""
    if path.startswith("/conversation/admin"):
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


# Other public sections of ralovich.com served by the same nginx (root "/" redirects to ralovich.by).
SITE_PAGES = [
    (PUBLIC_ORIGIN + "/lit/", "weekly", "0.6"),
    (PUBLIC_ORIGIN + "/aimaker/", "weekly", "0.6"),
    (PUBLIC_ORIGIN + "/english/", "weekly", "0.6"),
]


def robots_body() -> str:
    sheet_line = "Allow: /sheet\n" if sheet_visible() else "Disallow: /sheet\n"
    return (
        "User-agent: *\n"
        "Allow: /conversation/\n"
        "Allow: /conversation/static/\n"
        + sheet_line
        + "Allow: /quiz\n"
        "Allow: /lit/\n"
        "Allow: /aimaker/\n"
        "Allow: /english/\n"
        "Disallow: /conversation/admin\n"
        "Disallow: /conversation/api\n"
        f"Sitemap: {PUBLIC_ORIGIN}/sitemap.xml\n"
    )


def _url_xml(loc: str, freq: str, prio: str) -> str:
    return (
        "  <url>\n"
        f"    <loc>{loc}</loc>\n"
        f"    <changefreq>{freq}</changefreq>\n"
        f"    <priority>{prio}</priority>\n"
        "  </url>\n"
    )


def sitemap_body() -> str:
    urls = [(PUBLIC_URL, "weekly", "1.0")]
    if sheet_visible():
        urls.append((SHEET_URL, "weekly", "0.8"))
    urls.append((QUIZ_URL, "weekly", "0.7"))
    urls.extend(SITE_PAGES)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(_url_xml(*row) for row in urls)
        + "</urlset>\n"
    )


@bp.route("/")
def index():
    return render_template(
        "index.html",
        languages=LANGUAGES,
        grades=GRADES,
        english_levels=ENGLISH_LEVELS,
        has_key=bool(usable_api_key()),
        banned=is_user_banned(client_ip()),
        canonical=PUBLIC_URL,
        show_sheet=sheet_visible(),
    )


def render_sheet():
    if not sheet_visible():
        abort(404)
    return render_template(
        "sheet.html",
        groups=SHEET_GROUPS,
        topic_count=sheet_topic_count(),
        canonical=SHEET_URL,
        show_sheet=True,
    )


def _write_quiz_raw(raw: str) -> None:
    _ensure_data_dir()
    path = os.path.join(DATA_DIR, "quiz_last_raw.txt")
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(raw or "")
    except OSError:
        pass


def render_quiz():
    return render_template(
        "quiz.html",
        questions=QUIZ_QUESTIONS,
        question_count=quiz_question_count(),
        canonical=QUIZ_URL,
        has_key=bool(usable_api_key()),
        show_sheet=sheet_visible(),
    )


@bp.route("/sheet")
def sheet():
    return render_sheet()


@bp.route("/quiz")
def quiz():
    return render_quiz()


@bp.route("/robots.txt")
def robots_txt():
    resp = make_response(robots_body())
    resp.mimetype = "text/plain"
    return resp


@bp.route("/sitemap.xml")
def sitemap_xml():
    resp = make_response(sitemap_body())
    resp.mimetype = "application/xml"
    return resp


@bp.route("/admin")
def admin_gate():
    if admin_session_ok():
        return redirect(url_for("conv.admin_dashboard"))
    return render_template("admin_login.html")


@bp.route("/admin/login", methods=["POST"])
def admin_login():
    if not csrf_ok():
        # Not counted as a failed attempt: a foreign page must not be able to lock the admin out.
        return (
            render_template(
                "admin_login.html",
                error="Форма устарела или отправлена с другого сайта. Обновите страницу и попробуйте снова.",
            ),
            400,
        )
    password = (request.form.get("password") or "").strip()
    ip = client_ip()
    if password and password_matches(password):
        clear_login_fails(ip)
        session.clear()
        session["admin_token"] = issue_admin_token()
        session.permanent = True
        csrf_token()
        return redirect(url_for("conv.admin_dashboard"))
    remaining, until = register_login_fail(ip)
    if until:
        session.pop("admin_token", None)
        return locked_admin_response(until)
    glob = global_lock_until()
    if glob:
        return locked_admin_response(glob)
    return (
        render_template(
            "admin_login.html",
            error=f"Неверный пароль. Осталось попыток: {remaining}",
        ),
        401,
    )


@bp.route("/admin/logout", methods=["POST"])
def admin_logout():
    if not csrf_ok():
        return redirect(url_for("conv.admin_gate"))
    revoke_admin_token(str(session.get("admin_token") or ""))
    session.pop("admin_token", None)
    session.pop("admin_authenticated", None)
    return redirect(url_for("conv.admin_gate"))


@bp.route("/admin/dashboard")
def admin_dashboard():
    if not admin_session_ok():
        return redirect(url_for("conv.admin_gate"))
    key = get_api_key()
    masked = ""
    if key:
        masked = key[:6] + "…" + key[-4:] if len(key) > 12 else "••••"
    return render_template(
        "admin_dashboard.html",
        key_masked=masked,
        has_key=bool(key),
        key_rejected=key_rejected(key),
        show_sheet=sheet_visible(),
    )


@bp.route("/admin/api/key", methods=["POST"])
def admin_api_key():
    err = require_admin_api()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    settings = load_settings()
    if "cursor_api_key" in data:
        settings["cursor_api_key"] = (data.get("cursor_api_key") or "").strip()
    if "show_sheet" in data:
        settings["show_sheet"] = bool(data.get("show_sheet"))
    save_settings(settings)
    key = (settings.get("cursor_api_key") or "").strip()
    return jsonify({"ok": True, "has_key": bool(key), "show_sheet": bool(settings.get("show_sheet"))})


@bp.route("/admin/api/sessions")
def admin_api_sessions():
    err = require_admin_api()
    if err:
        return err
    items = list_interviews()
    live = [row for row in items if row.get("live")]
    return jsonify({"ok": True, "live": live, "all": items, "live_count": len(live), "total": len(items)})


@bp.route("/admin/api/sessions/<sid>")
def admin_api_session(sid):
    err = require_admin_api()
    if err:
        return err
    state = load_interview(sid)
    if not state:
        return jsonify({"error": "Диалог не найден"}), 404
    return jsonify({"ok": True, "session": interview_detail(state)})


@bp.route("/admin/api/sessions/<sid>/block", methods=["POST"])
def admin_api_block_session(sid):
    err = require_admin_api()
    if err:
        return err
    state = load_interview(sid)
    if not state:
        return jsonify({"error": "Диалог не найден"}), 404
    ip = normalize_ip(state.get("ip") or "")
    if not is_bannable_ip(ip):
        return jsonify({"error": "У этого окна нет IP – заблокировать нельзя"}), 400
    record = ban_user_ip(
        ip,
        {
            "sid": state.get("sid"),
            "language": state.get("language"),
            "grade": state.get("grade"),
        },
    )
    return jsonify({"ok": True, "banned": True, "ban": record})


@bp.route("/admin/api/bans")
def admin_api_bans():
    err = require_admin_api()
    if err:
        return err
    return jsonify({"ok": True, "bans": list_user_bans()})


@bp.route("/admin/api/bans/unblock", methods=["POST"])
def admin_api_unban():
    err = require_admin_api()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    ip = normalize_ip(data.get("ip") or "")
    if not ip:
        return jsonify({"error": "Нет IP"}), 400
    ok = unban_user_ip(ip)
    return jsonify({"ok": ok, "banned": False})


_cleanup_lock = threading.Lock()
_cleanup_at = {"ts": 0.0}


def cleanup_empty_workspaces(force: bool = False) -> int:
    """Remove workspace folders that contain no files at all (older than an hour)."""
    now = time.time()
    with _cleanup_lock:
        if not force and now - _cleanup_at["ts"] < 3600:
            return 0
        _cleanup_at["ts"] = now
    removed = 0
    try:
        names = os.listdir(WORKSPACES_DIR)
    except OSError:
        return 0
    for name in names:
        if not valid_sid(name):
            continue
        path = os.path.join(WORKSPACES_DIR, name)
        try:
            if not os.path.isdir(path) or os.listdir(path):
                continue
            if now - os.path.getmtime(path) < EMPTY_WORKSPACE_MAX_AGE:
                continue
            os.rmdir(path)
            removed += 1
        except OSError:
            continue
    if removed:
        log.info("removed %s empty workspace folders", removed)
    return removed


def public_messages(state: dict) -> list:
    out = []
    for msg in state.get("messages") or []:
        if isinstance(msg, dict) and msg.get("role") in ("recruiter", "candidate"):
            out.append({"role": msg["role"], "text": str(msg.get("text") or "")})
    return out


def last_recruiter_text(state: dict) -> str:
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, dict) and msg.get("role") == "recruiter":
            return str(msg.get("text") or "")
    return ""


def is_thinking(state: dict, now: Optional[float] = None) -> bool:
    if state.get("status") != "thinking":
        return False
    now = time.time() if now is None else now
    try:
        since = float(state.get("thinking_since") or state.get("updated_at") or 0)
    except (TypeError, ValueError):
        since = 0.0
    return now - since < THINKING_STALE_SECONDS


@bp.route("/api/start", methods=["POST"])
def api_start():
    spoken = req_spoken()
    api_key = usable_api_key()
    if not api_key:
        return maintenance_response(spoken)
    limited = rate_limited("start", spoken)
    if limited:
        return limited
    if not _limiter.hit("start_global", "*", *GLOBAL_START_LIMIT):
        return maintenance_response(spoken)
    data = request.get_json(silent=True) or {}
    language = (data.get("language") or "").strip()
    grade = (data.get("grade") or "").strip()
    duration = normalize_duration(data.get("duration") or "fast")
    if language not in LANGUAGES:
        return jsonify({"error": tr("Выберите направление", "Choose a track", spoken)}), 400
    if language == "English":
        grade = normalize_english_level(data.get("level") or data.get("grade"))
    elif grade not in GRADES:
        return jsonify({"error": tr("Выберите грейд", "Choose a grade", spoken)}), 400

    cleanup_empty_workspaces()
    sid = uuid.uuid4().hex
    cwd = os.path.join(WORKSPACES_DIR, sid)
    os.makedirs(cwd, exist_ok=True)
    with open(os.path.join(cwd, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("Harbor Labs interview workspace\n")

    text = opening_message(language, grade, spoken)
    now = time.time()
    state = {
        "sid": sid,
        "language": language,
        "grade": grade,
        "spoken": spoken,
        "duration": duration,
        "agent_id": "",
        "agent_primed": False,
        "verdict": None,
        "status": "listening",
        "ip": client_ip(),
        "last_seen": now,
        "client_stage": "call",
        "greeting": text,
        "messages": [{"role": "recruiter", "text": text, "ts": now}],
    }
    save_interview(state)
    session.pop("interview", None)
    session["interview_sid"] = sid
    session.modified = True

    def _warm() -> None:
        try:
            aid = prime_agent(api_key, cwd)
        except Exception as exc:
            if is_provider_auth_error(exc):
                mark_key_rejected(api_key)
            return
        if not aid:
            return

        def _set(current: dict) -> None:
            # The first real turn may already have created its own agent: never overwrite it.
            if not current.get("agent_id") and not current.get("agent_primed"):
                current["agent_id"] = aid

        mutate_interview(sid, _set)

    threading.Thread(target=_warm, daemon=True, name="warm-agent").start()
    return jsonify(
        {
            "ok": True,
            "message": text,
            "verdict": None,
            "language": language,
            "grade": grade,
            "spoken": spoken,
            "duration": duration,
            "sid": sid,
        }
    )


@bp.route("/api/current", methods=["POST"])
def api_current():
    limited = rate_limited("current", req_spoken())
    if limited:
        return limited
    state = current_interview()
    if not state or state.get("client_stage") == "left":
        return jsonify({"ok": True, "interview": None})
    return jsonify(
        {
            "ok": True,
            "interview": {
                "sid": state.get("sid"),
                "language": state.get("language") or "",
                "grade": state.get("grade") or "",
                "spoken": state.get("spoken") or "ru",
                "duration": state.get("duration") or "fast",
                "verdict": state.get("verdict"),
                "thinking": is_thinking(state),
                "messages": public_messages(state),
                "debrief": state.get("debrief") if isinstance(state.get("debrief"), dict) else None,
            },
            "maintenance": not usable_api_key(),
        }
    )


@bp.route("/api/message", methods=["POST"])
def api_message():
    state = current_interview()
    spoken = req_spoken(state)
    api_key = usable_api_key()
    if not api_key:
        return maintenance_response(spoken)
    if not state:
        return jsonify({"error": tr("Сначала начните собеседование", "Start the interview first", spoken), "code": "no_session"}), 400
    if state.get("verdict"):
        return jsonify(
            {
                "error": tr("Собеседование уже завершено", "The interview is already over", spoken),
                "code": "ended",
                "verdict": state["verdict"],
                "message": last_recruiter_text(state),
            }
        ), 409
    limited = rate_limited("message", spoken)
    if limited:
        return limited
    data = request.get_json(silent=True) or {}
    user_text = (data.get("text") or "").strip()
    if not user_text:
        return jsonify({"error": tr("Пустой ответ", "Empty answer", spoken)}), 400
    if len(user_text) > 8000:
        user_text = user_text[:8000]

    sid = str(state.get("sid") or "")
    session["interview_sid"] = sid
    session.modified = True
    now = time.time()
    claim = {"result": None}

    def _append_candidate(current: dict) -> None:
        if current.get("verdict"):
            claim["result"] = "ended"
            return
        if is_thinking(current, now):
            claim["result"] = "busy"
            return
        current.setdefault("messages", []).append(
            {"role": "candidate", "text": user_text, "ts": now}
        )
        current["status"] = "thinking"
        current["thinking_since"] = now
        current["last_seen"] = now
        current["client_stage"] = "call"
        attach_client_ip(current)
        claim["result"] = "ok"

    patched = mutate_interview(sid, _append_candidate)
    if not patched:
        return jsonify({"error": tr("Сначала начните собеседование", "Start the interview first", spoken), "code": "no_session"}), 400
    if claim["result"] == "ended":
        return jsonify(
            {
                "error": tr("Собеседование уже завершено", "The interview is already over", spoken),
                "code": "ended",
                "verdict": patched.get("verdict"),
                "message": last_recruiter_text(patched),
            }
        ), 409
    if claim["result"] == "busy":
        return jsonify(
            {
                "error": tr(
                    "Елена ещё отвечает на предыдущее сообщение. Подождите её ответа.",
                    "Elena is still answering your previous message. Wait for her reply.",
                    spoken,
                ),
                "code": "busy",
            }
        ), 409

    cwd = os.path.join(WORKSPACES_DIR, sid)
    language = patched.get("language") or "Python"
    grade = patched.get("grade") or "Middle"
    greeting = patched.get("greeting") or opening_message(language, grade, spoken)
    duration = normalize_duration(patched.get("duration") or "fast")
    system = build_system_prompt(language, grade, spoken, duration)
    primed = bool(patched.get("agent_primed"))
    history = (patched.get("messages") or [])[:-1]
    agent_id = patched.get("agent_id") or None
    if primed:
        # Full context for a new agent if the old one can't be resumed.
        fresh = build_resume_prompt(system, history, user_text, duration)
        prompt = build_turn_prompt(system, greeting, True, user_text, duration) if agent_id else fresh
    else:
        prompt = build_turn_prompt(system, greeting, False, user_text, duration)
        fresh = prompt
    try:
        raw, agent_id = recruiter_turn(api_key, cwd, prompt, agent_id=agent_id, fresh_prompt=fresh)
        text, verdict = strip_verdict(raw)
        if not recruiter_reply_ok(text):
            raw, agent_id = recruiter_turn(
                api_key,
                cwd,
                repair_turn_prompt(),
                agent_id=agent_id or None,
                fresh_prompt=fresh + "\n\n" + repair_turn_prompt(),
            )
            text, verdict = strip_verdict(raw)
        if not recruiter_reply_ok(text):
            if verdict:
                text = fallback_close(spoken, verdict)
            else:
                raise ValueError("empty recruiter reply")
        text = dash_clean(text)
    except Exception as exc:
        down = is_cursor_unavailable(exc)
        auth = not down and is_provider_auth_error(exc)
        if down:
            log.error("recruiter_turn: Cursor unreachable sid=%s: %s", sid, exc)
        elif auth:
            mark_key_rejected(api_key)
            log.error("recruiter_turn rejected by provider sid=%s: %s", sid, exc)
        else:
            log.exception("recruiter_turn failed sid=%s", sid)

        def _unlock(current: dict) -> None:
            msgs = current.get("messages") or []
            if (
                msgs
                and msgs[-1].get("role") == "candidate"
                and msgs[-1].get("text") == user_text
            ):
                msgs.pop()
            current["messages"] = msgs
            current["status"] = "listening"
            current.pop("thinking_since", None)

        mutate_interview(sid, _unlock)
        if auth or down:
            return maintenance_response(spoken)
        return jsonify(
            {
                "error": tr(
                    "Связь с рекрутером оборвалась. Попробуйте отправить ответ ещё раз.",
                    "The connection to the recruiter dropped. Try sending your answer again.",
                    spoken,
                ),
                "code": "retry",
            }
        ), 502
    reply_at = time.time()

    def _append_recruiter(current: dict) -> None:
        current["agent_id"] = agent_id
        current["agent_primed"] = True
        current.pop("thinking_since", None)
        current.setdefault("messages", []).append(
            {"role": "recruiter", "text": text, "ts": reply_at}
        )
        if verdict:
            current["verdict"] = verdict
            current["status"] = "ended"
            current["client_stage"] = "end"
        else:
            current["status"] = "listening"
            current["client_stage"] = "call"

    saved = mutate_interview(sid, _append_recruiter)
    if not saved:
        return jsonify({"error": tr("Сессия потерялась во время ответа", "The session was lost during the reply", spoken)}), 500
    session["interview_sid"] = sid
    session.modified = True
    return jsonify({"ok": True, "message": text, "verdict": verdict})


DEBRIEF_LOCK_SECONDS = 180
QUIZ_GEN_SECONDS = 180
_quiz_gen_lock = threading.Lock()
_quiz_gen_by_ip: Dict[str, float] = {}


@bp.route("/api/debrief", methods=["POST"])
def api_debrief():
    state = current_interview()
    spoken = req_spoken(state)
    api_key = usable_api_key()
    if not api_key:
        return maintenance_response(spoken)
    if not state:
        return jsonify({"error": tr("Сначала начните собеседование", "Start the interview first", spoken)}), 400
    if not state.get("verdict"):
        return jsonify({"error": tr("Сначала дождитесь решения по звонку", "Wait for the decision first", spoken)}), 400
    if state.get("verdict") not in ("hire", "reject"):
        return jsonify({"error": tr("Разбор недоступен", "The review is not available", spoken)}), 400

    sid = str(state.get("sid") or "")
    if not valid_sid(sid):
        return jsonify({"error": tr("Сначала начните собеседование", "Start the interview first", spoken)}), 400
    existing = state.get("debrief")
    if isinstance(existing, dict) and (existing.get("summary") or existing.get("items")):
        return jsonify({"ok": True, "debrief": existing})
    limited = rate_limited("debrief", spoken)
    if limited:
        return limited
    session["interview_sid"] = sid
    session.modified = True

    claim = {"action": None, "debrief": None}

    def _claim(current: dict) -> None:
        existing = current.get("debrief")
        if isinstance(existing, dict) and (existing.get("summary") or existing.get("items")):
            claim["action"] = "ready"
            claim["debrief"] = existing
            return
        started = current.get("debrief_started_at")
        if current.get("debrief_status") == "generating":
            try:
                age = time.time() - float(started or 0)
            except (TypeError, ValueError):
                age = DEBRIEF_LOCK_SECONDS + 1
            if age < DEBRIEF_LOCK_SECONDS:
                claim["action"] = "busy"
                return
        current["debrief_status"] = "generating"
        current["debrief_started_at"] = time.time()
        claim["action"] = "go"

    patched = mutate_interview(sid, _claim)
    if not patched:
        return jsonify({"error": tr("Сессия потерялась", "The session was lost", spoken)}), 500
    if claim["action"] == "ready":
        return jsonify({"ok": True, "debrief": claim["debrief"]})
    if claim["action"] == "busy":
        return jsonify({"error": tr("Разбор ещё собирается. Подождите немного.", "Still putting the review together.", spoken), "code": "busy"}), 409

    language = patched.get("language") or "Python"
    grade = patched.get("grade") or "Middle"
    prompt = build_debrief_prompt(
        language,
        grade,
        spoken,
        patched.get("messages") or [],
        verdict=patched.get("verdict") or "reject",
    )
    cwd = os.path.join(WORKSPACES_DIR, sid)
    try:
        raw, _agent_id = recruiter_turn(api_key, cwd, prompt, agent_id=None)
        debrief = parse_debrief(raw)
        if not debrief:
            raise ValueError("empty debrief")
        debrief = dash_clean(debrief)
    except Exception as exc:
        down = is_cursor_unavailable(exc)
        auth = not down and is_provider_auth_error(exc)
        if down:
            log.error("debrief: Cursor unreachable sid=%s: %s", sid, exc)
        elif auth:
            mark_key_rejected(api_key)
        else:
            log.exception("debrief failed sid=%s", sid)

        def _fail(current: dict) -> None:
            current["debrief_status"] = "error"
            current.pop("debrief_started_at", None)

        mutate_interview(sid, _fail)
        if auth or down:
            return maintenance_response(spoken)
        return jsonify({"error": tr("Не удалось собрать разбор. Попробуйте ещё раз.", "Couldn’t build the review. Try again.", spoken)}), 502

    def _save(current: dict) -> None:
        current["debrief"] = debrief
        current["debrief_status"] = "ready"
        current.pop("debrief_started_at", None)

    saved = mutate_interview(sid, _save)
    if not saved:
        return jsonify({"error": tr("Сессия потерялась во время разбора", "The session was lost during the review", spoken)}), 500
    return jsonify({"ok": True, "debrief": debrief})


@bp.route("/api/quiz/generate", methods=["POST"])
def api_quiz_generate():
    api_key = usable_api_key()
    if not api_key:
        return maintenance_response("ru")
    limited = rate_limited("quiz_generate")
    if limited:
        return limited
    data = request.get_json(silent=True) or {}
    count = normalize_quiz_count(data.get("count") or data.get("n"))
    subject = normalize_quiz_subject(data.get("subject"))
    level = normalize_english_level(data.get("level")) if subject == "english" else None
    used = data.get("used") or []
    if not isinstance(used, list):
        used = []
    used_texts = [str(x).strip()[:300] for x in used if str(x).strip()][:80]
    if subject == "python":
        used_texts = list(dict.fromkeys(used_texts + quiz_bank_texts()))

    ip = client_ip()
    now = time.time()
    with _quiz_gen_lock:
        started = _quiz_gen_by_ip.get(ip) or 0
        if now - started < QUIZ_GEN_SECONDS:
            return jsonify({"error": "Предыдущий тест ещё собирается. Подождите немного."}), 409
        _quiz_gen_by_ip[ip] = now

    cwd = BASE_DIR
    collected = []
    title = ""
    agent_id = None
    try:
        for attempt in range(3):
            need = count - len(collected)
            if need <= 0:
                break
            blocked = list(dict.fromkeys(used_texts + [q["q"] for q in collected]))
            prompt = build_quiz_prompt(need, blocked, subject=subject, level=level or "B1")
            if attempt:
                prompt = (
                    f"Previous output had too few valid unique questions. "
                    f"Return exactly {need} more in the questions array.\n\n"
                    + prompt
                )
            raw, agent_id = quiz_turn(
                api_key,
                cwd,
                prompt,
                agent_id=agent_id if attempt else None,
            )
            _write_quiz_raw(raw)
            parsed = parse_quiz(raw, need, blocked, subject=subject)
            batch = (parsed or {}).get("questions") or []
            if not title and parsed and parsed.get("title"):
                title = parsed["title"]
            for row in batch:
                if len(collected) >= count:
                    break
                collected.append(row)
        if len(collected) < count:
            raise ValueError("incomplete quiz")
    except Exception as exc:
        if is_cursor_unavailable(exc):
            log.error("quiz: Cursor unreachable: %s", exc)
            return maintenance_response("ru")
        if is_provider_auth_error(exc):
            mark_key_rejected(api_key)
            return maintenance_response("ru")
        log.exception("quiz generate failed")
        return jsonify({"error": "Не удалось собрать новый тест. Попробуйте ещё раз."}), 502
    finally:
        with _quiz_gen_lock:
            if _quiz_gen_by_ip.get(ip) == now:
                _quiz_gen_by_ip.pop(ip, None)

    if not title:
        if subject == "english":
            title = f"English · {level}"
        else:
            title = "Тест · %s" % count

    return jsonify(
        {
            "ok": True,
            "title": dash_clean(title[:48]),
            "questions": dash_clean(collected[:count]),
            "count": count,
            "subject": subject,
            "level": level,
        }
    )


@bp.route("/api/quiz/verdict", methods=["POST"])
def api_quiz_verdict():
    api_key = usable_api_key()
    if not api_key:
        return maintenance_response("ru")
    limited = rate_limited("quiz_verdict")
    if limited:
        return limited
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "Middle Python").strip()[:80]
    subject = normalize_quiz_subject(data.get("subject"))
    level = normalize_english_level(data.get("level")) if subject == "english" else None
    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        return jsonify({"error": "Нет ответов"}), 400
    clean = []
    for row in items[:30]:
        if not isinstance(row, dict):
            continue
        q = str(row.get("q") or "").strip()
        if not q:
            continue
        clean.append(
            {
                "q": q[:240],
                "topic": str(row.get("topic") or "").strip()[:40],
                "yours": str(row.get("yours") or "").strip()[:220],
                "expected": str(row.get("expected") or "").strip()[:220],
                "ok": bool(row.get("ok")),
            }
        )
    if not clean:
        return jsonify({"error": "Нет ответов"}), 400

    prompt = build_quiz_verdict_prompt(title, clean, subject=subject, level=level or "B1")
    try:
        # A throwaway folder for the local fallback agent; removed right after the call.
        with tempfile.TemporaryDirectory(prefix="conv-verdict-") as cwd:
            raw, _agent_id = recruiter_turn(api_key, cwd, prompt, agent_id=None)
        parsed = parse_quiz_verdict(raw)
        if not parsed:
            raise ValueError("empty verdict")
    except Exception as exc:
        if is_cursor_unavailable(exc):
            log.error("quiz: Cursor unreachable: %s", exc)
            return maintenance_response("ru")
        if is_provider_auth_error(exc):
            mark_key_rejected(api_key)
            return maintenance_response("ru")
        log.exception("quiz verdict failed")
        return jsonify({"error": "Не удалось собрать вердикт. Попробуйте ещё раз."}), 502
    parsed = dash_clean(parsed)
    return jsonify(
        {
            "ok": True,
            "verdict": parsed["verdict"],
            "title": parsed["title"],
            "summary": parsed["summary"],
            "improvements": parsed.get("improvements") or [],
        }
    )


@bp.route("/api/quiz/explain", methods=["POST"])
def api_quiz_explain():
    api_key = usable_api_key()
    if not api_key:
        return maintenance_response("ru")
    limited = rate_limited("quiz_explain")
    if limited:
        return limited
    data = request.get_json(silent=True) or {}
    mode = str(data.get("mode") or "detail").strip().lower()
    if mode not in ("detail", "alt"):
        mode = "detail"
    subject = normalize_quiz_subject(data.get("subject"))
    level = normalize_english_level(data.get("level")) if subject == "english" else "B1"
    item = data.get("item") or {}
    if not isinstance(item, dict):
        return jsonify({"error": "Нет данных вопроса"}), 400
    q = str(item.get("q") or "").strip()
    if not q:
        return jsonify({"error": "Нет данных вопроса"}), 400
    previous = str(data.get("previous") or "").strip()[:2000]
    choices = item.get("choices") if isinstance(item.get("choices"), list) else []
    clean = {
        "q": q[:400],
        "topic": str(item.get("topic") or "").strip()[:80],
        "code": str(item.get("code") or "").strip()[:800],
        "why": str(item.get("why") or "").strip()[:400],
        "yours": str(item.get("yours") or "").strip()[:220],
        "expected": str(item.get("expected") or "").strip()[:220],
        "choices": [str(c)[:220] for c in choices[:6]],
    }
    prompt = build_quiz_explain_prompt(
        clean, mode=mode, subject=subject, level=level, previous=previous
    )
    try:
        raw, _agent_id = quiz_turn(api_key, BASE_DIR, prompt, agent_id=None)
        text = parse_quiz_explain(raw)
        if not text:
            raise ValueError("empty explain")
    except Exception as exc:
        if is_cursor_unavailable(exc):
            log.error("quiz: Cursor unreachable: %s", exc)
            return maintenance_response("ru")
        if is_provider_auth_error(exc):
            mark_key_rejected(api_key)
            return maintenance_response("ru")
        log.exception("quiz explain failed")
        return jsonify({"error": "Не удалось собрать разбор. Попробуйте ещё раз."}), 502
    return jsonify({"ok": True, "text": dash_clean(text)})


@bp.route("/api/reset", methods=["POST"])
def api_reset():
    sid = str(session.get("interview_sid") or "")
    data = request.get_json(silent=True) or {}
    body_sid = str(data.get("sid") or "")
    if valid_sid(body_sid) and body_sid == sid:
        def _leave(current: dict) -> None:
            current["client_stage"] = "left"
            current["last_seen"] = 0

        mutate_interview(sid, _leave)
    session.pop("interview_sid", None)
    session.pop("interview", None)
    return jsonify({"ok": True})


@bp.route("/api/heartbeat", methods=["POST"])
def api_heartbeat():
    state = current_interview()
    if not state:
        return jsonify({"ok": False})
    sid = str(state.get("sid") or "")
    if not valid_sid(sid):
        return jsonify({"ok": False})
    data = request.get_json(silent=True) or {}
    stage = (data.get("stage") or "call").strip().lower()
    if stage not in ("call", "end"):
        stage = "call"

    def _touch(current: dict) -> None:
        if current.get("client_stage") == "left":
            return
        current["last_seen"] = time.time()
        current["client_stage"] = stage
        attach_client_ip(current)

    patched = mutate_interview(sid, _touch)
    if not patched:
        return jsonify({"ok": False})
    return jsonify({"ok": True})


app.register_blueprint(bp)


@app.route("/")
def root_redirect():
    return redirect("/conversation/")


@app.route("/sheet")
@app.route("/sheet/")
def sheet_page():
    return render_sheet()


@app.route("/quiz")
@app.route("/quiz/")
def quiz_page():
    return render_quiz()


@app.route("/robots.txt")
def root_robots():
    resp = make_response(robots_body())
    resp.mimetype = "text/plain"
    return resp


@app.route("/sitemap.xml")
def root_sitemap():
    resp = make_response(sitemap_body())
    resp.mimetype = "application/xml"
    return resp


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8020")), debug=False)
