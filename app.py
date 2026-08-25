import json
import os
import secrets
import threading
import time
import uuid
from typing import Dict, Optional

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
    build_system_prompt,
    build_turn_prompt,
    opening_message,
    prime_agent,
    recruiter_turn,
    strip_verdict,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
LOCKOUTS_PATH = os.path.join(DATA_DIR, "admin_lockouts.json")
BANS_PATH = os.path.join(DATA_DIR, "user_bans.json")
WORKSPACES_DIR = os.path.join(DATA_DIR, "workspaces")

PUBLIC_ORIGIN = "https://ralovich.com"
PUBLIC_URL = PUBLIC_ORIGIN + "/conversation/"

ADMIN_PASSWORD = os.environ.get("CONVERSATION_ADMIN_PASSWORD", "56317").strip()
ADMIN_FAIL_LIMIT = 3
ADMIN_LOCK_SECONDS = 24 * 3600
ADMIN_LOCK_COOKIE = "conversation_admin_lock"
LIVE_SECONDS = 20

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
]
GRADES = ["Intern", "Junior", "Middle", "Senior", "Lead"]

_settings_lock = threading.Lock()
_state_lock = threading.Lock()
_lockouts_lock = threading.Lock()
_bans_lock = threading.Lock()
_login_fails: Dict[str, int] = {}
_lockouts_cache: Dict[str, float] = {}
_lockouts_loaded = False
_bans_cache: Dict[str, dict] = {}
_bans_loaded = False


def _ensure_data_dir() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(WORKSPACES_DIR, exist_ok=True)


def load_settings() -> dict:
    _ensure_data_dir()
    with _settings_lock:
        if not os.path.isfile(SETTINGS_PATH):
            return {"cursor_api_key": ""}
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                return {"cursor_api_key": ""}
            return data
        except (OSError, json.JSONDecodeError):
            return {"cursor_api_key": ""}


def save_settings(data: dict) -> None:
    _ensure_data_dir()
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, SETTINGS_PATH)


def get_api_key() -> str:
    key = (load_settings().get("cursor_api_key") or "").strip()
    if key:
        return key
    return (os.environ.get("CURSOR_API_KEY") or "").strip()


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
    sid = session.get("interview_sid")
    if not sid:
        return None
    return load_interview(str(sid))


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


def _load_lockouts() -> Dict[str, float]:
    global _lockouts_loaded
    if _lockouts_loaded:
        return _lockouts_cache
    try:
        with open(LOCKOUTS_PATH, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            now = time.time()
            for ip, until in raw.items():
                try:
                    ts = float(until)
                except (TypeError, ValueError):
                    continue
                if ts > now:
                    _lockouts_cache[str(ip)] = ts
    except (OSError, json.JSONDecodeError):
        pass
    _lockouts_loaded = True
    return _lockouts_cache


def _persist_lockouts() -> None:
    _ensure_data_dir()
    now = time.time()
    alive = {ip: until for ip, until in _lockouts_cache.items() if until > now}
    _lockouts_cache.clear()
    _lockouts_cache.update(alive)
    tmp = LOCKOUTS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(alive, fh)
    os.replace(tmp, LOCKOUTS_PATH)


def ip_lock_until(ip: str) -> Optional[float]:
    with _lockouts_lock:
        until = _load_lockouts().get(ip)
        if until is None:
            return None
        if until <= time.time():
            _lockouts_cache.pop(ip, None)
            _persist_lockouts()
            return None
        return until


def lock_admin_ip(ip: str) -> float:
    until = time.time() + ADMIN_LOCK_SECONDS
    with _lockouts_lock:
        _load_lockouts()
        _lockouts_cache[ip] = until
        _persist_lockouts()
    return until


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


def clear_login_fails(ip: str) -> None:
    _login_fails.pop(ip, None)


def register_login_fail(ip: str) -> int:
    n = _login_fails.get(ip, 0) + 1
    _login_fails[ip] = n
    return max(ADMIN_FAIL_LIMIT - n, 0)


def password_matches(given: str) -> bool:
    left = given.encode("utf-8")
    right = ADMIN_PASSWORD.encode("utf-8")
    if len(left) != len(right):
        secrets.compare_digest(right, right)
        return False
    return secrets.compare_digest(left, right)


def client_ip() -> str:
    hdr = request.headers.get
    for key in ("CF-Connecting-IP", "True-Client-IP"):
        val = hdr(key)
        if val:
            return val.strip().split(",")[0].strip()
    xri = hdr("X-Real-IP")
    if xri:
        return xri.strip().split(",")[0].strip()
    xff = hdr("X-Forwarded-For")
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.remote_addr or "unknown"


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get(
    "CONVERSATION_SECRET_KEY", "conversation-secret-key-2026"
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.wsgi_app = ProxyFix(
    app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1
)

bp = Blueprint(
    "conv",
    __name__,
    url_prefix="/conversation",
    template_folder="templates",
    static_folder="static",
    static_url_path="/static",
)


def admin_session_ok() -> bool:
    return bool(ADMIN_PASSWORD and session.get("admin_authenticated"))


def require_admin_page():
    if not ADMIN_PASSWORD:
        abort(404)


def require_admin_api():
    if not ADMIN_PASSWORD:
        abort(404)
    if not session.get("admin_authenticated"):
        return jsonify({"error": "Unauthorized"}), 401
    return None


def _lock_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(str(app.config["SECRET_KEY"]), salt="admin-lock")


def cookie_is_locked() -> bool:
    token = request.cookies.get(ADMIN_LOCK_COOKIE)
    if not token:
        return False
    try:
        data = _lock_serializer().loads(token, max_age=ADMIN_LOCK_SECONDS)
        return bool(data.get("locked"))
    except (BadSignature, SignatureExpired, Exception):
        return False


def apply_lock_cookie(resp):
    token = _lock_serializer().dumps({"locked": True})
    resp.set_cookie(
        ADMIN_LOCK_COOKIE,
        token,
        max_age=ADMIN_LOCK_SECONDS,
        httponly=True,
        samesite="Lax",
        path="/conversation/admin",
        secure=request.is_secure,
    )
    return resp


def admin_is_locked() -> bool:
    if cookie_is_locked():
        return True
    return ip_lock_until(client_ip()) is not None


def locked_admin_response():
    until = ip_lock_until(client_ip())
    remaining = int(max((until or (time.time() + ADMIN_LOCK_SECONDS)) - time.time(), 0))
    hours = remaining // 3600
    minutes = (remaining % 3600) // 60
    html = render_template("admin_locked.html", hours=hours, minutes=minutes)
    resp = make_response(html, 403)
    apply_lock_cookie(resp)
    return resp


@bp.before_request
def _guard_admin_lock():
    if "interview" in session:
        session.pop("interview", None)
    path = request.path or ""
    if path.startswith("/conversation/admin"):
        if not ADMIN_PASSWORD:
            abort(404)
        if admin_is_locked():
            if "/admin/api/" in request.path:
                return jsonify({"error": "Доступ к админке заблокирован на 24 часа"}), 403
            return locked_admin_response()
        return None
    if path.startswith("/conversation/api/") and is_user_banned(client_ip()):
        return jsonify({"error": "Доступ закрыт"}), 403
    return None


@bp.after_request
def _seo_headers(resp):
    path = request.path or ""
    if path.startswith("/conversation/admin"):
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


def robots_body() -> str:
    return (
        "User-agent: *\n"
        "Allow: /conversation/\n"
        "Allow: /conversation/static/\n"
        "Disallow: /conversation/admin\n"
        "Disallow: /conversation/api\n"
        f"Sitemap: {PUBLIC_ORIGIN}/sitemap.xml\n"
    )


def sitemap_body() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        "  <url>\n"
        f"    <loc>{PUBLIC_URL}</loc>\n"
        "    <changefreq>weekly</changefreq>\n"
        "    <priority>1.0</priority>\n"
        "  </url>\n"
        "</urlset>\n"
    )


@bp.route("/")
def index():
    return render_template(
        "index.html",
        languages=LANGUAGES,
        grades=GRADES,
        has_key=bool(get_api_key()),
        banned=is_user_banned(client_ip()),
        canonical=PUBLIC_URL,
    )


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
    require_admin_page()
    if admin_session_ok():
        return redirect(url_for("conv.admin_dashboard"))
    return render_template("admin_login.html")


@bp.route("/admin/login", methods=["POST"])
def admin_login():
    require_admin_page()
    password = (request.form.get("password") or "").strip()
    ip = client_ip()
    if password_matches(password):
        clear_login_fails(ip)
        session["admin_authenticated"] = True
        session.permanent = True
        return redirect(url_for("conv.admin_dashboard"))
    remaining = register_login_fail(ip)
    if remaining <= 0:
        lock_admin_ip(ip)
        session.pop("admin_authenticated", None)
        return locked_admin_response()
    return (
        render_template(
            "admin_login.html",
            error=f"Неверный пароль. Осталось попыток: {remaining}",
        ),
        401,
    )


@bp.route("/admin/logout", methods=["POST"])
def admin_logout():
    require_admin_page()
    session.pop("admin_authenticated", None)
    return redirect(url_for("conv.admin_gate"))


@bp.route("/admin/dashboard")
def admin_dashboard():
    require_admin_page()
    if not admin_session_ok():
        return redirect(url_for("conv.admin_gate"))
    key = get_api_key()
    masked = ""
    if key:
        masked = key[:6] + "…" + key[-4:] if len(key) > 12 else "••••"
    return render_template("admin_dashboard.html", key_masked=masked, has_key=bool(key))


@bp.route("/admin/api/key", methods=["POST"])
def admin_api_key():
    err = require_admin_api()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    key = (data.get("cursor_api_key") or "").strip()
    settings = load_settings()
    settings["cursor_api_key"] = key
    save_settings(settings)
    return jsonify({"ok": True, "has_key": bool(key)})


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
        return jsonify({"error": "У этого окна нет IP — заблокировать нельзя"}), 400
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


@bp.route("/api/start", methods=["POST"])
def api_start():
    api_key = get_api_key()
    if not api_key:
        return jsonify({"error": "Симулятор ещё не настроен. Нужен ключ Cursor в админке."}), 503
    data = request.get_json(silent=True) or {}
    language = (data.get("language") or "").strip()
    grade = (data.get("grade") or "").strip()
    spoken = (data.get("spoken") or "ru").strip().lower()
    if spoken not in ("ru", "en"):
        spoken = "ru"
    if language not in LANGUAGES or grade not in GRADES:
        return jsonify({"error": "Выберите язык и грейд"}), 400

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
            if aid:
                patch_interview(sid, agent_id=aid)
        except Exception:
            pass

    threading.Thread(target=_warm, daemon=True, name="warm-agent").start()
    return jsonify(
        {
            "ok": True,
            "message": text,
            "verdict": None,
            "language": language,
            "grade": grade,
            "spoken": spoken,
        }
    )


@bp.route("/api/message", methods=["POST"])
def api_message():
    api_key = get_api_key()
    if not api_key:
        return jsonify({"error": "Ключ Cursor не задан"}), 503
    state = current_interview()
    if not state:
        return jsonify({"error": "Сначала начните собеседование"}), 400
    if state.get("verdict"):
        return jsonify({"error": "Собеседование уже завершено", "verdict": state["verdict"]}), 409
    data = request.get_json(silent=True) or {}
    user_text = (data.get("text") or "").strip()
    if not user_text:
        return jsonify({"error": "Пустой ответ"}), 400
    if len(user_text) > 8000:
        user_text = user_text[:8000]

    sid = str(state.get("sid") or "")
    now = time.time()

    def _append_candidate(current: dict) -> None:
        current.setdefault("messages", []).append(
            {"role": "candidate", "text": user_text, "ts": now}
        )
        current["status"] = "thinking"
        current["last_seen"] = now
        current["client_stage"] = "call"
        attach_client_ip(current)

    patched = mutate_interview(sid, _append_candidate)
    if not patched:
        return jsonify({"error": "Сначала начните собеседование"}), 400

    cwd = os.path.join(WORKSPACES_DIR, sid)
    language = patched.get("language") or "Python"
    grade = patched.get("grade") or "Middle"
    spoken = patched.get("spoken") or "ru"
    greeting = patched.get("greeting") or opening_message(language, grade, spoken)
    system = build_system_prompt(language, grade, spoken)
    prompt = build_turn_prompt(
        system, greeting, bool(patched.get("agent_primed")), user_text
    )
    try:
        raw, agent_id = recruiter_turn(
            api_key, cwd, prompt, agent_id=patched.get("agent_id") or None
        )
    except Exception as exc:
        def _unlock(current: dict) -> None:
            current["status"] = "listening"

        mutate_interview(sid, _unlock)
        return jsonify({"error": "Не удалось получить ответ рекрутера: " + str(exc)}), 502

    text, verdict = strip_verdict(raw)
    reply_at = time.time()

    def _append_recruiter(current: dict) -> None:
        current["agent_id"] = agent_id
        current["agent_primed"] = True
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
        return jsonify({"error": "Сессия потерялась во время ответа"}), 500
    session["interview_sid"] = sid
    session.modified = True
    return jsonify({"ok": True, "message": text, "verdict": verdict})


@bp.route("/api/reset", methods=["POST"])
def api_reset():
    session.pop("interview_sid", None)
    session.pop("interview", None)
    return jsonify({"ok": True})


@bp.route("/api/heartbeat", methods=["POST"])
def api_heartbeat():
    sid = session.get("interview_sid")
    if not sid or not valid_sid(str(sid)):
        return jsonify({"ok": False}), 400
    data = request.get_json(silent=True) or {}
    stage = (data.get("stage") or "call").strip().lower()
    if stage not in ("call", "end"):
        stage = "call"
    def _touch(current: dict) -> None:
        current["last_seen"] = time.time()
        current["client_stage"] = stage
        attach_client_ip(current)

    patched = mutate_interview(str(sid), _touch)
    if not patched:
        return jsonify({"ok": False}), 400
    return jsonify({"ok": True})


app.register_blueprint(bp)


@app.route("/")
def root_redirect():
    return redirect("/conversation/")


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
