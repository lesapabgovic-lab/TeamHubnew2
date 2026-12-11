"""TEAM HUB — SaaS / Telegram Mini App платформа для команд переводчиков."""
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import urllib.request
from urllib.parse import parse_qsl

from dotenv import load_dotenv

load_dotenv()

from flask import Flask, Response, abort, g, jsonify, render_template_string, request, send_file, session
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

POSITIONS = ["Переводчик", "Клиннер", "Тайпер", "Редактор", "Корректор", "Универсал"]
STAGES = ["Перевод", "Клин", "Тайп", "Редактура", "Проверка", "Публикация"]
DEFAULT_RIGHTS = {
    "Переводчик": ["Перевод"],
    "Клиннер": ["Клин"],
    "Тайпер": ["Тайп"],
    "Редактор": ["Редактура"],
    "Корректор": ["Проверка"],
    "Универсал": ["Перевод", "Клин", "Тайп", "Редактура", "Проверка"],
}
STATUSES = ["Ожидает", "В работе", "На проверке", "Готово"]
CHAPTER_STATUSES = ["Планируется", "В работе", "На проверке", "Готово", "Опубликовано"]
RANK = {"member": 1, "manager": 2, "admin": 3, "owner": 4}
ALLOWED_EXT = {"png", "jpg", "jpeg", "webp", "gif", "pdf", "zip", "rar", "7z", "txt", "psd", "docx"}
SIGS = {
    "png": b"\x89PNG",
    "jpg": b"\xff\xd8\xff",
    "jpeg": b"\xff\xd8\xff",
    "pdf": b"%PDF",
    "zip": b"PK\x03\x04",
    "gif": b"GIF8",
    "webp": b"RIFF",
    "7z": b"7z\xbc\xaf",
    "rar": b"Rar!",
    "docx": b"PK\x03\x04",
    "psd": b"8BPS",
}

SCHEMA = """
create table if not exists users(
    id integer primary key,
    username text unique,
    name text not null,
    pw text,
    tg_id integer unique,
    bio text not null default '',
    profile_title text not null default '',
    profile_color text not null default '#8b5cf6',
    profile_status text not null default 'На связи',
    profile_discoverable integer not null default 0,
    profile_positions text not null default '[]',
    theme text not null default 'cyber',
    tg_notify integer not null default 1,
    is_superadmin integer not null default 0,
    is_banned integer not null default 0,
    created real
);
create table if not exists teams(
    id integer primary key,
    name text not null,
    description text not null default '',
    accent text not null default '#7c3aed',
    is_public integer not null default 1,
    created real
);
create table if not exists members(
    team_id integer not null,
    user_id integer not null,
    role text not null,
    position text not null default 'Универсал',
    joined real,
    primary key(team_id, user_id)
);
create table if not exists requests(
    id integer primary key,
    team_id integer not null,
    user_id integer not null,
    message text not null default '',
    status text not null default 'pending',
    created real
);
create table if not exists invites(
    token text primary key,
    team_id integer not null,
    created_by integer,
    expires real,
    max_uses integer,
    uses integer not null default 0
);
create table if not exists stage_rights(
    team_id integer not null,
    position text not null,
    stage text not null,
    primary key(team_id, position, stage)
);
create table if not exists activity(
    id integer primary key,
    team_id integer not null,
    user_id integer,
    msg text not null,
    created real,
    task_id integer,
    project_id integer
);
create table if not exists projects(
    id integer primary key,
    team_id integer not null,
    section text not null default 'Основные',
    title text not null,
    description text not null default '',
    status text not null default 'Активен',
    created real
);
create table if not exists chapters(
    id integer primary key,
    team_id integer not null,
    project_id integer not null,
    number text not null,
    title text not null default '',
    status text not null default 'В работе',
    due text not null default '',
    lead_id integer,
    created real
);
create table if not exists tasks(
    id integer primary key,
    team_id integer not null,
    chapter_id integer not null,
    stage text not null,
    assignee integer,
    status text not null default 'Ожидает',
    due text not null default '',
    details text not null default '',
    created real,
    updated real
);
create table if not exists files(
    id integer primary key,
    team_id integer not null,
    project_id integer,
    chapter_id integer,
    name text not null,
    visibility text not null default 'team',
    uploader integer not null,
    created real
);
create table if not exists file_versions(
    id integer primary key,
    file_id integer not null,
    version integer not null,
    stored text not null,
    size integer not null,
    user_id integer not null,
    created real
);
create unique index if not exists idx_file_versions_unique on file_versions(file_id, version);
create index if not exists idx_members_user_team on members(user_id, team_id);
create index if not exists idx_requests_team_status on requests(team_id, status, created);
create index if not exists idx_projects_team_section on projects(team_id, section, id);
create index if not exists idx_chapters_project on chapters(project_id, id);
create index if not exists idx_tasks_team_status_due on tasks(team_id, status, due);
create index if not exists idx_tasks_assignee_status on tasks(assignee, status, updated);
create index if not exists idx_files_team_chapter on files(team_id, chapter_id, project_id);
create table if not exists file_log(
    id integer primary key,
    file_id integer,
    team_id integer not null,
    user_id integer not null,
    action text not null,
    detail text not null default '',
    created real
);
create table if not exists comments(
    id integer primary key,
    task_id integer not null,
    team_id integer not null,
    user_id integer not null,
    body text not null,
    created real
);
create table if not exists team_messages(
    id integer primary key,
    team_id integer not null,
    user_id integer not null,
    body text not null,
    created real not null
);
create index if not exists idx_team_messages_team_id on team_messages(team_id, id);
create table if not exists direct_messages(
    id integer primary key,
    sender_id integer not null,
    recipient_id integer not null,
    body text not null,
    created real not null,
    is_read integer not null default 0,
    check(sender_id != recipient_id)
);
create index if not exists idx_dm_pair_id on direct_messages(sender_id, recipient_id, id);
create index if not exists idx_dm_recipient_unread on direct_messages(recipient_id, is_read, id);
create table if not exists notes(
    id integer primary key,
    user_id integer not null,
    kind text not null default 'info',
    msg text not null,
    created real,
    read integer not null default 0
);
create table if not exists auth_attempts(
    attempt_key text primary key,
    attempts integer not null default 0,
    window_start real not null,
    blocked_until real not null default 0
);
"""


def verify_telegram(init_data, bot_token, max_age=3600):
    """Проверка подписи Telegram Mini App (initData)."""
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True)
        data = dict(pairs)
        if len(data) != len(pairs):
            return None
        got = data.pop("hash", None)
        if not got or not bot_token:
            return None
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
            return None
        auth_date = int(data.get("auth_date", "0"))
        now = int(time.time())
        if auth_date > now + 60 or now - auth_date > max_age:
            return None
        return json.loads(data["user"])
    except (ValueError, KeyError, TypeError):
        return None


def send_telegram_push(bot_token, tg_id, text_msg):
    """Неблокирующая попытка отправить уведомление в Telegram пользователю."""
    if not bot_token or not tg_id:
        return
    try:
        url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        payload = json.dumps({"chat_id": tg_id, "text": f"🚀 TEAM HUB\n{text_msg}"}).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2)
    except Exception:
        pass


def create_app(db_path=None, bot_token=None, quota_bytes=None):
    app = Flask(__name__)
    if os.environ.get("TRUST_PROXY") == "1":
        # Включать только при запуске за доверенным прокси (например, Render).
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app_env = (os.environ.get("APP_ENV") or "development").strip().lower()
    os.makedirs(app.instance_path, exist_ok=True)

    # Render по умолчанию использует временную файловую систему. Для постоянного
    # хранения задайте TEAMHUB_DATA_DIR=/var/data или отдельные DATABASE_PATH/UPLOAD_DIR.
    data_dir = os.path.abspath(os.environ.get("TEAMHUB_DATA_DIR") or app.instance_path)
    os.makedirs(data_dir, exist_ok=True)
    db_path = db_path or os.environ.get("DATABASE_PATH") or os.path.join(data_dir, "teamhub.db")
    if db_path != ":memory:":
        db_path = os.path.abspath(db_path)
        os.makedirs(os.path.dirname(db_path), exist_ok=True)

    bot_token = bot_token if bot_token is not None else (os.environ.get("TELEGRAM_BOT_TOKEN") or os.environ.get("BOT_TOKEN", ""))
    key_file = os.environ.get("SECRET_KEY_FILE") or os.path.join(data_dir, "secret.key")
    secret = os.environ.get("SECRET_KEY")
    if not secret:
        if app_env == "production":
            raise RuntimeError("В production необходимо задать сильный SECRET_KEY в переменных окружения.")
        os.makedirs(os.path.dirname(os.path.abspath(key_file)), exist_ok=True)
        try:
            with open(key_file, "x", encoding="utf-8") as f:
                f.write(secrets.token_urlsafe(48))
        except FileExistsError:
            pass
        with open(key_file, encoding="utf-8") as f:
            secret = f.read().strip()
    if len(secret) < 32:
        raise RuntimeError("SECRET_KEY слишком короткий: используйте случайную строку не короче 32 символов.")

    cross = os.environ.get("COOKIE_CROSS_SITE") == "1"
    # SameSite=None без Secure современные браузеры не принимают.
    secure_cookies = app_env == "production" or cross or os.environ.get("COOKIE_SECURE") == "1"
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="None" if cross else "Lax",
        SESSION_COOKIE_SECURE=secure_cookies,
        MAX_CONTENT_LENGTH=500 * 1024 * 1024,
    )
    default_upload_base = data_dir if db_path == ":memory:" else os.path.dirname(os.path.abspath(db_path))
    upload_dir = os.path.abspath(os.environ.get("UPLOAD_DIR") or os.path.join(default_upload_base, "uploads"))
    os.makedirs(upload_dir, exist_ok=True)
    quota = quota_bytes or int(os.environ.get("TEAM_QUOTA_MB", "2048")) * 1024 * 1024

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(db_path, timeout=20)
            g.db.row_factory = sqlite3.Row
            g.db.execute("pragma busy_timeout=20000")
        return g.db

    def q(sql, *a):
        return db().execute(sql, a)

    with sqlite3.connect(db_path, timeout=20) as c:
        c.execute("pragma journal_mode=WAL")
        c.execute("pragma busy_timeout=20000")
        c.executescript(SCHEMA)
        migrations = [
            "alter table users add column bio text not null default ''",
            "alter table users add column profile_title text not null default ''",
            "alter table users add column profile_color text not null default '#8b5cf6'",
            "alter table users add column profile_status text not null default 'На связи'",
            "alter table users add column profile_discoverable integer not null default 0",
            "alter table users add column profile_positions text not null default '[]'",
            "alter table users add column theme text not null default 'cyber'",
            "alter table users add column tg_notify integer not null default 1",
            "alter table users add column is_superadmin integer not null default 0",
            "alter table users add column is_banned integer not null default 0",
            "alter table teams add column accent text not null default '#7c3aed'",
            "alter table teams add column is_public integer not null default 1",
            "alter table requests add column message text not null default ''",
            "alter table activity add column task_id integer",
            "alter table activity add column project_id integer",
            "alter table projects add column section text not null default 'Основные'",
            "alter table projects add column status text not null default 'Активен'",
            "alter table chapters add column status text not null default 'В работе'",
            "alter table chapters add column due text not null default ''",
            "alter table chapters add column lead_id integer",
            "alter table files add column project_id integer",
        ]
        for sql_m in migrations:
            try:
                c.execute(sql_m)
            except sqlite3.OperationalError as exc:
                # Повторный запуск безопасен: игнорируем только уже существующий столбец.
                if "duplicate column name" not in str(exc).lower():
                    raise
        c.execute("delete from auth_attempts where window_start < ?", (time.time() - 86400,))

    @app.after_request
    def harden(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if secure_cookies:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp

    @app.teardown_appcontext
    def close(_):
        d = g.pop("db", None)
        if d:
            d.close()

    @app.errorhandler(HTTPException)
    def on_err(e):
        if request.path.startswith("/api/"):
            return jsonify(error=e.description), e.code
        return render_template_string(INDEX_HTML, bot_configured=bool(bot_token), mini_mode=request.path == "/miniapp"), e.code

    @app.before_request
    def csrf():
        if request.method in ("GET", "HEAD", "OPTIONS") or not session.get("uid"):
            return
        if not hmac.compare_digest(request.headers.get("X-CSRF-Token", ""), session.get("csrf", "")):
            abort(403, "Неверный CSRF-токен.")

    def body():
        payload = request.get_json(silent=True)
        if payload is None:
            return {}
        if not isinstance(payload, dict):
            abort(400, "Тело JSON-запроса должно быть объектом.")
        return payload

    def text(v, lo, hi, what):
        v = (v or "").strip() if isinstance(v, str) else ""
        if not lo <= len(v) <= hi:
            abort(400, f"{what}: от {lo} до {hi} символов.")
        return v

    def me():
        u = q("select * from users where id=?", session["uid"]).fetchone() if session.get("uid") else None
        if not u:
            abort(401, "Нужно войти в аккаунт.")
        if u["is_banned"]:
            session.clear()
            abort(403, "Аккаунт заблокирован администратором платформы.")
        return u

    def login(uid):
        session.clear()
        session.update(uid=uid, csrf=secrets.token_hex(16))

    def need(team_id, min_role="member"):
        u = me()
        m = q("select * from members where team_id=? and user_id=?", team_id, u["id"]).fetchone()
        if not m:
            abort(404, "Команда не найдена.")
        if RANK[m["role"]] < RANK[min_role]:
            abort(403, "Недостаточно прав.")
        return m

    def act(team_id, msg, task_id=None, project_id=None):
        q(
            "insert into activity(team_id,user_id,msg,created,task_id,project_id) values(?,?,?,?,?,?)",
            team_id,
            session.get("uid"),
            msg,
            time.time(),
            task_id,
            project_id,
        )

    def notify(user_id, msg, kind="info"):
        q("insert into notes(user_id,kind,msg,created) values(?,?,?,?)", user_id, kind, msg, time.time())
        u = q("select tg_id, tg_notify from users where id=?", user_id).fetchone()
        if u and u["tg_id"] and u["tg_notify"]:
            send_telegram_push(bot_token, u["tg_id"], msg)

    def add_member(team_id, user_id, role="member"):
        q("insert or ignore into members(team_id,user_id,role,joined) values(?,?,?,?)", team_id, user_id, role, time.time())

    def public_user(u):
        try:
            profile_positions = [x for x in json.loads(u["profile_positions"] or "[]") if x in POSITIONS]
        except (TypeError, ValueError):
            profile_positions = []
        return {
            "id": u["id"],
            "name": u["name"],
            "username": u["username"],
            "bio": u["bio"],
            "profile_title": u["profile_title"],
            "profile_color": u["profile_color"],
            "profile_status": u["profile_status"],
            "profile_discoverable": bool(u["profile_discoverable"]),
            "profile_positions": profile_positions,
            "theme": u["theme"],
            "tg_notify": bool(u["tg_notify"]),
            "telegram_linked": bool(u["tg_id"]),
            "has_password": bool(u["pw"]),
            "created": u["created"],
        }

    def today():
        return datetime.date.today().isoformat()

    def soon_deadline():
        return (datetime.date.today() + datetime.timedelta(days=2)).isoformat()

    def date_or_empty(v):
        if not v:
            return ""
        try:
            return datetime.date.fromisoformat(v).isoformat()
        except (ValueError, TypeError):
            abort(400, "Дата должна быть в формате ГГГГ-ММ-ДД.")

    def one(sql, *a, what="Не найдено."):
        r = q(sql, *a).fetchone()
        if not r:
            abort(404, what)
        return r

    # ---------- Веб-интерфейс (Mini App + Desktop/Mobile) ----------
    @app.get("/")
    def index():
        return render_template_string(INDEX_HTML, bot_configured=bool(bot_token), mini_mode=False)

    @app.get("/miniapp")
    def miniapp():
        # Облегчённая оболочка использует те же API, аккаунты и базу данных.
        return render_template_string(INDEX_HTML, bot_configured=bool(bot_token), mini_mode=True)

    @app.get("/manifest.webmanifest")
    def pwa_manifest():
        return jsonify({"name": "TEAM HUB — Creative Operations", "short_name": "TEAM HUB",
                        "description": "Рабочее пространство команд переводчиков и редакторов",
                        "start_url": "/", "scope": "/", "display": "standalone",
                        "background_color": "#090b10", "theme_color": "#090b10",
                        "icons": [{"src": "/app-icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}],
                        "categories": ["productivity", "social"]}), 200, {"Content-Type": "application/manifest+json"}

    @app.get("/app-icon.svg")
    def pwa_icon():
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" rx="116" fill="#090b10"/><path d="M100 350V162h64l92 112 92-112h64v188h-68V263l-88 104-88-104v87z" fill="#9fe3c5"/><circle cx="404" cy="108" r="28" fill="#9fe3c5"/></svg>'
        return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/sw.js")
    def service_worker():
        worker = """const CACHE='teamhub-shell-v2';
self.addEventListener('install',event=>event.waitUntil((async()=>{const c=await caches.open(CACHE);await c.addAll(['/','/manifest.webmanifest','/app-icon.svg']);await self.skipWaiting();})()));
self.addEventListener('activate',event=>event.waitUntil((async()=>{for(const k of await caches.keys())if(k!==CACHE)await caches.delete(k);await self.clients.claim();})()));
self.addEventListener('fetch',event=>{const u=new URL(event.request.url);if(event.request.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/api/'))return;if(event.request.mode==='navigate'){event.respondWith(fetch(event.request).then(r=>{if(r.ok){const copy=r.clone();caches.open(CACHE).then(c=>c.put('/',copy));}return r;}).catch(()=>caches.match('/')));}});
"""
        return Response(worker, mimetype="application/javascript", headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

    @app.get("/api/health")
    def health():
        return jsonify(status="ok", service="TEAM HUB", version="0.16.0-beta", tg_configured=bool(bot_token))

    def auth_attempt_key(username, purpose="login"):
        raw = f"{purpose}\0{(username or '').strip().lower()}\0{request.remote_addr or 'unknown'}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def check_auth_limit(key):
        row = q("select blocked_until from auth_attempts where attempt_key=?", key).fetchone()
        if row and row["blocked_until"] > time.time():
            abort(429, "Слишком много попыток. Подождите 15 минут.")

    def record_auth_attempt(key):
        now = time.time()
        row = q("select attempts,window_start from auth_attempts where attempt_key=?", key).fetchone()
        if not row or now - row["window_start"] >= 900:
            q("insert into auth_attempts(attempt_key,attempts,window_start,blocked_until) values(?,1,?,0) "
              "on conflict(attempt_key) do update set attempts=1,window_start=excluded.window_start,blocked_until=0", key, now)
            return
        attempts = row["attempts"] + 1
        blocked_until = now + 900 if attempts >= 10 else 0
        q("update auth_attempts set attempts=?,blocked_until=? where attempt_key=?", attempts, blocked_until, key)

    # ---------- Аккаунт и личный кабинет ----------
    @app.post("/api/auth/register")
    def register():
        b = body()
        name = text(b.get("name"), 1, 40, "Имя")
        raw_username = b.get("username")
        username = raw_username.strip().lower() if isinstance(raw_username, str) else ""
        if not re.fullmatch(r"[a-z0-9_]{3,32}", username):
            abort(400, "Логин: 3-32 символа, латиница, цифры и _.")
        password = b.get("password")
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            abort(400, "Пароль: от 8 до 128 символов.")
        reg_key = auth_attempt_key("", "register")
        check_auth_limit(reg_key)
        try:
            cur = q(
                "insert into users(username,name,pw,created) values(?,?,?,?)",
                username,
                name,
                generate_password_hash(password),
                time.time(),
            )
        except sqlite3.IntegrityError:
            record_auth_attempt(reg_key)
            db().commit()
            abort(409, "Логин уже занят.")
        record_auth_attempt(reg_key)
        db().commit()
        login(cur.lastrowid)
        return jsonify(ok=True, csrf=session["csrf"]), 201

    @app.post("/api/auth/login")
    def do_login():
        b = body()
        raw_username = b.get("username")
        username = raw_username.strip().lower() if isinstance(raw_username, str) else ""
        password = b.get("password")
        if not isinstance(password, str) or len(password) > 128:
            abort(401, "Неверный логин или пароль.")
        key = auth_attempt_key(username)
        ip_key = auth_attempt_key("", "login-ip")
        check_auth_limit(key)
        check_auth_limit(ip_key)
        u = q("select * from users where username=?", username).fetchone()
        if not u or not u["pw"] or not check_password_hash(u["pw"], password):
            record_auth_attempt(key)
            record_auth_attempt(ip_key)
            db().commit()
            abort(401, "Неверный логин или пароль.")
        if u["is_banned"]:
            abort(403, "Аккаунт заблокирован.")
        q("delete from auth_attempts where attempt_key in (?,?)", key, ip_key)
        db().commit()
        login(u["id"])
        return jsonify(ok=True, csrf=session["csrf"])

    @app.post("/api/auth/telegram")
    def telegram():
        max_age = min(max(int(os.environ.get("TELEGRAM_INITDATA_MAX_AGE", "3600")), 60), 86400)
        tg = verify_telegram(body().get("initData") or "", bot_token, max_age=max_age)
        if not tg or "id" not in tg:
            abort(401, "Не удалось подтвердить вход через Telegram.")
        u = q("select * from users where tg_id=?", tg["id"]).fetchone()
        if not u:
            name = (tg.get("first_name") or tg.get("username") or "Участник")[:40]
            uname = (tg.get("username") or "").lower()
            if not re.fullmatch(r"[a-z0-9_]{3,32}", uname):
                uname = ""
            if uname and q("select 1 from users where username=?", uname).fetchone():
                uname = None
            cur = q(
                "insert into users(username,name,tg_id,created) values(?,?,?,?)",
                uname or None,
                name,
                tg["id"],
                time.time(),
            )
            db().commit()
            uid = cur.lastrowid
        else:
            if u["is_banned"]:
                abort(403, "Аккаунт заблокирован.")
            uid = u["id"]
        login(uid)
        return jsonify(ok=True, csrf=session["csrf"])

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get("/api/me")
    def whoami():
        if not session.get("uid"):
            return jsonify(user=None, tg_configured=bool(bot_token))
        u = me()
        teams = q(
            """select t.id,t.name,t.description,t.accent,m.role,m.position,
               (select count(*) from members where team_id=t.id) as members_count
               from teams t join members m on m.team_id=t.id where m.user_id=? order by t.name""",
            u["id"],
        ).fetchall()
        my_tasks = q(
            """select k.*, c.number as chapter_number, p.id as project_id, p.title as project_title, t.name as team_name
               from tasks k join chapters c on c.id=k.chapter_id join projects p on p.id=c.project_id join teams t on t.id=k.team_id
               where k.assignee=?
                 and exists(select 1 from members m where m.team_id=k.team_id and m.user_id=?)
               order by k.status='Готово', k.due='', k.due, k.id desc limit 100""",
            u["id"],
            u["id"],
        ).fetchall()
        my_projects = q(
            """select distinct p.*, t.name as team_name from projects p
               join teams t on t.id=p.team_id
               join members m on m.team_id=t.id and m.user_id=?
               order by p.id desc limit 50""",
            u["id"],
        ).fetchall()
        done_history = q(
            """select k.id,k.stage,k.updated,c.number as chapter_number,p.title as project_title,t.name as team_name
               from tasks k join chapters c on c.id=k.chapter_id join projects p on p.id=c.project_id join teams t on t.id=k.team_id
               where k.assignee=? and k.status='Готово'
                 and exists(select 1 from members m where m.team_id=k.team_id and m.user_id=?)
               order by k.updated desc limit 50""",
            u["id"],
            u["id"],
        ).fetchall()
        unread = q("select count(*) as c from notes where user_id=? and read=0", u["id"]).fetchone()["c"]
        t_list = []
        for t_row in my_tasks:
            d = dict(t_row)
            d["overdue"] = bool(d["due"]) and d["due"] < today() and d["status"] != "Готово"
            d["due_soon"] = bool(d["due"]) and today() <= d["due"] <= soon_deadline() and d["status"] != "Готово"
            t_list.append(d)
        return jsonify(
            user=public_user(u),
            platform_admin=bool(u["is_superadmin"]),
            bootstrap_available=bool(os.environ.get("PLATFORM_BOOTSTRAP_TOKEN")) and not bool(q("select 1 from users where is_superadmin=1 limit 1").fetchone()),
            csrf=session["csrf"],
            teams=[dict(t) for t in teams],
            my_tasks=t_list,
            my_projects=[dict(p) for p in my_projects],
            done_history=[dict(h) for h in done_history],
            unread_notes=unread,
            positions=POSITIONS,
            stages=STAGES,
            statuses=STATUSES,
            chapter_statuses=CHAPTER_STATUSES,
        )

    @app.patch("/api/me")
    def update_me():
        u = me()
        b = body()
        if "name" in b:
            nm = text(b.get("name"), 1, 40, "Имя")
            q("update users set name=? where id=?", nm, u["id"])
        if "bio" in b:
            q("update users set bio=? where id=?", (b.get("bio") or "").strip()[:240], u["id"])
        if "profile_title" in b:
            q("update users set profile_title=? where id=?", (b.get("profile_title") or "").strip()[:60], u["id"])
        if "profile_status" in b:
            status = (b.get("profile_status") or "На связи").strip()
            if status not in ("На связи", "Занят", "Не беспокоить", "В отпуске"):
                abort(400, "Недопустимый статус профиля.")
            q("update users set profile_status=? where id=?", status, u["id"])
        if "profile_color" in b:
            color = (b.get("profile_color") or "").lower()
            if not re.fullmatch(r"#[0-9a-f]{6}", color):
                abort(400, "Цвет профиля должен быть в формате HEX.")
            q("update users set profile_color=? where id=?", color, u["id"])
        if "profile_discoverable" in b:
            if not isinstance(b["profile_discoverable"], bool):
                abort(400, "Параметр видимости профиля должен быть true или false.")
            q("update users set profile_discoverable=? where id=?", 1 if b["profile_discoverable"] else 0, u["id"])
        if "profile_positions" in b:
            selected = b["profile_positions"]
            if not isinstance(selected, list) or any(not isinstance(x, str) or x not in POSITIONS for x in selected):
                abort(400, "Выберите специализации из предложенного списка.")
            selected = list(dict.fromkeys(selected))[:len(POSITIONS)]
            q("update users set profile_positions=? where id=?", json.dumps(selected, ensure_ascii=False), u["id"])
        if "theme" in b and b["theme"] in ("light", "dark", "rgb", "cyber", "emerald", "crimson", "amber"):
            q("update users set theme=? where id=?", b["theme"], u["id"])
        if "tg_notify" in b:
            q("update users set tg_notify=? where id=?", 1 if b["tg_notify"] else 0, u["id"])
        if "password" in b and b["password"] not in (None, ""):
            new_password = b["password"]
            if not isinstance(new_password, str) or not 8 <= len(new_password) <= 128:
                abort(400, "Новый пароль должен содержать от 8 до 128 символов.")
            if u["pw"]:
                current_password = b.get("current_password")
                if not isinstance(current_password, str) or not check_password_hash(u["pw"], current_password):
                    abort(403, "Для смены пароля введите текущий пароль.")
            q("update users set pw=? where id=?", generate_password_hash(new_password), u["id"])
        db().commit()
        return jsonify(ok=True)

    @app.post("/api/me/telegram/link")
    def link_telegram_account():
        u = me()
        if not bot_token:
            abort(503, "Telegram-бот ещё не подключён на сервере.")
        init_data = body().get("initData")
        tg = verify_telegram(init_data or "", bot_token)
        if not tg or not isinstance(tg.get("id"), int):
            abort(401, "Не удалось подтвердить Telegram-сессию. Откройте Mini App из Telegram.")
        linked = q("select id from users where tg_id=?", tg["id"]).fetchone()
        if linked and linked["id"] != u["id"]:
            abort(409, "Этот Telegram уже привязан к другому аккаунту TEAM HUB.")
        q("update users set tg_id=? where id=?", tg["id"], u["id"])
        db().commit()
        return jsonify(ok=True, telegram_linked=True)

    @app.delete("/api/me/telegram/link")
    def unlink_telegram_account():
        u = me()
        if not u["pw"]:
            abort(400, "Сначала задайте пароль аккаунта, иначе вы потеряете способ входа через Telegram.")
        q("update users set tg_id=NULL,tg_notify=0 where id=?", u["id"])
        db().commit()
        return jsonify(ok=True, telegram_linked=False)

    # ---------- Команды и поиск ----------
    @app.post("/api/teams")
    def create_team():
        u, b = me(), body()
        accent = b.get("accent") if b.get("accent") in ("#7c3aed", "#06b6d4", "#10b981", "#f43f5e", "#f59e0b") else "#7c3aed"
        cur = q(
            "insert into teams(name,description,accent,is_public,created) values(?,?,?,?,?)",
            text(b.get("name"), 2, 60, "Название команды"),
            (b.get("description") or "").strip()[:300],
            accent,
            1 if b.get("is_public", True) else 0,
            time.time(),
        )
        tid = cur.lastrowid
        add_member(tid, u["id"], "owner")
        for pos, sts in DEFAULT_RIGHTS.items():
            for s in sts:
                q("insert into stage_rights values(?,?,?)", tid, pos, s)
        act(tid, "создал(а) команду")
        db().commit()
        return jsonify(id=tid), 201

    @app.get("/api/teams/leaderboard")
    def team_leaderboard():
        me()
        rows = q("""select t.id,t.name,t.accent,count(distinct m.user_id) as members,
            count(distinct p.id) as projects,
            (select count(*) from tasks k where k.team_id=t.id and k.status='Готово') as completed,
            (count(distinct m.user_id)*3 + count(distinct p.id)*5 +
             (select count(*) from tasks k where k.team_id=t.id and k.status='Готово')*2) as score
            from teams t left join members m on m.team_id=t.id left join projects p on p.team_id=t.id
            where t.is_public=1 group by t.id order by score desc,t.name limit 50""").fetchall()
        return jsonify([dict(r, rank=i+1) for i,r in enumerate(rows)])

    @app.get("/api/teams/<int:tid>/leaderboard")
    def member_leaderboard(tid):
        need(tid)
        rows = q("""select u.id,u.name,u.username,u.profile_title,u.profile_color,u.profile_status,m.position,
            sum(case when k.status='Готово' then 1 else 0 end) as completed,
            sum(case when k.status!='Готово' then 1 else 0 end) as active,
            (coalesce(sum(case when k.status='Готово' then 1 else 0 end),0)*10 + count(k.id)) as score
            from members m join users u on u.id=m.user_id
            left join tasks k on k.team_id=m.team_id and k.assignee=m.user_id
            where m.team_id=? group by u.id order by score desc,u.name""",tid).fetchall()
        result=[]
        for i,r in enumerate(rows):
            d=dict(r); d["rank"]=i+1
            done=d["completed"] or 0
            d["achievements"]=[x for x,n in (("Первый шаг",1),("В деле",10),("Мастер процесса",50),("Легенда команды",100)) if done>=n]
            result.append(d)
        return jsonify(result)

    @app.get("/api/teams/search")
    def search_teams():
        u = me()
        s = "%" + (request.args.get("q") or "").strip().replace("%", "").replace("_", "") + "%"
        rows = q(
            """select t.id,t.name,t.description,t.accent,
               (select count(*) from members where team_id=t.id) as members,
               (select count(*) from projects where team_id=t.id) as projects,
               exists(select 1 from members where team_id=t.id and user_id=?) as is_member,
               exists(select 1 from requests where team_id=t.id and user_id=? and status='pending') as is_pending
               from teams t where t.is_public=1 and (t.name like ? or t.description like ?) order by members desc, t.name limit 30""",
            u["id"],
            u["id"],
            s,
            s,
        ).fetchall()
        return jsonify([dict(r) for r in rows])

    @app.get("/api/specialists")
    def search_specialists():
        current = me()
        raw_query = (request.args.get("q") or "").strip()[:60]
        search = "%" + raw_query.replace("%", "").replace("_", "") + "%"
        position = (request.args.get("position") or "").strip()
        if position and position not in POSITIONS:
            abort(400, "Неизвестная специализация.")
        sql = """select id,name,username,bio,profile_title,profile_color,profile_status,profile_positions
                 from users where profile_discoverable=1 and is_banned=0 and id!=?"""
        params = [current["id"]]
        if raw_query:
            sql += " and (name like ? or username like ? or profile_title like ? or bio like ?)"
            params.extend([search] * 4)
        if position:
            sql += " and profile_positions like ?"
            params.append('%"' + position.replace('"', '') + '"%')
        sql += " order by case profile_status when 'На связи' then 0 when 'Занят' then 1 else 2 end, name collate nocase limit 60"
        rows = q(sql, *params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["profile_positions"] = [x for x in json.loads(item["profile_positions"] or "[]") if x in POSITIONS]
            except (TypeError, ValueError):
                item["profile_positions"] = []
            result.append(item)
        return jsonify(result)

    @app.get("/api/teams/<int:tid>")
    def get_team(tid):
        m = need(tid)
        t = q("select id,name,description,accent,is_public,created from teams where id=?", tid).fetchone()
        return jsonify(**dict(t), my_role=m["role"], my_position=m["position"])

    @app.patch("/api/teams/<int:tid>")
    def update_team(tid):
        need(tid, "admin")
        b = body()
        if "name" in b:
            q("update teams set name=? where id=?", text(b.get("name"), 2, 60, "Название"), tid)
        if "description" in b:
            q("update teams set description=? where id=?", (b.get("description") or "").strip()[:300], tid)
        if "accent" in b and b["accent"] in ("#7c3aed", "#06b6d4", "#10b981", "#f43f5e", "#f59e0b"):
            q("update teams set accent=? where id=?", b["accent"], tid)
        if "is_public" in b:
            if not isinstance(b["is_public"], bool):
                abort(400, "Параметр публичности должен быть true или false.")
            q("update teams set is_public=? where id=?", 1 if b["is_public"] else 0, tid)
        act(tid, "обновил(а) настройки команды")
        db().commit()
        return jsonify(ok=True)

    # ---------- Заявки и приглашения ----------
    @app.post("/api/teams/<int:tid>/join")
    def join_team(tid):
        u = me()
        t = q("select id,name,is_public from teams where id=?", tid).fetchone()
        if not t or not t["is_public"]:
            abort(404, "Команда не найдена или закрыта для заявок.")
        if q("select 1 from members where team_id=? and user_id=?", tid, u["id"]).fetchone():
            abort(409, "Вы уже в этой команде.")
        if q("select 1 from requests where team_id=? and user_id=? and status='pending'", tid, u["id"]).fetchone():
            abort(409, "Заявка уже отправлена.")
        msg = (body().get("message") or "").strip()[:200]
        q("insert into requests(team_id,user_id,message,created) values(?,?,?,?)", tid, u["id"], msg, time.time())
        for m in q("select user_id from members where team_id=? and role in ('owner','admin','manager')", tid).fetchall():
            notify(m["user_id"], f"Новая заявка в «{t['name']}» от {u['name']}", "request")
        db().commit()
        return jsonify(ok=True), 201

    @app.get("/api/teams/<int:tid>/requests")
    def requests_list(tid):
        need(tid, "manager")
        rows = q(
            "select r.id,r.message,r.created,u.id as user_id,u.name,u.username,u.bio from requests r join users u on u.id=r.user_id where r.team_id=? and r.status='pending' order by r.created",
            tid,
        ).fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/requests/<int:rid>/<verdict>")
    def resolve_request(rid, verdict):
        if verdict not in ("approve", "decline"):
            abort(404)
        r = q("select * from requests where id=? and status='pending'", rid).fetchone()
        if not r:
            abort(404, "Заявка не найдена.")
        need(r["team_id"], "manager")
        name = q("select name from teams where id=?", r["team_id"]).fetchone()["name"]
        if verdict == "approve":
            add_member(r["team_id"], r["user_id"])
        q("update requests set status=? where id=?", "approved" if verdict == "approve" else "declined", rid)
        notify(r["user_id"], f"Заявка в команду «{name}» {'принята' if verdict == 'approve' else 'отклонена'}", "request")
        act(r["team_id"], "принял(а) заявку" if verdict == "approve" else "отклонил(а) заявку")
        db().commit()
        return jsonify(ok=True)

    @app.post("/api/teams/<int:tid>/invites")
    def make_invite(tid):
        need(tid, "manager")
        b = body()
        try:
            days = min(max(int(b.get("days") or 7), 1), 30)
            uses = int(b["max_uses"]) if b.get("max_uses") not in (None, "") else None
        except (TypeError, ValueError):
            abort(400, "Срок и лимит приглашения должны быть числами.")
        if uses is not None and not 1 <= uses <= 1000:
            abort(400, "Лимит использований: от 1 до 1000.")
        token = secrets.token_urlsafe(12)
        q("insert into invites values(?,?,?,?,?,0)", token, tid, session["uid"], time.time() + days * 86400, uses)
        db().commit()
        return jsonify(token=token), 201

    @app.get("/api/teams/<int:tid>/invites")
    def list_invites(tid):
        need(tid, "manager")
        rows = q("select token,expires,max_uses,uses from invites where team_id=? and expires>? order by expires desc", tid, time.time()).fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/invites/<token>/accept")
    def accept_invite(token):
        # Приглашение НЕ выдаёт доступ автоматически: оно создаёт заявку,
        # которую должен одобрить менеджер команды.
        u = me()
        inv = q("select * from invites where token=?", token).fetchone()
        now = time.time()
        if not inv or inv["expires"] < now or (inv["max_uses"] and inv["uses"] >= inv["max_uses"]):
            abort(404, "Приглашение недействительно или истекло.")
        if q("select 1 from members where team_id=? and user_id=?", inv["team_id"], u["id"]).fetchone():
            abort(409, "Вы уже состоите в этой команде.")
        if q("select 1 from requests where team_id=? and user_id=? and status='pending'", inv["team_id"], u["id"]).fetchone():
            abort(409, "Заявка в эту команду уже отправлена.")

        # Условное обновление защищает лимит использований при одновременных запросах.
        cur = q(
            """update invites set uses=uses+1
               where token=? and expires>? and (max_uses is null or uses<max_uses)""",
            token, now
        )
        if cur.rowcount != 1:
            abort(409, "Лимит приглашения исчерпан или оно истекло.")
        q(
            "insert into requests(team_id,user_id,message,status,created) values(?,?,?,'pending',?)",
            inv["team_id"], u["id"], "Заявка по приглашению", now
        )
        team = q("select name from teams where id=?", inv["team_id"]).fetchone()
        for manager in q(
            "select user_id from members where team_id=? and role in ('owner','admin','manager')",
            inv["team_id"]
        ).fetchall():
            notify(manager["user_id"], f"Новая заявка по приглашению в «{team['name']}» от {u['name']}", "request")
        db().commit()
        return jsonify(ok=True, pending=True, team_id=inv["team_id"]), 202

    # ---------- Участники, профили и права ----------
    @app.get("/api/teams/<int:tid>/members")
    def members(tid):
        need(tid)
        rows = q(
            """select u.id,u.name,u.username,u.bio,m.role,m.position,m.joined,
               (select count(*) from tasks where team_id=? and assignee=u.id and status='Готово') as done_tasks,
               (select count(*) from tasks where team_id=? and assignee=u.id and status!='Готово') as active_tasks
               from members m join users u on u.id=m.user_id where m.team_id=? order by m.joined""",
            tid,
            tid,
            tid,
        ).fetchall()
        return jsonify([dict(r) for r in rows])

    @app.patch("/api/teams/<int:tid>/members/<int:uid>")
    def update_member(tid, uid):
        caller = need(tid, "manager")
        t = q("select * from members where team_id=? and user_id=?", tid, uid).fetchone()
        if not t:
            abort(404, "Участник не найден.")
        b = body()
        if t["role"] == "owner" or (uid != session["uid"] and RANK[t["role"]] >= RANK[caller["role"]]):
            abort(403, "Недостаточно прав.")
        if "role" in b:
            if RANK[caller["role"]] < RANK["admin"] or uid == session["uid"]:
                abort(403, "Менять роли может администратор, и не себе.")
            if b["role"] not in ("member", "manager", "admin") or (b["role"] == "admin" and caller["role"] != "owner"):
                abort(403, "Недопустимая роль.")
            q("update members set role=? where team_id=? and user_id=?", b["role"], tid, uid)
        if "position" in b:
            if b["position"] not in POSITIONS:
                abort(400, "Неизвестная должность.")
            q("update members set position=? where team_id=? and user_id=?", b["position"], tid, uid)
        act(tid, "изменил(а) роль или должность участника")
        db().commit()
        return jsonify(ok=True)

    @app.delete("/api/teams/<int:tid>/members/<int:uid>")
    def remove_member(tid, uid):
        caller = need(tid)
        t = q("select * from members where team_id=? and user_id=?", tid, uid).fetchone()
        if not t:
            abort(404, "Участник не найден.")
        if t["role"] == "owner":
            abort(403, "Владелец не может покинуть команду.")
        if uid != session["uid"] and (RANK[caller["role"]] < RANK["manager"] or RANK[t["role"]] >= RANK[caller["role"]]):
            abort(403, "Недостаточно прав.")
        q("delete from members where team_id=? and user_id=?", tid, uid)
        act(tid, "покинул(а) команду" if uid == session["uid"] else "исключил(а) участника")
        db().commit()
        return jsonify(ok=True)

    @app.post("/api/teams/<int:tid>/transfer-ownership")
    def transfer_team_ownership(tid):
        caller = need(tid, "owner")
        b = body()
        connection = db()
        connection.execute("BEGIN IMMEDIATE")
        still_owner = q("select 1 from members where team_id=? and user_id=? and role='owner'", tid, session["uid"]).fetchone()
        if not still_owner:
            connection.rollback()
            abort(403, "Владение командой уже передано другому участнику.")
        try:
            target_uid = int(b.get("user_id"))
        except (TypeError, ValueError):
            abort(400, "Укажите корректный ID нового владельца.")
        if target_uid == session["uid"]:
            abort(400, "Вы уже являетесь владельцем команды.")
        target = q("select m.role,u.is_banned from members m join users u on u.id=m.user_id where m.team_id=? and m.user_id=?", tid, target_uid).fetchone()
        if not target:
            abort(404, "Новый владелец должен состоять в этой команде.")
        if target["is_banned"]:
            abort(400, "Заблокированный аккаунт не может стать владельцем команды.")
        # Два изменения выполняются в одной транзакции, чтобы в команде
        # не оказалось двух владельцев или вообще не осталось владельца.
        q("update members set role='admin' where team_id=? and user_id=?", tid, session["uid"])
        q("update members set role='owner' where team_id=? and user_id=?", tid, target_uid)
        act(tid, "передал(а) владение командой новому владельцу")
        db().commit()
        team_name = q("select name from teams where id=?", tid).fetchone()["name"]
        notify(target_uid, f"Вы стали владельцем команды «{team_name}»", "role")
        db().commit()
        return jsonify(ok=True, owner_id=target_uid)

    @app.get("/api/teams/<int:tid>/permissions")
    def get_rights(tid):
        need(tid)
        out = {p: [] for p in POSITIONS}
        for r in q("select position,stage from stage_rights where team_id=?", tid).fetchall():
            out.setdefault(r["position"], []).append(r["stage"])
        return jsonify(out)

    @app.put("/api/teams/<int:tid>/permissions")
    def set_rights(tid):
        need(tid, "admin")
        b = body()
        if set(b) - set(POSITIONS) or any(not isinstance(v, list) or set(v) - set(STAGES) for v in b.values()):
            abort(400, "Неверный формат прав.")
        for pos, sts in b.items():
            q("delete from stage_rights where team_id=? and position=?", tid, pos)
            for s in set(sts):
                q("insert into stage_rights values(?,?,?)", tid, pos, s)
        act(tid, "изменил(а) права должностей")
        db().commit()
        return jsonify(ok=True)

    # ---------- Личные сообщения ----------
    def can_direct_message(user_a, user_b):
        if user_a == user_b:
            return False
        return bool(q(
            """select 1 where exists(select 1 from users where id=? and is_banned=0) and (
                 exists(select 1 from members a join members b on b.team_id=a.team_id
                        where a.user_id=? and b.user_id=?)
                 or exists(select 1 from users where id=? and profile_discoverable=1 and is_banned=0)
                 or exists(select 1 from direct_messages d where
                           (d.sender_id=? and d.recipient_id=?) or (d.sender_id=? and d.recipient_id=?)))""",
            user_b, user_a, user_b, user_b, user_a, user_b, user_b, user_a,
        ).fetchone())

    @app.get("/api/messages")
    def direct_message_inbox():
        uid = me()["id"]
        rows = q(
            """select u.id,u.name,u.username,u.profile_title,u.profile_color,u.profile_status,
               (select d.body from direct_messages d
                where (d.sender_id= u.id and d.recipient_id=?) or (d.sender_id=? and d.recipient_id=u.id)
                order by d.id desc limit 1) as last_body,
               (select d.created from direct_messages d
                where (d.sender_id=u.id and d.recipient_id=?) or (d.sender_id=? and d.recipient_id=u.id)
                order by d.id desc limit 1) as last_created,
               (select count(*) from direct_messages d where d.sender_id=u.id and d.recipient_id=? and d.is_read=0) as unread
               from users u where u.id in (
                 select b.user_id from members a join members b on b.team_id=a.team_id
                 where a.user_id=? and b.user_id!=?
                 union
                 select case when d.sender_id=? then d.recipient_id else d.sender_id end
                 from direct_messages d where d.sender_id=? or d.recipient_id=?
               ) and u.is_banned=0
               order by coalesce(last_created,0) desc,u.name collate nocase""",
            uid, uid, uid, uid, uid, uid, uid, uid, uid, uid,
        ).fetchall()
        return jsonify([dict(r) for r in rows])

    @app.get("/api/messages/<int:uid>")
    def direct_message_history(uid):
        current = me()["id"]
        if not can_direct_message(current, uid):
            abort(404, "Личные сообщения доступны участникам общих команд и пользователям с открытым профилем.")
        rows = q(
            """select d.id,d.sender_id,d.recipient_id,d.body,d.created,d.is_read,
               u.name,u.profile_title,u.profile_color
               from direct_messages d join users u on u.id=d.sender_id
               where (d.sender_id=? and d.recipient_id=?) or (d.sender_id=? and d.recipient_id=?)
               order by d.id desc limit 100""",
            current, uid, uid, current,
        ).fetchall()
        q("update direct_messages set is_read=1 where sender_id=? and recipient_id=? and is_read=0", uid, current)
        db().commit()
        return jsonify([dict(r) for r in reversed(rows)])

    @app.post("/api/messages/<int:uid>")
    def direct_message_send(uid):
        current = me()["id"]
        if not can_direct_message(current, uid):
            abort(404, "Нельзя отправить сообщение этому пользователю.")
        b = body()
        message = text(b.get("body"), 1, 2000, "Сообщение")
        now = time.time()
        recent = q("select count(*) as c from direct_messages where sender_id=? and recipient_id=? and created>?", current, uid, now - 3600).fetchone()["c"]
        if recent >= 30:
            abort(429, "Слишком много сообщений одному собеседнику. Попробуйте позже.")
        cur = q(
            "insert into direct_messages(sender_id,recipient_id,body,created) values(?,?,?,?)",
            current, uid, message, now,
        )
        sender = q("select name from users where id=?", current).fetchone()
        notify(uid, f"Новое личное сообщение от {sender['name']}", "message")
        db().commit()
        return jsonify(ok=True, id=cur.lastrowid, created=now), 201

    # ---------- Аналитика и история ----------
    @app.get("/api/teams/<int:tid>/analytics")
    def team_analytics(tid):
        need(tid)
        td = today()
        total_chapters = q("select count(*) as c from chapters where team_id=?", tid).fetchone()["c"]
        done_chapters = q("select count(*) as c from chapters where team_id=? and status in ('Готово','Опубликовано')", tid).fetchone()["c"]
        total_tasks = q("select count(*) as c from tasks where team_id=?", tid).fetchone()["c"]
        done_tasks = q("select count(*) as c from tasks where team_id=? and status='Готово'", tid).fetchone()["c"]
        overdue_tasks = q("select count(*) as c from tasks where team_id=? and due!='' and due<? and status!='Готово'", tid, td).fetchone()["c"]
        per_member = q(
            """select u.id,u.name,m.position,m.role,
               (select count(*) from tasks where team_id=? and assignee=u.id and status='Готово') as done,
               (select count(*) from tasks where team_id=? and assignee=u.id and status!='Готово') as in_progress,
               (select count(*) from tasks where team_id=? and assignee=u.id and due!='' and due<? and status!='Готово') as overdue
               from members m join users u on u.id=m.user_id where m.team_id=? order by done desc, in_progress desc""",
            tid,
            tid,
            tid,
            td,
            tid,
        ).fetchall()
        per_project = q(
            """select p.id,p.title,p.section,
               (select count(*) from chapters where project_id=p.id) as chapters,
               (select count(*) from chapters where project_id=p.id and status in ('Готово','Опубликовано')) as done_chapters,
               (select count(*) from tasks k join chapters c on c.id=k.chapter_id where c.project_id=p.id) as tasks,
               (select count(*) from tasks k join chapters c on c.id=k.chapter_id where c.project_id=p.id and k.status='Готово') as done_tasks
               from projects p where p.team_id=? order by p.id desc""",
            tid,
        ).fetchall()
        return jsonify(
            summary={
                "total_chapters": total_chapters,
                "done_chapters": done_chapters,
                "total_tasks": total_tasks,
                "done_tasks": done_tasks,
                "overdue_tasks": overdue_tasks,
            },
            members=[dict(r) for r in per_member],
            projects=[dict(r) for r in per_project],
        )

    @app.get("/api/notifications")
    def notes():
        rows = q("select id,kind,msg,created,read from notes where user_id=? order by id desc limit 100", me()["id"]).fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/notifications/read")
    def notes_read():
        q("update notes set read=1 where user_id=?", me()["id"])
        db().commit()
        return jsonify(ok=True)

    @app.get("/api/teams/<int:tid>/chat")
    def team_chat_list(tid):
        need(tid)
        rows = q(
            """select x.id,x.body,x.created,x.user_id,u.name,u.username,
                      u.profile_title,u.profile_color,u.profile_status
               from team_messages x join users u on u.id=x.user_id
               where x.team_id=? order by x.id desc limit 100""",
            tid,
        ).fetchall()
        return jsonify([dict(r) for r in reversed(rows)])

    @app.post("/api/teams/<int:tid>/chat")
    def team_chat_send(tid):
        member = need(tid)
        u = me()
        b = body()
        message = text(b.get("body"), 1, 2000, "Сообщение")
        now = time.time()
        recent = q("select count(*) as c from direct_messages where sender_id=? and recipient_id=? and created>?", current, uid, now - 3600).fetchone()["c"]
        if recent >= 30:
            abort(429, "Слишком много сообщений одному собеседнику. Попробуйте позже.")
        cur = q(
            "insert into team_messages(team_id,user_id,body,created) values(?,?,?,?)",
            tid, u["id"], message, now,
        )
        db().commit()
        return jsonify(
            id=cur.lastrowid, body=message, created=now, user_id=u["id"],
            name=u["name"], username=u["username"],
            profile_title=u["profile_title"], profile_color=u["profile_color"],
            profile_status=u["profile_status"],
        ), 201

    @app.get("/api/teams/<int:tid>/activity")
    def activity(tid):
        need(tid)
        pid = request.args.get("project_id", type=int)
        if pid:
            rows = q(
                "select a.msg,a.created,u.name from activity a left join users u on u.id=a.user_id where a.team_id=? and a.project_id=? order by a.id desc limit 100",
                tid,
                pid,
            ).fetchall()
        else:
            rows = q(
                "select a.msg,a.created,u.name from activity a left join users u on u.id=a.user_id where a.team_id=? order by a.id desc limit 100",
                tid,
            ).fetchall()
        return jsonify([dict(r) for r in rows])

    # ---------- Проекты и главы ----------
    @app.get("/api/teams/<int:tid>/projects")
    def projects(tid):
        need(tid)
        rows = q(
            """select p.*,
               (select count(*) from chapters where project_id=p.id) as chapters,
               (select count(*) from chapters where project_id=p.id and status in ('Готово','Опубликовано')) as done_chapters,
               (select count(*) from tasks k join chapters c on c.id=k.chapter_id where c.project_id=p.id) as tasks,
               (select count(*) from tasks k join chapters c on c.id=k.chapter_id where c.project_id=p.id and k.status='Готово') as done
               from projects p where p.team_id=? order by p.section, p.id desc""",
            tid,
        ).fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/teams/<int:tid>/projects")
    def add_project(tid):
        need(tid, "manager")
        b = body()
        section = (b.get("section") or "Основные").strip()[:40] or "Основные"
        title = text(b.get("title"), 2, 120, "Название проекта")
        cur = q(
            "insert into projects(team_id,section,title,description,created) values(?,?,?,?,?)",
            tid,
            section,
            title,
            (b.get("description") or "").strip()[:500],
            time.time(),
        )
        act(tid, f"создал(а) проект «{title}» [{section}]", project_id=cur.lastrowid)
        db().commit()
        return jsonify(id=cur.lastrowid), 201

    @app.patch("/api/projects/<int:pid>")
    def edit_project(pid):
        p = one("select * from projects where id=?", pid)
        need(p["team_id"], "manager")
        b = body()
        if "title" in b:
            q("update projects set title=? where id=?", text(b.get("title"), 2, 120, "Название"), pid)
        if "section" in b:
            q("update projects set section=? where id=?", (b.get("section") or "Основные").strip()[:40] or "Основные", pid)
        if "description" in b:
            q("update projects set description=? where id=?", (b.get("description") or "").strip()[:500], pid)
        if "status" in b:
            q("update projects set status=? where id=?", (b.get("status") or "Активен").strip()[:30], pid)
        act(p["team_id"], f"обновил(а) проект «{p['title']}»", project_id=pid)
        db().commit()
        return jsonify(ok=True)

    @app.delete("/api/projects/<int:pid>")
    def del_project(pid):
        p = one("select * from projects where id=?", pid)
        need(p["team_id"], "admin")
        purge_files([r["id"] for r in q("select id from chapters where project_id=?", pid).fetchall()])
        q("delete from comments where task_id in (select k.id from tasks k join chapters c on c.id=k.chapter_id where c.project_id=?)", pid)
        q("delete from tasks where chapter_id in (select id from chapters where project_id=?)", pid)
        q("delete from chapters where project_id=?", pid)
        q("delete from projects where id=?", pid)
        act(p["team_id"], f"удалил(а) проект «{p['title']}»")
        db().commit()
        return jsonify(ok=True)

    @app.get("/api/projects/<int:pid>/chapters")
    def chapters(pid):
        p = one("select * from projects where id=?", pid)
        need(p["team_id"])
        rows = q(
            """select c.*, u.name as lead_name,
               (select count(*) from tasks where chapter_id=c.id) as tasks,
               (select count(*) from tasks where chapter_id=c.id and status='Готово') as done
               from chapters c left join users u on u.id=c.lead_id where c.project_id=? order by c.id desc""",
            pid,
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["overdue"] = bool(d["due"]) and d["due"] < today() and d["status"] not in ("Готово", "Опубликовано")
            out.append(d)
        return jsonify(out)

    @app.post("/api/projects/<int:pid>/chapters")
    def add_chapter(pid):
        p = one("select * from projects where id=?", pid)
        need(p["team_id"], "manager")
        b = body()
        num = text(str(b.get("number") or ""), 1, 30, "Номер главы")
        if q("select 1 from chapters where project_id=? and number=?", pid, num).fetchone():
            abort(409, "Такая глава уже есть в проекте.")
        lead_id = assignee_ok(p["team_id"], b.get("lead_id"))
        due = date_or_empty(b.get("due"))
        cur = q(
            "insert into chapters(team_id,project_id,number,title,status,due,lead_id,created) values(?,?,?,?,?,?,?,?)",
            p["team_id"],
            pid,
            num,
            (b.get("title") or "").strip()[:160],
            b.get("status") if b.get("status") in CHAPTER_STATUSES else "В работе",
            due,
            lead_id,
            time.time(),
        )
        if b.get("auto_pipeline"):
            for stg in STAGES:
                q(
                    "insert into tasks(team_id,chapter_id,stage,due,created,updated) values(?,?,?,?,?,?)",
                    p["team_id"],
                    cur.lastrowid,
                    stg,
                    due,
                    time.time(),
                    time.time(),
                )
        if lead_id and lead_id != session["uid"]:
            notify(lead_id, f"Вы назначены ответственным за главу {num} («{p['title']}»)", "chapter")
        act(p["team_id"], f"добавил(а) главу {num} в «{p['title']}»", project_id=pid)
        db().commit()
        return jsonify(id=cur.lastrowid), 201

    @app.patch("/api/chapters/<int:cid>")
    def update_chapter(cid):
        c = one("select * from chapters where id=?", cid)
        need(c["team_id"], "manager")
        b = body()
        if "status" in b and b["status"] in CHAPTER_STATUSES:
            q("update chapters set status=? where id=?", b["status"], cid)
        if "due" in b:
            q("update chapters set due=? where id=?", date_or_empty(b["due"]), cid)
        if "lead_id" in b:
            lid = assignee_ok(c["team_id"], b["lead_id"])
            q("update chapters set lead_id=? where id=?", lid, cid)
            if lid and lid != session["uid"]:
                notify(lid, f"Вы назначены ответственным за главу {c['number']}", "chapter")
        if "title" in b:
            q("update chapters set title=? where id=?", (b.get("title") or "").strip()[:160], cid)
        act(c["team_id"], f"обновил(а) главу {c['number']}", project_id=c["project_id"])
        db().commit()
        return jsonify(ok=True)

    @app.delete("/api/chapters/<int:cid>")
    def del_chapter(cid):
        c = one("select * from chapters where id=?", cid)
        need(c["team_id"], "admin")
        purge_files([cid])
        q("delete from comments where task_id in (select id from tasks where chapter_id=?)", cid)
        q("delete from tasks where chapter_id=?", cid)
        q("delete from chapters where id=?", cid)
        act(c["team_id"], f"удалил(а) главу {c['number']}", project_id=c["project_id"])
        db().commit()
        return jsonify(ok=True)

    # ---------- Задачи и канбан ----------
    def assignee_ok(tid, uid):
        if uid in (None, ""):
            return None
        try:
            uid = int(uid)
        except (ValueError, TypeError):
            abort(400, "Некорректный ID участника.")
        if not q("select 1 from members where team_id=? and user_id=?", tid, uid).fetchone():
            abort(400, "Исполнитель должен быть участником команды.")
        return uid

    TASK_SQL = """select k.*, c.number as chapter_number, p.id as project_id, p.title as project_title, u.name as assignee_name, m.position as assignee_position
        from tasks k join chapters c on c.id=k.chapter_id join projects p on p.id=c.project_id
        left join users u on u.id=k.assignee left join members m on m.team_id=k.team_id and m.user_id=k.assignee"""

    def task_dict(r):
        d = dict(r)
        d["overdue"] = bool(d["due"]) and d["due"] < today() and d["status"] != "Готово"
        d["due_soon"] = bool(d["due"]) and today() <= d["due"] <= soon_deadline() and d["status"] != "Готово"
        return d

    def get_task(task_id):
        r = one(TASK_SQL + " where k.id=?", task_id)
        return r, need(r["team_id"])

    def may_update_status(m, t):
        if RANK[m["role"]] >= RANK["manager"]:
            return True
        return t["assignee"] == session["uid"] and bool(
            q("select 1 from stage_rights where team_id=? and position=? and stage=?", t["team_id"], m["position"], t["stage"]).fetchone()
        )

    @app.post("/api/chapters/<int:cid>/tasks")
    def add_task(cid):
        c = one("select * from chapters where id=?", cid)
        tid = c["team_id"]
        need(tid, "manager")
        b = body()
        if b.get("stage") not in STAGES:
            abort(400, "Неизвестный этап.")
        who = assignee_ok(tid, b.get("assignee"))
        if not who and b.get("by_position") in POSITIONS:
            cand = q(
                """select m.user_id from members m where m.team_id=? and m.position=?
                   order by (select count(*) from tasks k where k.team_id=? and k.assignee=m.user_id and k.status!='Готово') asc limit 1""",
                tid,
                b["by_position"],
                tid,
            ).fetchone()
            if cand:
                who = cand["user_id"]
        cur = q(
            "insert into tasks(team_id,chapter_id,stage,assignee,due,details,created,updated) values(?,?,?,?,?,?,?,?)",
            tid,
            cid,
            b["stage"],
            who,
            date_or_empty(b.get("due")),
            (b.get("details") or "").strip()[:1000],
            time.time(),
            time.time(),
        )
        act(tid, f"создал(а) задачу «{b['stage']}», глава {c['number']}", cur.lastrowid, c["project_id"])
        if who and who != session["uid"]:
            notify(who, f"Новая задача «{b['stage']}» (глава {c['number']})", "task")
        db().commit()
        return jsonify(id=cur.lastrowid), 201

    @app.get("/api/teams/<int:tid>/tasks")
    def tasks(tid):
        need(tid)
        sql, a = TASK_SQL + " where k.team_id=?", [tid]
        for arg, col in (("project_id", "p.id"), ("chapter_id", "k.chapter_id"), ("assignee", "k.assignee"), ("status", "k.status"), ("stage", "k.stage")):
            if request.args.get(arg):
                sql += f" and {col}=?"
                a.append(request.args[arg])
        if request.args.get("mine"):
            sql += " and k.assignee=?"
            a.append(session["uid"])
        out = [task_dict(r) for r in q(sql + " order by k.status='Готово', k.due='', k.due, k.id desc", *a).fetchall()]
        if request.args.get("overdue"):
            out = [t for t in out if t["overdue"]]
        return jsonify(out)

    @app.get("/api/teams/<int:tid>/board")
    def board(tid):
        need(tid)
        sql, a = TASK_SQL + " where k.team_id=?", [tid]
        if request.args.get("project_id"):
            sql += " and p.id=?"
            a.append(request.args["project_id"])
        cols = {s: [] for s in STATUSES}
        for r in q(sql + " order by k.id desc", *a).fetchall():
            cols[r["status"]].append(task_dict(r))
        return jsonify(cols)

    @app.get("/api/tasks/<int:task_id>")
    def task(task_id):
        t, _ = get_task(task_id)
        cm = q("select c.id,c.body,c.created,u.name from comments c join users u on u.id=c.user_id where c.task_id=? order by c.id", task_id).fetchall()
        hist = q("select a.msg,a.created,u.name from activity a left join users u on u.id=a.user_id where a.task_id=? order by a.id desc limit 50", task_id).fetchall()
        return jsonify(**task_dict(t), comments=[dict(r) for r in cm], history=[dict(r) for r in hist])

    @app.patch("/api/tasks/<int:task_id>")
    def update_task(task_id):
        t, m = get_task(task_id)
        b = body()
        manager = RANK[m["role"]] >= RANK["manager"]
        if set(b) - {"status"} and not manager:
            abort(403, "Менять задачу целиком может менеджер.")
        if "status" in b:
            if b["status"] not in STATUSES:
                abort(400, "Неизвестный статус.")
            if not may_update_status(m, t):
                abort(403, "Эта задача недоступна вашей должности.")
            if b["status"] != t["status"]:
                q("update tasks set status=?,updated=? where id=?", b["status"], time.time(), task_id)
                act(t["team_id"], f"перевёл(а) «{t['stage']}» в статус «{b['status']}» (глава {t['chapter_number']})", task_id, t["project_id"])
                if t["assignee"] and t["assignee"] != session["uid"]:
                    notify(t["assignee"], f"Статус задачи «{t['stage']}» (глава {t['chapter_number']}): {b['status']}", "status")
        if "assignee" in b:
            who = assignee_ok(t["team_id"], b["assignee"])
            q("update tasks set assignee=?,updated=? where id=?", who, time.time(), task_id)
            if who and who != session["uid"] and who != t["assignee"]:
                notify(who, f"Вам назначена задача «{t['stage']}» (глава {t['chapter_number']})", "task")
        if "due" in b:
            q("update tasks set due=?,updated=? where id=?", date_or_empty(b["due"]), time.time(), task_id)
        if "details" in b:
            q("update tasks set details=?,updated=? where id=?", (b["details"] or "").strip()[:1000], time.time(), task_id)
        if "stage" in b:
            if b["stage"] not in STAGES:
                abort(400, "Неизвестный этап.")
            q("update tasks set stage=?,updated=? where id=?", b["stage"], time.time(), task_id)
        db().commit()
        return jsonify(ok=True)

    @app.delete("/api/tasks/<int:task_id>")
    def del_task(task_id):
        t = one("select * from tasks where id=?", task_id)
        need(t["team_id"], "manager")
        q("delete from comments where task_id=?", task_id)
        q("delete from tasks where id=?", task_id)
        db().commit()
        return jsonify(ok=True)

    @app.post("/api/tasks/<int:task_id>/comments")
    def comment(task_id):
        t, _ = get_task(task_id)
        txt = text(body().get("body"), 1, 2000, "Комментарий")
        q("insert into comments(task_id,team_id,user_id,body,created) values(?,?,?,?,?)", task_id, t["team_id"], session["uid"], txt, time.time())
        act(t["team_id"], f"прокомментировал(а) задачу «{t['stage']}»", task_id, t["project_id"])
        if t["assignee"] and t["assignee"] != session["uid"]:
            notify(t["assignee"], f"Новый комментарий к задаче «{t['stage']}» (глава {t['chapter_number']})", "comment")
        db().commit()
        return jsonify(ok=True), 201

    # ---------- Файлы и материалы ----------
    def purge_files(chapter_ids):
        for cid in chapter_ids:
            for f in q("select id,team_id from files where chapter_id=?", cid).fetchall():
                for v in q("select stored from file_versions where file_id=?", f["id"]).fetchall():
                    try:
                        os.remove(os.path.join(upload_dir, str(f["team_id"]), v["stored"]))
                    except OSError:
                        pass
                q("delete from file_versions where file_id=?", f["id"])
                q("delete from files where id=?", f["id"])

    def flog(fid, tid, action, detail=""):
        q("insert into file_log(file_id,team_id,user_id,action,detail,created) values(?,?,?,?,?,?)", fid, tid, session["uid"], action, detail, time.time())

    def is_mgr(m):
        return RANK[m["role"]] >= RANK["manager"]

    def assigned(chapter_id):
        if not chapter_id:
            return False
        return bool(q("select 1 from tasks where chapter_id=? and assignee=?", chapter_id, session["uid"]).fetchone())

    def can_upload(m, chapter_id):
        return is_mgr(m) or assigned(chapter_id)

    def can_see(m, f):
        return is_mgr(m) or f["visibility"] == "team" or assigned(f["chapter_id"])

    def get_file(fid):
        f = one("select * from files where id=?", fid)
        m = need(f["team_id"])
        if not can_see(m, f):
            abort(404, "Файл не найден.")
        return f, m

    def store_file(tid, fs):
        name = os.path.basename((fs.filename or "").replace("\\", "/"))
        name = re.sub(r"[\x00-\x1f<>:\"|?*]", "", name).strip(". ")[:120]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in ALLOWED_EXT:
            abort(400, "Недопустимый тип файла. Разрешено: " + ", ".join(sorted(ALLOWED_EXT)) + ".")
        head = fs.stream.read(8)
        fs.stream.seek(0)
        if ext in SIGS and not head.startswith(SIGS[ext]):
            abort(400, "Содержимое файла не соответствует расширению.")
        folder = os.path.join(upload_dir, str(tid))
        os.makedirs(folder, exist_ok=True)
        stored = secrets.token_hex(16)
        path = os.path.join(folder, stored)
        fs.save(path)
        size = os.path.getsize(path)
        used = q("select coalesce(sum(v.size),0) as s from file_versions v join files f on f.id=v.file_id where f.team_id=?", tid).fetchone()["s"]
        if used + size > quota:
            os.remove(path)
            abort(413, "Превышена квота хранилища команды.")
        return name, stored, size

    @app.post("/api/chapters/<int:cid>/files")
    def upload_chapter_file(cid):
        c = one("select * from chapters where id=?", cid)
        tid = c["team_id"]
        m = need(tid)
        if not can_upload(m, cid):
            abort(403, "Загружать файлы может менеджер или исполнитель задачи этой главы.")
        vis = request.form.get("visibility", "team")
        if vis not in ("team", "restricted") or (vis == "restricted" and not is_mgr(m)):
            abort(403 if vis == "restricted" else 400, "Недопустимая видимость файла.")
        fs = request.files.get("file")
        if not fs or not fs.filename:
            abort(400, "Файл не выбран.")
        name, stored, size = store_file(tid, fs)
        cur = q(
            "insert into files(team_id,project_id,chapter_id,name,visibility,uploader,created) values(?,?,?,?,?,?,?)",
            tid,
            c["project_id"],
            cid,
            name,
            vis,
            session["uid"],
            time.time(),
        )
        q("insert into file_versions(file_id,version,stored,size,user_id,created) values(?,?,?,?,?,?)", cur.lastrowid, 1, stored, size, session["uid"], time.time())
        flog(cur.lastrowid, tid, "upload", f"{name} (глава {c['number']})")
        act(tid, f"загрузил(а) файл «{name}» (глава {c['number']})", project_id=c["project_id"])
        db().commit()
        return jsonify(id=cur.lastrowid), 201

    FILE_SQL = """select f.id,f.project_id,f.chapter_id,f.name,f.visibility,f.created,f.uploader,
        u.name as uploader_name, c.number as chapter_number, p.title as project_title,
        v.version,v.size,v.created as updated
        from files f join users u on u.id=f.uploader
        left join chapters c on c.id=f.chapter_id
        left join projects p on p.id=f.project_id
        join file_versions v on v.file_id=f.id and v.version=(select max(version) from file_versions where file_id=f.id)"""

    @app.get("/api/teams/<int:tid>/files")
    def team_files(tid):
        m = need(tid)
        sql, a = FILE_SQL + " where f.team_id=?", [tid]
        if request.args.get("chapter_id"):
            sql += " and f.chapter_id=?"
            a.append(request.args["chapter_id"])
        if request.args.get("project_id"):
            sql += " and f.project_id=?"
            a.append(request.args["project_id"])
        rows = q(sql + " order by f.id desc", *a).fetchall()
        result = []
        for row in rows:
            if not can_see(m, row):
                continue
            item = dict(row)
            item["can_upload_version"] = can_upload(m, row["chapter_id"])
            item["can_delete"] = is_mgr(m) or row["uploader"] == session["uid"]
            result.append(item)
        return jsonify(result)

    @app.get("/api/files/<int:fid>/versions")
    def file_versions(fid):
        f, _member = get_file(fid)
        rows = q(
            """select v.version,v.size,v.created,u.id as user_id,u.name as user_name
               from file_versions v join users u on u.id=v.user_id
               where v.file_id=? order by v.version desc""",
            fid,
        ).fetchall()
        return jsonify(file_id=fid, name=f["name"], can_upload=can_upload(_member, f["chapter_id"]), versions=[dict(r) for r in rows])

    @app.post("/api/files/<int:fid>/versions")
    def upload_file_version(fid):
        f, member = get_file(fid)
        if not can_upload(member, f["chapter_id"]):
            abort(403, "Новую версию может загрузить менеджер или исполнитель задачи этой главы.")
        fs = request.files.get("file")
        if not fs or not fs.filename:
            abort(400, "Выберите файл новой версии.")
        name, stored, size = store_file(f["team_id"], fs)
        # Файл относится к той же карточке материала: имя не меняем молча.
        if name.casefold() != f["name"].casefold():
            try:
                os.remove(os.path.join(upload_dir, str(f["team_id"]), stored))
            except OSError:
                pass
            abort(400, "Имя файла новой версии должно совпадать с исходным.")
        try:
            db().execute("BEGIN IMMEDIATE")
            next_version = q("select coalesce(max(version),0)+1 as v from file_versions where file_id=?", fid).fetchone()["v"]
            q("insert into file_versions(file_id,version,stored,size,user_id,created) values(?,?,?,?,?,?)",
              fid, next_version, stored, size, session["uid"], time.time())
            flog(fid, f["team_id"], "new_version", f"{f['name']} v{next_version}")
            act(f["team_id"], f"загрузил(а) новую версию файла «{f['name']}» v{next_version}", project_id=f["project_id"])
            db().commit()
        except Exception:
            try:
                os.remove(os.path.join(upload_dir, str(f["team_id"]), stored))
            except OSError:
                pass
            db().rollback()
            raise
        return jsonify(ok=True, version=next_version, size=size), 201

    @app.get("/api/files/<int:fid>/download")
    def download(fid):
        f, _ = get_file(fid)
        ver = q(
            "select * from file_versions where file_id=? and version=coalesce(?,(select max(version) from file_versions where file_id=?))",
            fid,
            request.args.get("v", type=int),
            fid,
        ).fetchone()
        if not ver:
            abort(404, "Версия файла не найдена.")
        flog(fid, f["team_id"], "download", f"{f['name']} v{ver['version']}")
        db().commit()
        return send_file(
            os.path.join(upload_dir, str(f["team_id"]), ver["stored"]),
            as_attachment=True,
            download_name=f["name"],
            mimetype="application/octet-stream",
        )

    @app.delete("/api/files/<int:fid>")
    def del_file(fid):
        f, m = get_file(fid)
        if not (is_mgr(m) or f["uploader"] == session["uid"]):
            abort(403, "Удалить файл может автор или менеджер.")
        for v in q("select stored from file_versions where file_id=?", fid).fetchall():
            try:
                os.remove(os.path.join(upload_dir, str(f["team_id"]), v["stored"]))
            except OSError:
                pass
        q("delete from file_versions where file_id=?", fid)
        q("delete from files where id=?", fid)
        flog(fid, f["team_id"], "delete", f["name"])
        db().commit()
        return jsonify(ok=True)

    @app.get("/api/teams/<int:tid>/file-log")
    def file_log(tid):
        need(tid, "manager")
        rows = q(
            "select l.action,l.detail,l.created,u.name from file_log l join users u on u.id=l.user_id where l.team_id=? order by l.id desc limit 200",
            tid,
        ).fetchall()
        return jsonify([dict(r) for r in rows])

    # ---------- Системная панель платформы (Superadmin) ----------
    def need_superadmin():
        u = me()
        if not u["is_superadmin"]:
            abort(403, "Доступ только для системного администратора платформы.")
        return u

    @app.post("/api/platform/bootstrap")
    def bootstrap_platform_admin():
        u = me()
        configured = os.environ.get("PLATFORM_BOOTSTRAP_TOKEN", "")
        supplied = body().get("token")
        if len(configured) < 32:
            abort(503, "Первичная активация администратора не настроена на сервере.")
        if not isinstance(supplied, str) or not hmac.compare_digest(supplied, configured):
            abort(403, "Неверный ключ первичной активации.")
        connection = db()
        # BEGIN IMMEDIATE сериализует две одновременные попытки: первый запрос
        # получает права, второй увидит уже существующего администратора.
        connection.execute("BEGIN IMMEDIATE")
        if q("select 1 from users where is_superadmin=1 limit 1").fetchone():
            connection.rollback()
            abort(409, "Системный администратор уже назначен.")
        q("update users set is_superadmin=1 where id=?", u["id"])
        connection.commit()
        return jsonify(ok=True, platform_admin=True)

    @app.get("/api/platform/stats")
    def platform_stats():
        need_superadmin()
        stats = {
            "users": q("select count(*) as c from users").fetchone()["c"],
            "teams": q("select count(*) as c from teams").fetchone()["c"],
            "projects": q("select count(*) as c from projects").fetchone()["c"],
            "chapters": q("select count(*) as c from chapters").fetchone()["c"],
            "tasks": q("select count(*) as c from tasks").fetchone()["c"],
            "files": q("select count(*) as c from files").fetchone()["c"],
        }
        teams_list = q(
            """select t.id,t.name,t.description,t.is_public,t.created,
               (select count(*) from members where team_id=t.id) as members,
               (select count(*) from projects where team_id=t.id) as projects
               from teams t order by t.id desc limit 100"""
        ).fetchall()
        users_list = q(
            "select id,username,name,tg_id,is_superadmin,is_banned,created from users order by id desc limit 100"
        ).fetchall()
        return jsonify(stats=stats, teams=[dict(t) for t in teams_list], users=[dict(u) for u in users_list])

    @app.post("/api/platform/users/<int:uid>/toggle-ban")
    def platform_toggle_ban(uid):
        admin_u = need_superadmin()
        if uid == admin_u["id"]:
            abort(400, "Нельзя заблокировать самого себя.")
        target = one("select * from users where id=?", uid)
        new_state = 0 if target["is_banned"] else 1
        q("update users set is_banned=? where id=?", new_state, uid)
        db().commit()
        return jsonify(ok=True, is_banned=bool(new_state))

    @app.cli.command("promote-superadmin")
    def promote_superadmin_command():
        """Назначить системного администратора по username (только локальная CLI)."""
        import click
        username = click.prompt("Username существующего пользователя").strip().lower()
        target = q("select id from users where username=?", username).fetchone()
        if not target:
            raise click.ClickException("Пользователь не найден. Сначала зарегистрируйте аккаунт.")
        q("update users set is_superadmin=1 where id=?", target["id"])
        db().commit()
        click.echo(f"Системный администратор назначен: {username}")

    @app.cli.command("backup")
    def backup_command():
        """Создать локальную резервную копию SQLite и загруженных файлов."""
        import click
        import tempfile
        from zipfile import ZipFile, ZIP_DEFLATED
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        target = os.path.abspath(os.environ.get("BACKUP_DIR") or os.path.join(data_dir, "backups"))
        os.makedirs(target, exist_ok=True)
        archive_path = os.path.join(target, f"teamhub-backup-{stamp}.zip")
        fd, snapshot = tempfile.mkstemp(prefix="teamhub-db-", suffix=".sqlite3")
        os.close(fd)
        try:
            source = sqlite3.connect(db_path, timeout=30)
            destination = sqlite3.connect(snapshot)
            try:
                source.backup(destination)
            finally:
                destination.close()
                source.close()
            with ZipFile(archive_path, "w", ZIP_DEFLATED) as archive:
                archive.write(snapshot, "database/teamhub.sqlite3")
                if os.path.isdir(upload_dir):
                    for root, dirs, files in os.walk(upload_dir):
                        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__"}]
                        for filename in files:
                            full = os.path.join(root, filename)
                            archive.write(full, os.path.join("uploads", os.path.relpath(full, upload_dir)))
            click.echo(f"Резервная копия создана: {archive_path}")
        finally:
            try:
                os.remove(snapshot)
            except OSError:
                pass

    return app


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="ru" data-theme="dark">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<meta name="theme-color" content="#090b10">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/app-icon.svg" type="image/svg+xml">
<title>TEAM HUB — Creative Operations Workspace · Beta 0.16</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root {
  --bg: #090b10;
  --bg-elev: #111520;
  --bg-card: #161b28;
  --bg-hover: #1e2536;
  --border: #252d42;
  --text: #f1f5f9;
  --muted: #94a3b8;
  --accent: #7c3aed;
  --accent-glow: rgba(124, 58, 237, 0.25);
  --ok: #10b981;
  --warn: #f59e0b;
  --danger: #ef4444;
  --radius: 14px;
}
[data-theme="emerald"] { --accent: #10b981; --accent-glow: rgba(16, 185, 129, 0.25); }
[data-theme="crimson"] { --accent: #f43f5e; --accent-glow: rgba(244, 63, 94, 0.25); }
[data-theme="amber"]   { --accent: #f59e0b; --accent-glow: rgba(245, 158, 11, 0.25); }
[data-theme="dark"] { --bg:#090b10; --bg-elev:#111520; --bg-card:#161b28; --bg-hover:#1e2536; --border:#252d42; --text:#f1f5f9; --muted:#94a3b8; --accent:#7c3aed; --accent-glow:rgba(124,58,237,.25); }
[data-theme="light"] { --bg:#f3f5fa; --bg-elev:#ffffff; --bg-card:#ffffff; --bg-hover:#e9edf6; --border:#d8deea; --text:#182033; --muted:#64748b; --accent:#6d43d8; --accent-glow:rgba(109,67,216,.12); }
[data-theme="rgb"] { --bg:#080a12; --bg-elev:#111525; --bg-card:#151b2c; --bg-hover:#202942; --border:#3b4161; --text:#f4f6ff; --muted:#aab3cc; --accent:#a855f7; --accent-glow:rgba(168,85,247,.3); }
[data-theme="rgb"] .card, [data-theme="rgb"] .stat-box { border-color:transparent; animation: rgb-border 7s linear infinite; }
[data-theme="rgb"] .btn-primary { box-shadow:0 0 16px rgba(168,85,247,.28); }
@keyframes rgb-border { 0%{box-shadow:inset 0 0 0 1px #a855f7,0 0 10px #a855f733} 33%{box-shadow:inset 0 0 0 1px #06b6d4,0 0 10px #06b6d433} 66%{box-shadow:inset 0 0 0 1px #22c55e,0 0 10px #22c55e33} 100%{box-shadow:inset 0 0 0 1px #a855f7,0 0 10px #a855f733} }
@media (prefers-reduced-motion: reduce) { [data-theme="rgb"] * { animation:none !important; transition:none !important; } }
/* В Mini App оставляем быстрые повседневные разделы; полная админка доступна в браузере. */
body[data-app-mode="mini"] #nav-platform,
body[data-app-mode="mini"] #ws-tab-admin,
body[data-app-mode="mini"] #ws-tab-analytics,
body[data-app-mode="mini"] #view-platform,
body[data-app-mode="mini"] #ws-analytics { display:none !important; }
body[data-app-mode="mini"] .container { padding:12px; }
body[data-app-mode="mini"] .kanban { grid-template-columns:repeat(4,minmax(220px,1fr)); }

* { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
  background: radial-gradient(circle at top right, var(--accent-glow), transparent 40%), var(--bg);
  color: var(--text);
  min-height: 100vh;
  padding-bottom: 82px;
}
a { color: var(--accent); text-decoration: none; }
button, input, select, textarea {
  font: inherit;
  color: var(--text);
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  outline: none;
  transition: .18s ease;
}
input:focus, select:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }
button { cursor: pointer; font-weight: 600; background: var(--bg-card); }
button:hover { background: var(--bg-hover); }
.btn-primary { background: var(--accent); border-color: var(--accent); color: #fff; }
.btn-primary:hover { filter: brightness(1.1); background: var(--accent); }
.btn-danger { background: rgba(239,68,68,.15); border-color: rgba(239,68,68,.4); color: #fca5a5; }
.btn-sm { padding: 6px 10px; font-size: 13px; border-radius: 8px; }

.topbar {
  position: sticky; top: 0; z-index: 30;
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 12px 16px;
  background: rgba(9, 11, 16, 0.86);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border);
}
.brand { display: flex; align-items: center; gap: 10px; font-weight: 800; letter-spacing: .4px; font-size: 17px; }
.brand-badge {
  background: linear-gradient(135deg, var(--accent), #06b6d4);
  padding: 4px 8px; border-radius: 8px; font-size: 12px; color: #fff;
}
.container { max-width: 1120px; margin: 0 auto; padding: 16px; }
.card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
  margin-bottom: 14px;
  animation: fadeUp .22s ease;
}
@keyframes fadeUp { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }

.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 14px; }
.grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 10px; }
.stat-box { background: var(--bg-elev); border: 1px solid var(--border); border-radius: 12px; padding: 12px; }
.stat-val { font-size: 24px; font-weight: 800; margin-top: 4px; }
.muted { color: var(--muted); font-size: 13px; }
.row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.stack { display: flex; flex-direction: column; gap: 10px; }
.pill {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 3px 9px; border-radius: 999px; font-size: 12px; font-weight: 600;
  background: var(--bg-elev); border: 1px solid var(--border);
}
.pill.ok { border-color: rgba(16,185,129,.4); color: #6ee7b7; background: rgba(16,185,129,.12); }
.pill.warn { border-color: rgba(245,158,11,.4); color: #fcd34d; background: rgba(245,158,11,.12); }
.pill.danger { border-color: rgba(239,68,68,.4); color: #fca5a5; background: rgba(239,68,68,.15); }
.pill.accent { border-color: var(--accent); color: #ddd6fe; background: var(--accent-glow); }

.tabs { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 6px; margin-bottom: 14px; scrollbar-width: none; }
.tabs::-webkit-scrollbar { display: none; }
.tab-btn { white-space: nowrap; border-radius: 999px; padding: 8px 14px; font-size: 13px; }
.tab-btn.active { background: var(--accent); border-color: var(--accent); color: #fff; }

.kanban { display: grid; grid-template-columns: repeat(4, minmax(250px, 1fr)); gap: 12px; overflow-x: auto; padding-bottom: 8px; }
.k-col { background: var(--bg-elev); border: 1px solid var(--border); border-radius: 14px; padding: 10px; min-height: 320px; }
.k-col.drag-over { border-color: var(--accent); box-shadow: inset 0 0 0 2px var(--accent-glow); }
.k-card {
  background: var(--bg-card); border: 1px solid var(--border); border-radius: 11px;
  padding: 11px; margin-bottom: 9px; cursor: grab;
}
.k-card:active { cursor: grabbing; }

.progress { height: 7px; background: var(--bg-elev); border-radius: 999px; overflow: hidden; margin-top: 8px; }
.progress > div { height: 100%; background: linear-gradient(90deg, var(--accent), #06b6d4); transition: width .3s; }

.bottom-nav {
  position: fixed; bottom: 0; left: 0; right: 0; z-index: 40;
  display: flex; justify-content: space-around;
  background: rgba(17, 21, 32, 0.94);
  backdrop-filter: blur(12px);
  border-top: 1px solid var(--border);
  padding: 8px 6px;
}
.nav-item {
  background: transparent; border: none; color: var(--muted);
  display: flex; flex-direction: column; align-items: center; gap: 3px;
  font-size: 11px; padding: 4px 10px;
}
.nav-item.active { color: var(--text); }
.nav-item.active span:first-child { transform: scale(1.12); }

.modal-bg {
  position: fixed; inset: 0; background: rgba(0,0,0,.72); z-index: 60;
  display: none; align-items: center; justify-content: center; padding: 16px;
}
.modal-bg.open { display: flex; }
.modal {
  background: var(--bg-card); border: 1px solid var(--border); border-radius: 16px;
  width: 100%; max-width: 520px; max-height: 88vh; overflow-y: auto; padding: 18px;
}
.toast {
  position: fixed; top: 68px; right: 16px; z-index: 80;
  background: var(--bg-card); border: 1px solid var(--accent);
  padding: 10px 14px; border-radius: 10px; box-shadow: 0 10px 30px rgba(0,0,0,.5);
  display: none; font-size: 13px;
}
.hidden { display: none !important; }

/* TEAM HUB 0.6 — modern responsive UI layer */
:root {
  --bg:#080b14; --bg-elev:#101727; --bg-card:#121c2e; --bg-hover:#1a2940;
  --border:rgba(148,163,184,.14); --text:#edf3ff; --muted:#91a1ba;
  --accent:#8b5cf6; --accent-glow:rgba(139,92,246,.22); --radius:18px;
  color-scheme:dark;
}
html { background:var(--bg); }
body {
  background: radial-gradient(ellipse at 78% -10%, rgba(91,73,190,.23), transparent 38%),
              radial-gradient(ellipse at 0% 40%, rgba(14,165,233,.08), transparent 32%), var(--bg);
  letter-spacing:.005em; padding-bottom:100px;
}
.topbar {
  min-height:70px; padding:12px clamp(16px,3vw,36px);
  background:rgba(8,11,20,.78); border-bottom:1px solid rgba(148,163,184,.12);
  box-shadow:0 8px 30px rgba(0,0,0,.12);
}
.brand { font-size:19px; letter-spacing:-.035em; }
.brand-badge { padding:5px 9px; border:1px solid rgba(255,255,255,.12); background:rgba(139,92,246,.16); color:#c4b5fd; font-size:10px; letter-spacing:.1em; }
.container { max-width:1440px; padding:clamp(16px,2.5vw,34px); }
h1,h2,h3 { letter-spacing:-.035em; }
h2 { font-size:clamp(21px,2vw,28px); }
h3 { font-size:17px; }
.card {
  background:linear-gradient(145deg,rgba(20,31,51,.96),rgba(14,22,37,.96));
  border:1px solid rgba(148,163,184,.13); border-radius:20px; padding:clamp(16px,2vw,24px);
  box-shadow:0 12px 34px rgba(0,0,0,.14); margin-bottom:18px;
}
.stat-box { border-radius:15px; padding:15px; background:rgba(8,14,26,.58); border-color:rgba(148,163,184,.11); }
.stat-val { font-size:clamp(23px,2vw,30px); letter-spacing:-.05em; }
button,input,select,textarea { border-radius:12px; }
button { min-height:40px; }
.btn-primary { box-shadow:0 7px 20px var(--accent-glow); }
.btn-primary:hover { transform:translateY(-1px); box-shadow:0 10px 26px var(--accent-glow); }
.tabs { gap:8px; padding:5px; border:1px solid rgba(148,163,184,.10); background:rgba(5,10,20,.35); border-radius:15px; }
.tab-btn { border-radius:11px; padding:10px 15px; }
.tab-btn.active { box-shadow:0 5px 18px var(--accent-glow); }
.pill { padding:5px 10px; border-radius:9px; }
.k-col { border-radius:17px; background:rgba(9,15,27,.62); }
.k-card { border-radius:14px; background:linear-gradient(145deg,#17243a,#111b2d); }
.modal { border-radius:22px; box-shadow:0 24px 80px rgba(0,0,0,.45); }
.toast { border-radius:14px; backdrop-filter:blur(16px); }
#auth-screen { min-height:calc(100vh - 150px); display:flex; align-items:center; justify-content:center; }
#auth-screen .card { width:100%; padding:clamp(22px,4vw,38px); background:linear-gradient(145deg,rgba(23,32,54,.98),rgba(12,19,33,.98)); }
#auth-screen h2 { font-size:clamp(25px,4vw,34px); }
#auth-screen input { min-height:48px; }
#auth-screen button[type=submit] { min-height:48px; }
/* Desktop: полноценная боковая навигация и широкая рабочая область. */
@media (min-width: 900px) {
  body { padding-bottom:24px; }
  .topbar { padding-left:28px; }
  #bottom-nav {
    position:fixed; left:18px; top:88px; bottom:18px; right:auto; width:218px;
    display:flex; flex-direction:column; justify-content:flex-start; align-items:stretch; gap:8px;
    padding:14px 10px; border:1px solid rgba(148,163,184,.13); border-radius:20px;
    background:rgba(13,20,34,.88); box-shadow:0 18px 45px rgba(0,0,0,.24);
  }
  #bottom-nav .nav-item {
    flex-direction:row; justify-content:flex-start; gap:13px; width:100%; min-height:48px;
    padding:0 14px; border-radius:12px; font-size:14px; text-align:left;
  }
  #bottom-nav .nav-item span:first-child { width:22px; font-size:17px; }
  #bottom-nav .nav-item.active { color:#fff; background:linear-gradient(100deg,rgba(139,92,246,.24),rgba(59,130,246,.10)); box-shadow:inset 2px 0 var(--accent); }
  #app-screen.container { margin-left:236px; max-width:none; padding:28px clamp(24px,3vw,52px); }
  #auth-screen { margin-left:auto; margin-right:auto; }
  .grid-2 { grid-template-columns:repeat(2,minmax(0,1fr)); gap:18px; }
  .grid-4 { grid-template-columns:repeat(4,minmax(0,1fr)); gap:14px; }
  .tabs { flex-wrap:wrap; overflow:visible; }
  .kanban { grid-template-columns:repeat(4,minmax(220px,1fr)); }
  .modal { max-width:620px; }
}
/* Tablet / phone: компактная мобильная навигация и карточки в одну колонку. */

.specialist-card{display:flex;flex-direction:column;gap:12px;min-width:0}
.specialist-card-head{display:flex;align-items:center;gap:11px}
.specialist-avatar{width:44px;height:44px;flex:0 0 44px;border-radius:15px;display:grid;place-items:center;font-weight:800;font-size:18px;background:color-mix(in srgb,var(--specialist-accent) 24%,var(--bg-card));border:1px solid color-mix(in srgb,var(--specialist-accent) 50%,transparent)}
.specialist-check{display:flex;align-items:center;gap:8px;padding:9px 11px;border:1px solid var(--border);border-radius:11px;background:var(--bg-elev)}
.specialist-visibility{display:flex;align-items:flex-start;gap:9px;padding:12px;border:1px solid var(--accent);border-radius:12px;background:var(--accent-glow)}
.specialist-tags{display:flex;flex-wrap:wrap;gap:6px}
.dm-layout{display:grid;grid-template-columns:minmax(230px, .75fr) minmax(0,1.5fr);gap:14px;min-height:440px}
.dm-contacts{display:flex;flex-direction:column;gap:7px;max-height:68vh;overflow:auto}
.dm-contact{display:flex;align-items:center;gap:10px;width:100%;text-align:left;padding:11px;border:1px solid var(--border);border-radius:14px;background:var(--bg-elev);color:var(--text);cursor:pointer}
.dm-contact.active{border-color:var(--accent);background:var(--bg-card)}
.dm-avatar{width:38px;height:38px;flex:0 0 38px;border-radius:13px;display:grid;place-items:center;background:color-mix(in srgb,var(--dm-accent) 22%,var(--bg-card));color:var(--text);font-weight:800}
.dm-contact-copy{min-width:0;flex:1}.dm-contact-copy b,.dm-contact-copy small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.dm-contact-copy small{color:var(--muted);margin-top:3px}.dm-unread{min-width:20px;height:20px;padding:0 5px;border-radius:20px;background:var(--accent);color:white;display:grid;place-items:center;font-size:11px}
.dm-thread{display:flex;flex-direction:column;min-height:440px}.dm-stream{flex:1;min-height:300px;max-height:58vh;overflow:auto;display:flex;flex-direction:column;gap:10px;padding:14px 2px}.dm-bubble{max-width:82%;padding:10px 13px;border:1px solid var(--border);border-radius:15px;background:var(--bg-elev);overflow-wrap:anywhere}.dm-bubble.mine{align-self:flex-end;background:color-mix(in srgb,var(--accent) 17%,var(--bg-card));border-color:color-mix(in srgb,var(--accent) 45%,var(--border))}.dm-bubble time{display:block;color:var(--muted);font-size:10px;margin-top:5px;text-align:right}.dm-compose{display:flex;gap:8px;align-items:flex-end}.dm-compose textarea{flex:1;min-width:0;resize:vertical}
@media(max-width:720px){.dm-layout{grid-template-columns:1fr}.dm-contacts{max-height:230px}.dm-thread{min-height:360px}.dm-stream{min-height:230px}.dm-compose{flex-direction:column;align-items:stretch}.dm-compose button{width:100%}}

@media (max-width: 899px) {
  .topbar { min-height:60px; padding:10px 14px; }
  .brand { font-size:16px; }
  .brand-badge { display:none; }
  .container { padding:14px; }
  #app-screen.container { padding-bottom:20px; }
  .card { border-radius:17px; padding:16px; margin-bottom:14px; }
  .grid-2 { grid-template-columns:minmax(0,1fr); }
  .grid-4 { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .stat-box { padding:12px; }
  .stat-val { font-size:23px; }
  .tabs { margin-left:-2px; margin-right:-2px; overflow-x:auto; flex-wrap:nowrap; }
  .tab-btn { flex:0 0 auto; font-size:12px; padding:9px 12px; }
  .row { gap:8px; }
  #view-teams > .card .row { align-items:stretch; }
  #view-teams > .card .row > .row { width:100%; }
  #view-teams input { min-width:0; width:100%; }
  .bottom-nav {
    left:10px; right:10px; bottom:10px; border:1px solid rgba(148,163,184,.16);
    border-radius:18px; padding:7px 5px calc(7px + env(safe-area-inset-bottom));
    background:rgba(12,18,31,.94); box-shadow:0 12px 34px rgba(0,0,0,.36);
  }
  .nav-item { flex:1; padding:6px 3px; font-size:10px; gap:4px; }
  .nav-item span:first-child { font-size:17px; }
  .modal-bg { align-items:flex-end; padding:8px; }
  .modal { max-height:88dvh; border-radius:22px 22px 14px 14px; padding:18px; }
  .toast { left:12px; right:12px; top:68px; text-align:center; }
  body[data-app-mode="mini"] .container { padding:12px; }
}
@media (max-width:380px) {
  .grid-4 { gap:8px; }
  .stat-box { padding:10px; }
  .stat-val { font-size:20px; }
  .nav-item { font-size:9px; }
}
@media (prefers-reduced-motion: reduce) {
  *,*::before,*::after { animation-duration:.01ms !important; transition-duration:.01ms !important; scroll-behavior:auto !important; }
}


/* TEAM HUB 0.7 — polished motion, depth and productivity views */
:root { --surface-glass:rgba(18,28,46,.72); --line-glow:rgba(139,92,246,.34); }
body:before { content:""; position:fixed; inset:0; z-index:-1; pointer-events:none; opacity:.22; background-image:linear-gradient(rgba(148,163,184,.035) 1px,transparent 1px),linear-gradient(90deg,rgba(148,163,184,.035) 1px,transparent 1px); background-size:42px 42px; mask-image:linear-gradient(to bottom,black,transparent 82%); }
.card,.stat-box,.k-col { backdrop-filter:blur(16px); box-shadow:0 12px 34px rgba(0,0,0,.13),inset 0 1px rgba(255,255,255,.025); }
.card { position:relative; overflow:hidden; transition:transform .22s ease,border-color .22s ease,box-shadow .22s ease; }
.card:hover { border-color:rgba(139,92,246,.34); box-shadow:0 18px 42px rgba(0,0,0,.2),0 0 24px rgba(139,92,246,.055); }
.btn-primary { background:linear-gradient(115deg,#7654e8,#9b55e9 55%,#477de8); box-shadow:0 7px 22px rgba(124,58,237,.22),inset 0 1px rgba(255,255,255,.2); transition:transform .18s ease,filter .18s ease,box-shadow .18s ease; }
.btn-primary:hover { transform:translateY(-1px); filter:brightness(1.12); box-shadow:0 10px 28px rgba(124,58,237,.32); }
.tab-btn { transition:background .2s ease,color .2s ease,transform .2s ease; }
.tab-btn:hover { transform:translateY(-1px); }
.stat-box { transition:transform .2s ease,border-color .2s ease; }
.stat-box:hover { transform:translateY(-3px); border-color:var(--line-glow); }
.calendar-filters { display:grid; grid-template-columns:minmax(180px,1fr) 190px 190px; gap:9px; margin-top:16px; }
.calendar-summary { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:12px; margin-bottom:16px; }
.calendar-day { display:grid; grid-template-columns:150px minmax(0,1fr); gap:14px; margin:0 0 18px; }
.calendar-date { display:flex; align-items:flex-start; justify-content:space-between; gap:8px; padding:14px 0; color:var(--text); font-weight:750; font-variant-numeric:tabular-nums; }
.calendar-events { display:flex; flex-direction:column; gap:8px; }
.calendar-event { display:flex; align-items:center; gap:12px; padding:13px 14px; border:1px solid var(--border); border-radius:14px; background:linear-gradient(110deg,rgba(22,34,55,.88),rgba(15,24,40,.78)); transition:transform .18s ease,border-color .18s ease; }
.calendar-event:hover { transform:translateX(3px); border-color:var(--line-glow); }
.calendar-event.is-overdue { border-color:rgba(239,68,68,.35); }
.event-mark { width:9px; height:9px; flex:0 0 9px; border-radius:50%; background:#a78bfa; box-shadow:0 0 12px currentColor; }
.event-mark.chapter { background:#38bdf8; }
.event-main { min-width:0; flex:1; }
.event-main b { display:block; overflow-wrap:anywhere; }
.empty-state { text-align:center; padding:34px 18px; }
.empty-icon { font-size:30px; margin-bottom:10px; filter:drop-shadow(0 0 16px var(--accent-glow)); }
.chat-shell { overflow:hidden; }
.chat-messages { display:flex; flex-direction:column; gap:13px; max-height:min(62vh,680px); min-height:280px; overflow:auto; padding:18px 4px; margin-top:12px; scroll-behavior:smooth; }
.chat-message { display:flex; align-items:flex-end; gap:9px; max-width:88%; animation:chat-in .22s ease both; }
.chat-message.mine { align-self:flex-end; flex-direction:row-reverse; }
.chat-avatar { width:34px; height:34px; flex:0 0 34px; display:grid; place-items:center; border-radius:12px; color:white; font-weight:800; background:linear-gradient(145deg,var(--chat-accent),#20263a); box-shadow:0 0 18px color-mix(in srgb,var(--chat-accent) 28%,transparent); }
.chat-bubble { min-width:0; padding:10px 13px; border:1px solid var(--border); border-radius:15px 15px 15px 4px; background:var(--bg-elev); }
.chat-message.mine .chat-bubble { border-color:color-mix(in srgb,var(--accent) 48%,var(--border)); background:color-mix(in srgb,var(--accent) 11%,var(--bg-elev)); border-radius:15px 15px 4px 15px; }
.chat-meta { display:flex; align-items:center; flex-wrap:wrap; gap:7px; margin-bottom:5px; font-size:12px; }
.chat-meta span,.chat-meta time { color:var(--muted); font-size:11px; }
.chat-meta time { margin-left:auto; }
.chat-body { overflow-wrap:anywhere; line-height:1.5; font-size:14px; }
.chat-compose { display:flex; align-items:flex-end; gap:10px; border-top:1px solid var(--border); padding-top:14px; }
.chat-compose textarea { flex:1; min-width:0; resize:vertical; min-height:48px; max-height:150px; border-radius:13px; }
.chat-compose button { min-height:46px; white-space:nowrap; }
.chat-hint { font-size:11px; margin-top:7px; }
.chat-empty { margin:auto; text-align:center; padding:35px 12px; }
@keyframes chat-in { from{opacity:0;transform:translateY(5px)} to{opacity:1;transform:translateY(0)} }
@media(max-width:560px) { .chat-message{max-width:96%;}.chat-compose{flex-direction:column;align-items:stretch;}.chat-compose button{width:100%;}.chat-messages{max-height:58vh;padding:12px 0;} }
@media(prefers-reduced-motion:reduce) { .chat-message{animation:none;} }
.activity-stream { position:relative; padding-left:20px; }
.activity-stream:before { content:""; position:absolute; left:7px; top:8px; bottom:8px; width:1px; background:linear-gradient(var(--accent),rgba(148,163,184,.08)); }
.activity-item { position:relative; display:flex; gap:14px; padding:12px 14px 16px 0; animation:fadeUp .28s ease both; }
.activity-dot { z-index:1; width:16px; height:16px; flex:0 0 16px; display:grid; place-items:center; border-radius:50%; color:#ddd6fe; background:#30245b; border:1px solid rgba(167,139,250,.4); font-size:10px; }
.activity-copy { min-width:0; padding:0 0 12px; border-bottom:1px solid var(--border); flex:1; overflow-wrap:anywhere; }
@media(max-width:899px) { .calendar-filters { grid-template-columns:1fr 1fr; } .calendar-filters input { grid-column:1/-1; } .calendar-day { grid-template-columns:1fr; gap:3px; } .calendar-date { padding:8px 2px 4px; } .calendar-event { flex-wrap:wrap; } .event-main { flex-basis:calc(100% - 34px); } .calendar-summary { gap:7px; } .calendar-summary .stat-box { padding:10px; } .calendar-summary .stat-val { font-size:20px; } }
@media(max-width:430px) { .calendar-filters { grid-template-columns:1fr; } .calendar-filters input { grid-column:auto; } .calendar-event .pill { margin-left:21px; } }
@media(prefers-reduced-motion:reduce) { .card,.btn-primary,.tab-btn,.stat-box,.calendar-event { transition:none!important; } }


/* Beta 0.8–0.9 — profiles, leaderboard and team chat */
.leaderboard-hero { display:flex; align-items:center; justify-content:space-between; min-height:150px; background:radial-gradient(circle at 85% 50%,rgba(168,85,247,.24),transparent 34%),linear-gradient(120deg,rgba(33,27,66,.9),rgba(15,24,42,.92)); }
.leaderboard-hero h2 { margin:12px 0 5px; }
.leaderboard-trophy { font-size:clamp(46px,8vw,82px); filter:drop-shadow(0 0 24px rgba(250,204,21,.35)); animation:trophyFloat 4s ease-in-out infinite; }
.leaderboard-list { display:flex; flex-direction:column; gap:10px; }
.leader-row { display:flex; align-items:center; gap:13px; padding:15px; border:1px solid var(--border); border-radius:17px; background:linear-gradient(110deg,rgba(20,31,51,.92),rgba(12,20,35,.88)); transition:transform .2s,border-color .2s,box-shadow .2s; }
.leader-row:hover { transform:translateY(-2px); border-color:rgba(139,92,246,.4); box-shadow:0 12px 28px rgba(0,0,0,.18); }
.leader-rank { width:34px; text-align:center; font-weight:800; font-variant-numeric:tabular-nums; }
.leader-rank.top { font-size:23px; }
.leader-avatar { width:46px;height:46px;flex:0 0 46px;display:grid;place-items:center;border-radius:15px;background:color-mix(in srgb,var(--member-accent) 24%,#101827);border:1px solid color-mix(in srgb,var(--member-accent) 55%,transparent);color:#fff;font-weight:800;font-size:20px;box-shadow:0 0 20px color-mix(in srgb,var(--member-accent) 22%,transparent); }
.leader-info { min-width:0;flex:1; }.leader-info b { display:block; }.leader-stats { display:flex;flex-direction:column;align-items:flex-end;white-space:nowrap; }.leader-stats b { color:#c4b5fd;font-size:16px; }.achievement-tags { display:flex;gap:5px;flex-wrap:wrap;margin-top:6px; }.achievement-tags .pill { font-size:10px;padding:3px 7px; }
@keyframes trophyFloat { 0%,100%{transform:translateY(0) rotate(-4deg)}50%{transform:translateY(-7px) rotate(4deg)} }
@media(max-width:520px) { .leader-row { gap:8px;padding:11px 9px; }.leader-avatar{width:38px;height:38px;flex-basis:38px;border-radius:12px;}.leader-rank{width:24px;font-size:12px;}.leader-rank.top{font-size:19px;}.leader-stats b{font-size:13px;}.leader-info{font-size:13px;} }


/* TEAM HUB 0.12 — workspace redesign */
:root{
 --bg:#080d18;--bg-elev:#0e1728;--bg-card:#111d31;--bg-hover:#192943;
 --border:rgba(148,163,184,.16);--text:#eef4ff;--muted:#8fa2bd;
 --accent:#8b6cff;--accent-glow:rgba(139,108,255,.2);--radius:20px;
}
body{background:
 radial-gradient(900px 520px at 80% -12%,rgba(107,76,224,.18),transparent 65%),
 radial-gradient(600px 420px at 5% 35%,rgba(14,165,233,.07),transparent 70%),var(--bg);
 padding-bottom:0;letter-spacing:.005em}
.topbar{height:76px;padding:0 clamp(18px,4vw,54px);background:rgba(8,13,24,.82);
 border-bottom:1px solid var(--border);box-shadow:0 10px 40px rgba(0,0,0,.12)}
.brand{font-size:19px;letter-spacing:.02em}.brand-badge{padding:6px 10px;border-radius:999px;
 background:rgba(139,108,255,.15);border:1px solid rgba(139,108,255,.35);color:#cfc3ff;font-size:10px;letter-spacing:.12em}
.container{max-width:1440px;padding:30px clamp(18px,4vw,54px)}
#app-screen{padding-bottom:60px}
.card{background:linear-gradient(145deg,rgba(20,33,55,.96),rgba(14,24,41,.96));
 border:1px solid var(--border);border-radius:22px;padding:22px;margin-bottom:18px;
 box-shadow:0 12px 36px rgba(0,0,0,.13);animation:fadeUp .28s ease}
.card h2{font-size:clamp(21px,2.2vw,29px);letter-spacing:-.035em}
.card h3,h3{letter-spacing:-.02em}
.stat-box{background:linear-gradient(145deg,rgba(26,41,66,.9),rgba(15,26,44,.9));
 border:1px solid rgba(148,163,184,.13);border-radius:17px;padding:17px;min-height:88px}
.stat-val{font-size:30px;letter-spacing:-.04em}
.grid-4{gap:12px}.grid-2{gap:16px}
button,input,select,textarea{border-radius:12px}
button{transition:transform .18s ease,border-color .18s ease,background .18s ease,box-shadow .18s ease}
button:hover{transform:translateY(-1px);border-color:rgba(167,139,250,.45)}
.btn-primary{background:linear-gradient(120deg,#7958ed,#9a68f5);box-shadow:0 7px 22px rgba(124,88,237,.22)}
.btn-primary:hover{box-shadow:0 10px 28px rgba(124,88,237,.32)}
.tabs{gap:8px;margin:18px 0}.tab-btn{padding:10px 16px;border:1px solid transparent;background:rgba(15,25,43,.75)}
.tab-btn.active{background:rgba(139,108,255,.18);border-color:rgba(139,108,255,.45);color:#ded5ff}
.pill{padding:5px 10px}.k-col{border-radius:18px;background:rgba(12,22,38,.8);border-color:var(--border)}
.k-card{border-radius:14px;background:linear-gradient(145deg,#172740,#111e32);border-color:rgba(148,163,184,.14)}
.modal{border-radius:24px;background:#111d31;box-shadow:0 28px 100px rgba(0,0,0,.55)}
#auth-screen{max-width:520px!important;padding-top:clamp(36px,8vh,90px)}
#auth-screen .card{padding:clamp(24px,5vw,38px);background:linear-gradient(150deg,rgba(24,35,61,.98),rgba(13,22,39,.98))}
#auth-screen .card h2{font-size:30px;line-height:1.12}
#auth-screen form{gap:12px}#auth-screen input{min-height:48px;padding:13px 15px}
#auth-screen form button{min-height:48px}
#toast{border-radius:14px;backdrop-filter:blur(16px)}
/* Desktop: persistent workspace rail */
@media(min-width:900px){
 body{padding-left:0}
 .bottom-nav{left:0;top:76px;bottom:0;right:auto;width:224px;padding:24px 14px;
  display:flex;flex-direction:column;justify-content:flex-start;align-items:stretch;gap:8px;
  background:rgba(10,17,30,.88);border-top:0;border-right:1px solid var(--border);backdrop-filter:blur(18px)}
 .nav-item{width:100%;min-height:48px;flex-direction:row;justify-content:flex-start;gap:13px;
  padding:0 16px;border-radius:13px;font-size:14px;text-align:left}
 .nav-item span:first-child{font-size:18px;width:24px}
 .nav-item.active{background:rgba(139,108,255,.16);color:#e5ddff;box-shadow:inset 3px 0 #9b83ff}
 #app-screen.container{margin-left:224px;max-width:calc(1440px + 224px);padding:34px clamp(24px,4vw,58px)}
 #auth-screen{margin-left:auto;margin-right:auto}
 #top-actions{margin-left:auto}
}
@media(max-width:899px){
 .topbar{height:64px;padding:0 15px}.brand{font-size:16px}.brand-badge{font-size:9px}
 .container{padding:17px 14px}.card{padding:17px;border-radius:18px}
 .grid-4{grid-template-columns:repeat(2,minmax(0,1fr))}
 .stat-val{font-size:25px}
 .bottom-nav{padding:7px 3px calc(7px + env(safe-area-inset-bottom));}
 .nav-item{padding:5px 7px;min-width:0;font-size:10px}
 #app-screen{padding-bottom:90px}
 #auth-screen{padding-top:34px}
}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.01ms!important;transition-duration:.01ms!important}}



/* ================================================================
   TEAM HUB 0.14 — bespoke visual identity: EDITORIAL / CREATIVE LAB
   Purpose: calm, tactile workspace with a distinct manga-studio feel.
   ================================================================ */
:root{
  --bg:#090f17;--bg-elev:#101a25;--bg-card:#121f2c;--bg-hover:#1a2b39;
  --border:rgba(174,197,208,.14);--text:#f1f6f4;--muted:#9aaeb2;
  --accent:#9fe3c5;--accent-glow:rgba(159,227,197,.16);--radius:20px;
  --surface-2:#172735;--surface-3:#1d3340;--ink:#07110f;
  --coral:#ff9a7b;--sky:#a7c8ff;--shadow-soft:0 18px 48px rgba(0,0,0,.18);
  color-scheme:dark;
}
[data-theme="cyber"],[data-theme="dark"]{
  --bg:#090f17;--bg-elev:#101a25;--bg-card:#121f2c;--bg-hover:#1a2b39;
  --border:rgba(174,197,208,.14);--text:#f1f6f4;--muted:#9aaeb2;
  --accent:#9fe3c5;--accent-glow:rgba(159,227,197,.16);--surface-2:#172735;--surface-3:#1d3340;
}
[data-theme="light"]{
  --bg:#eef2ee;--bg-elev:#f8faf7;--bg-card:#ffffff;--bg-hover:#e8f0eb;
  --border:rgba(42,75,65,.14);--text:#172a27;--muted:#617570;
  --accent:#287c61;--accent-glow:rgba(40,124,97,.12);--surface-2:#edf4ef;--surface-3:#dcebe2;
  --ink:#f6fff9;--shadow-soft:0 18px 48px rgba(35,67,54,.08);color-scheme:light;
}
[data-theme="emerald"]{--accent:#61d9a9;--accent-glow:rgba(97,217,169,.16)}
[data-theme="crimson"]{--accent:#ff8b88;--accent-glow:rgba(255,139,136,.16)}
[data-theme="amber"]{--accent:#efc477;--accent-glow:rgba(239,196,119,.16)}
[data-theme="rgb"]{--accent:#b7a1ff;--accent-glow:rgba(183,161,255,.2)}
html{scroll-behavior:smooth;background:var(--bg)}
body{
  background:
    radial-gradient(ellipse 65% 38% at 83% -12%,rgba(87,156,133,.13),transparent 72%),
    radial-gradient(ellipse 40% 38% at -8% 42%,rgba(119,146,184,.08),transparent 72%),
    linear-gradient(145deg,var(--bg),var(--bg));
  color:var(--text);letter-spacing:.002em;font-feature-settings:"ss01" on;
}
body:before{content:"";position:fixed;inset:0;pointer-events:none;z-index:-1;opacity:.16;
  background-image:linear-gradient(rgba(180,210,200,.035) 1px,transparent 1px),linear-gradient(90deg,rgba(180,210,200,.035) 1px,transparent 1px);
  background-size:46px 46px;mask-image:linear-gradient(to bottom,black,transparent 78%)}
::selection{background:var(--accent);color:#07110f}
::-webkit-scrollbar{width:9px;height:9px}::-webkit-scrollbar-thumb{background:rgba(150,180,170,.24);border:2px solid var(--bg);border-radius:10px}
.topbar{
  height:76px;padding:0 clamp(18px,4vw,56px);gap:18px;
  background:color-mix(in srgb,var(--bg) 86%,transparent);backdrop-filter:blur(24px) saturate(145%);
  border-bottom:1px solid var(--border);box-shadow:0 8px 32px rgba(0,0,0,.09)
}
.brand{gap:12px;min-width:0}.brand-mark{width:34px;height:34px;display:inline-flex;align-items:center;justify-content:center;gap:3px;
  padding:6px;border-radius:11px;background:linear-gradient(145deg,var(--accent),#b9d4ff);box-shadow:0 5px 18px var(--accent-glow);transform:rotate(-5deg)}
.brand-mark i{display:block;width:4px;border-radius:5px;background:#0b1715}.brand-mark i:nth-child(1){height:12px}.brand-mark i:nth-child(2){height:20px}.brand-mark i:nth-child(3){height:15px}
.brand-lockup{display:flex;flex-direction:column;gap:2px;line-height:1}.brand-lockup b{font-size:18px;letter-spacing:.08em;font-weight:900}.brand-lockup b span{color:var(--accent)}
.brand-lockup small{font-size:8px;letter-spacing:.21em;color:var(--muted);font-weight:800}
.brand-badge{background:transparent;border:1px solid var(--border);color:var(--muted);border-radius:999px;padding:5px 9px;font-size:9px;letter-spacing:.12em}
#top-actions{gap:8px}#top-actions button{min-height:38px;border-radius:999px;padding:8px 13px;font-size:12px}
.container{max-width:1500px;padding:30px clamp(18px,3.8vw,58px)}
#app-screen.container{padding-top:30px}
.card{background:linear-gradient(145deg,color-mix(in srgb,var(--bg-card) 97%,white 3%),var(--bg-card));border:1px solid var(--border);
  border-radius:20px;padding:21px;margin-bottom:16px;box-shadow:var(--shadow-soft);backdrop-filter:blur(10px)}
.card:hover{border-color:color-mix(in srgb,var(--accent) 28%,var(--border))}
.card h2,h2{font-size:clamp(22px,2vw,30px);line-height:1.1;letter-spacing:-.045em;font-weight:780}
.card h3,h3,h4{letter-spacing:-.025em}h3{font-size:18px}
.muted{color:var(--muted);line-height:1.55}.stat-box{background:linear-gradient(145deg,var(--surface-2),color-mix(in srgb,var(--bg-elev) 82%,var(--surface-2)));
  border:1px solid var(--border);border-radius:16px;padding:16px;min-height:88px}
.stat-val{font-size:29px;line-height:1.1;letter-spacing:-.055em;font-weight:850;color:var(--text)}
button,input,select,textarea{border-radius:12px;border-color:var(--border);background:var(--bg-elev);color:var(--text)}
input,select,textarea{min-height:42px}textarea{resize:vertical}
button{font-weight:700;letter-spacing:-.01em}button:hover{transform:translateY(-1px);border-color:color-mix(in srgb,var(--accent) 55%,var(--border));background:var(--bg-hover)}
button:active{transform:translateY(0) scale(.985)}
button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.btn-primary{background:var(--accent);border-color:var(--accent);color:#092017;box-shadow:0 8px 22px var(--accent-glow)}
[data-theme="light"] .btn-primary{color:white}
.btn-primary:hover{background:color-mix(in srgb,var(--accent) 88%,white);border-color:var(--accent);filter:none;box-shadow:0 11px 28px var(--accent-glow)}
.btn-sm{padding:8px 12px;border-radius:10px;font-size:12px}.pill{border-radius:999px;font-size:11px;padding:5px 10px;letter-spacing:.01em}
.pill.accent{background:var(--accent-glow);border-color:color-mix(in srgb,var(--accent) 42%,transparent);color:var(--accent)}
.tabs{gap:7px;padding:5px 0 9px;margin:16px 0 18px}.tab-btn{border-radius:999px;padding:10px 15px;background:transparent;border:1px solid transparent;color:var(--muted)}
.tab-btn.active{background:var(--surface-3);border-color:color-mix(in srgb,var(--accent) 34%,var(--border));color:var(--text);box-shadow:inset 0 0 0 1px rgba(255,255,255,.015)}
.grid-2{gap:16px}.grid-4{gap:12px}
.progress{height:8px;background:var(--surface-2);border-radius:20px}.progress>div{background:linear-gradient(90deg,var(--accent),#b3d5ff);border-radius:20px}
.k-col{border-radius:18px;background:color-mix(in srgb,var(--bg-elev) 90%,transparent);border-color:var(--border)}
.k-card{border-radius:14px;background:linear-gradient(145deg,var(--surface-2),var(--bg-card));border-color:var(--border);box-shadow:0 8px 20px rgba(0,0,0,.09)}
.modal-bg{background:rgba(3,8,12,.72);backdrop-filter:blur(12px)}.modal{border-radius:22px;border-color:var(--border);background:var(--bg-card);box-shadow:0 30px 100px rgba(0,0,0,.48);padding:24px}
.toast{top:88px;right:20px;border-radius:14px;background:var(--bg-card);border-color:var(--accent);box-shadow:0 16px 42px rgba(0,0,0,.3);padding:12px 16px}
/* Dashboard hero: custom editorial cover composition, no stock imagery. */
.studio-hero{position:relative;isolation:isolate;overflow:hidden;display:grid;grid-template-columns:minmax(0,1.12fr) minmax(300px,.88fr);gap:30px;min-height:360px;
  margin:2px 0 22px;padding:clamp(26px,4vw,48px);border:1px solid rgba(171,209,194,.18);border-radius:26px;
  background:linear-gradient(112deg,rgba(17,34,43,.98) 0%,rgba(17,36,44,.97) 46%,rgba(26,47,52,.94) 100%);
  box-shadow:0 26px 70px rgba(0,0,0,.2)}
.studio-hero:before{content:"";position:absolute;z-index:-1;inset:0;opacity:.2;background:repeating-linear-gradient(135deg,transparent 0 19px,rgba(202,240,224,.08) 20px,transparent 21px 40px);mask-image:linear-gradient(100deg,transparent 15%,black 100%)}
.studio-hero:after{content:"";position:absolute;z-index:-1;width:500px;height:500px;border:1px solid rgba(159,227,197,.12);border-radius:50%;right:4%;top:-62%;box-shadow:0 0 0 45px rgba(159,227,197,.025),0 0 0 90px rgba(159,227,197,.02)}
.studio-hero-copy{position:relative;z-index:2;align-self:center;max-width:650px}.hero-kicker{display:flex;align-items:center;gap:9px;color:#a8c0b7;font-size:9px;font-weight:850;letter-spacing:.2em}
.live-dot{width:7px;height:7px;border-radius:50%;background:#a6e7c9;box-shadow:0 0 0 5px rgba(166,231,201,.1),0 0 14px #a6e7c9}.hero-kicker-line{height:1px;width:40px;background:linear-gradient(90deg,rgba(166,231,201,.5),transparent)}
.studio-hero h1{margin:23px 0 14px;color:#f2f7f3;font-size:clamp(34px,4.2vw,58px);line-height:.99;letter-spacing:-.065em;font-weight:850}
.studio-hero h1 em{font-style:normal;color:#a4e7c7}.hero-lead{max-width:510px;color:#a9beb8;font-size:14px;line-height:1.75;margin:0}
.hero-actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-top:25px}.hero-create{min-height:47px;border-radius:13px;padding:0 18px;font-size:13px}.hero-create span{font-size:19px;vertical-align:-1px;margin-right:5px}
.hero-secondary{background:transparent;border:1px solid rgba(185,216,203,.2);color:#d6e7df;min-height:47px;border-radius:13px;padding:0 16px;font-size:12px}.hero-secondary span{color:#a4e7c7;margin-left:7px;font-size:16px}
.hero-footnote{display:flex;align-items:center;gap:8px;color:#7f9d91;font-size:10px;letter-spacing:.035em;margin-top:26px}.hero-footnote-mark{color:#a4e7c7;font-size:15px}
.studio-hero-art{position:relative;min-height:280px;display:grid;place-items:center;perspective:900px}.art-glow{position:absolute;width:260px;height:260px;border-radius:50%;background:radial-gradient(circle,rgba(159,227,197,.2),rgba(116,163,166,.08) 45%,transparent 70%);filter:blur(6px)}
.art-orbit{position:absolute;border:1px solid rgba(176,220,204,.23);border-radius:50%;transform:rotate(-24deg)}.orbit-one{width:350px;height:170px}.orbit-two{width:280px;height:235px;transform:rotate(52deg);border-color:rgba(176,220,204,.12)}
.art-sheet{position:absolute;width:190px;height:245px;border-radius:5px;padding:15px 14px;box-shadow:0 24px 45px rgba(0,0,0,.28);overflow:hidden}
.art-sheet span{font-size:7px;letter-spacing:.18em;font-weight:900}.sheet-back{background:#d4dfd7;color:#233b37;transform:translate(62px,-3px) rotate(11deg)}.sheet-back b{display:block;font-size:64px;line-height:1;margin-top:45px;color:#52786a}.sheet-back i{position:absolute;bottom:16px;left:14px;font-size:7px;letter-spacing:.2em;font-style:normal}
.sheet-mid{background:#c4d4d3;color:#1b3435;transform:translate(-48px,13px) rotate(-10deg)}.art-lines{display:grid;gap:9px;margin-top:52px}.art-lines i{height:2px;background:#52736d;opacity:.55}.art-lines i:nth-child(2){width:68%}.art-lines i:nth-child(3){width:84%}.art-lines i:nth-child(4){width:48%}.sheet-mid b{position:absolute;bottom:16px;right:14px;font-size:10px;letter-spacing:.16em}
.sheet-front{background:linear-gradient(155deg,#f2e9d9,#d4e5d7);color:#162e2b;transform:translate(11px,2px) rotate(2deg);border:5px solid rgba(255,255,255,.55)}
.sheet-front>span{position:relative;z-index:2}.art-cover-figure{position:absolute;width:145px;height:138px;top:53px;left:20px;background:linear-gradient(140deg,#83b6a4,#365c59);clip-path:polygon(50% 0,100% 24%,86% 100%,14% 100%,0 24%);opacity:.9}
.art-cover-figure i{position:absolute;width:58px;height:58px;left:46px;top:13px;border-radius:48% 48% 43% 43%;background:#1b3433}.art-cover-figure b{position:absolute;left:23px;top:73px;width:103px;height:90px;background:#1b3433;clip-path:polygon(28% 0,72% 0,100% 100%,0 100%)}.art-cover-figure em{position:absolute;left:68px;top:10px;width:4px;height:110px;background:#c4a77d;transform:rotate(16deg)}
.sheet-front strong{position:absolute;left:13px;bottom:32px;font-size:26px;line-height:.83;letter-spacing:-.08em;font-weight:950}.sheet-front strong span{color:#4c9579;font-size:32px}.sheet-front small{position:absolute;bottom:13px;right:12px;font-size:5px;letter-spacing:.1em;font-weight:900}
.art-stamp{position:absolute;right:3%;top:9%;width:48px;height:48px;border:1px solid rgba(190,231,212,.55);border-radius:50%;display:grid;place-content:center;text-align:center;color:#b9e6d2;font-weight:900;font-size:15px;line-height:.8;transform:rotate(12deg)}.art-stamp small{font-size:5px;letter-spacing:.17em;margin-top:4px}
.art-caption{position:absolute;bottom:2px;right:2px;color:#82a297;font-size:7px;letter-spacing:.18em}.art-caption span{color:#c1ead6;font-weight:900}
/* Authentication is calm and confident, not a generic form card. */
#auth-screen{max-width:510px!important;padding-top:clamp(34px,8vh,88px)}#auth-screen .auth-card{position:relative;overflow:hidden;padding:clamp(26px,5vw,42px);border-radius:26px;background:linear-gradient(150deg,var(--bg-card),var(--bg-elev));}
#auth-screen .auth-card:before{content:"";position:absolute;right:-120px;top:-150px;width:300px;height:300px;border-radius:50%;border:1px solid var(--border);box-shadow:0 0 0 35px rgba(159,227,197,.025),0 0 0 75px rgba(159,227,197,.02);pointer-events:none}
.auth-emblem{position:relative;display:flex;align-items:center;gap:10px;margin-bottom:34px;font-size:11px;font-weight:900;letter-spacing:.12em}.auth-emblem .brand-mark{width:30px;height:30px}.auth-emblem>span:last-child{display:flex;flex-direction:column;gap:3px}.auth-emblem small{font-size:7px;letter-spacing:.2em;color:var(--muted)}
.auth-kicker{color:var(--accent);font-size:9px;font-weight:900;letter-spacing:.18em;margin-bottom:12px}#auth-screen .auth-card h2{font-size:clamp(31px,6vw,43px);line-height:.98;letter-spacing:-.06em}#auth-screen .auth-card h2 em{font-style:normal;color:var(--accent)}
#auth-screen .tabs{border-bottom:1px solid var(--border);padding-bottom:12px}#auth-screen .tab-btn{flex:1;border-radius:10px}#auth-screen form button{min-height:48px}
/* Navigation rail on desktop; thumb-friendly dock on phones. */
@media(min-width:900px){
 .bottom-nav{left:0;top:76px;bottom:0;width:238px;padding:28px 15px 24px;gap:7px;align-items:stretch;justify-content:flex-start;
  background:color-mix(in srgb,var(--bg) 91%,transparent);border-right:1px solid var(--border);backdrop-filter:blur(22px)}
 .bottom-nav:before{content:"YOUR WORKSPACE";display:block;padding:0 15px 13px;color:var(--muted);font-size:8px;font-weight:900;letter-spacing:.2em}
 .nav-item{position:relative;width:100%;min-height:48px;justify-content:flex-start;gap:13px;padding:0 14px;border:1px solid transparent;border-radius:13px;color:var(--muted);font-size:12px;letter-spacing:.01em}
 .nav-item span:first-child{display:grid;place-items:center;width:25px;height:25px;border-radius:8px;font-size:15px;background:rgba(150,180,170,.07)}
 .nav-item.active{color:var(--text);background:var(--surface-2);border-color:var(--border);box-shadow:none}
 .nav-item.active:before{content:"";position:absolute;left:-16px;top:11px;bottom:11px;width:3px;background:var(--accent);border-radius:0 5px 5px 0}
 .nav-item.active span:first-child{background:var(--accent-glow);color:var(--accent)}
 #app-screen.container{margin-left:238px;max-width:calc(1500px + 238px);padding:32px clamp(24px,4vw,62px)}
 #auth-screen{margin-left:auto;margin-right:auto}
}
#view-teams> .card:first-child,#view-messages> .card:first-child,#view-platform> .card:first-child{background:linear-gradient(120deg,var(--bg-card),var(--surface-2));border-color:var(--border)}
#view-workspace> .card:first-child{background:linear-gradient(115deg,#172a32,#142536 70%,#1b3040);border-color:rgba(159,227,197,.18)}
#ws-tabs{position:relative;border-bottom:1px solid var(--border);padding-bottom:13px}
#ws-tabs .tab-btn{font-size:11px;padding:9px 13px}
#cab-name{font-size:clamp(20px,2vw,25px);letter-spacing:-.04em}
.hero-mini-stats{display:flex;align-items:center;gap:13px;margin-top:12px;color:#b6d2c6}.hero-mini-stats span{display:flex;align-items:baseline;gap:5px}.hero-mini-stats b{font-size:13px;color:#e5f5ec;font-weight:900}.hero-mini-stats small{font-size:9px;color:#89a99a}.hero-mini-stats>i{width:3px;height:3px;border-radius:50%;background:#739789}
@media(max-width:899px){.hero-mini-stats{margin-top:9px}}
#cab-tasks .card,#cab-projects .card,#cab-history .card,#cab-notes .card{transition:transform .2s,border-color .2s,box-shadow .2s}
#cab-tasks .card:hover,#cab-projects .card:hover{transform:translateY(-2px);box-shadow:0 18px 38px rgba(0,0,0,.17)}
.bottom-nav .nav-item{transition:background .18s,color .18s,border-color .18s,transform .18s}
@media(max-width:899px){
 .topbar{height:65px;padding:0 14px}.brand-lockup b{font-size:16px}.brand-mark{width:30px;height:30px}.brand-badge{font-size:8px;padding:4px 7px}
 .container,#app-screen.container{padding:16px 13px}.card{padding:17px;border-radius:17px}.grid-4{grid-template-columns:repeat(2,minmax(0,1fr))}
 .studio-hero{grid-template-columns:1fr;gap:3px;min-height:auto;margin:1px 0 16px;padding:24px 20px 8px;border-radius:21px}
 .studio-hero h1{font-size:clamp(35px,9vw,48px);margin:18px 0 12px}.hero-lead{font-size:12px;max-width:100%}.hero-actions{margin-top:19px;gap:8px}.hero-create,.hero-secondary{min-height:43px;padding:0 12px;font-size:11px}
 .hero-footnote{margin-top:16px;font-size:9px}.studio-hero-art{min-height:220px;margin-top:0;transform:scale(.88);transform-origin:top center;margin-bottom:-22px}
 .art-sheet{width:155px;height:200px}.sheet-back{transform:translate(52px,-3px) rotate(11deg)}.sheet-mid{transform:translate(-40px,13px) rotate(-10deg)}
 .sheet-back b{font-size:52px;margin-top:35px}.art-cover-figure{transform:scale(.82);transform-origin:top left;top:45px;left:18px}.sheet-front strong{font-size:22px}.art-stamp{right:4%;top:4%}
 #auth-screen{padding-top:26px}.auth-emblem{margin-bottom:25px}
 .bottom-nav{padding:7px 4px calc(7px + env(safe-area-inset-bottom));background:color-mix(in srgb,var(--bg-elev) 94%,transparent);backdrop-filter:blur(24px)}
 .nav-item{min-width:0;flex:1;padding:5px 3px;font-size:9px;gap:3px}.nav-item span:first-child{font-size:16px}
 .tabs{margin:12px 0 14px}.tab-btn{padding:9px 12px;font-size:11px}
 .modal{padding:19px;border-radius:19px}.toast{top:72px;left:12px;right:12px;text-align:center}
}
@media(max-width:390px){.brand-badge{display:none}.hero-kicker{font-size:8px;letter-spacing:.12em}.studio-hero{padding-left:17px;padding-right:17px}.hero-actions{align-items:stretch;flex-direction:column}.hero-actions button{width:100%}.studio-hero-art{transform:scale(.78);margin-bottom:-38px}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}*,*::before,*::after{animation:none!important;transition:none!important}}


/* Browsing surfaces: teams and titles feel like curated studio cards. */
.team-tile{position:relative;isolation:isolate;overflow:hidden;display:flex;flex-direction:column;min-height:220px;padding:20px 21px 17px;
 background:linear-gradient(145deg,color-mix(in srgb,var(--bg-card) 90%,var(--surface-2)),var(--bg-card));transition:transform .22s,border-color .22s,box-shadow .22s}
.team-tile:before{content:"";position:absolute;z-index:-1;right:-54px;top:-74px;width:190px;height:190px;border:1px solid color-mix(in srgb,var(--accent) 18%,transparent);border-radius:50%;box-shadow:0 0 0 23px color-mix(in srgb,var(--accent) 3%,transparent),0 0 0 49px color-mix(in srgb,var(--accent) 2%,transparent)}
.team-tile:hover{transform:translateY(-3px);border-color:color-mix(in srgb,var(--accent) 42%,var(--border));box-shadow:0 22px 48px rgba(0,0,0,.2)}
.team-tile-head{display:flex;align-items:center;gap:11px;min-height:44px}.team-glyph{width:42px;height:42px;flex:0 0 42px;display:grid;place-items:center;border-radius:13px;
 background:linear-gradient(145deg,var(--accent-glow),var(--surface-3));border:1px solid color-mix(in srgb,var(--accent) 28%,var(--border));color:var(--accent);font-size:14px;font-weight:950;letter-spacing:-.06em}
.team-overline{flex:1;min-width:0;color:var(--muted);font-size:8px;font-weight:900;letter-spacing:.16em}.team-overline span{display:block;margin-top:4px;color:var(--accent);font-size:9px;letter-spacing:.08em}.team-index{color:var(--muted);font-size:8px;font-weight:800;letter-spacing:.12em}
.team-tile h3,.team-tile h4{position:relative;margin:19px 0 5px;font-size:21px;letter-spacing:-.045em}.team-tile p{position:relative;margin:0 0 21px;max-width:560px;font-size:12px;flex:1}
.team-tile-foot{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-top:auto;padding-top:13px;border-top:1px solid var(--border)}
.team-member-count{display:flex;align-items:center;gap:7px;color:var(--muted);font-size:10px;white-space:nowrap}.team-member-count i{width:6px;height:6px;background:var(--accent);border-radius:50%;box-shadow:0 0 0 4px var(--accent-glow)}
.team-tile-foot button{white-space:nowrap}.team-tile-foot button span{margin-left:5px;font-size:14px}
.catalog-tile{min-height:205px}.catalog-tile h4{font-size:18px;margin-top:17px}
.project-tile{position:relative;isolation:isolate;overflow:hidden;min-height:190px;display:flex;flex-direction:column;background:linear-gradient(145deg,var(--bg-card),var(--surface-2));transition:transform .2s,border-color .2s,box-shadow .2s}
.project-tile:after{content:"";position:absolute;z-index:-1;right:-42px;bottom:-68px;width:170px;height:170px;border:1px solid color-mix(in srgb,var(--accent) 19%,transparent);border-radius:50%;box-shadow:0 0 0 18px color-mix(in srgb,var(--accent) 3%,transparent),0 0 0 39px color-mix(in srgb,var(--accent) 2%,transparent)}
.project-tile:hover{transform:translateY(-3px);border-color:color-mix(in srgb,var(--accent) 40%,var(--border));box-shadow:0 20px 44px rgba(0,0,0,.19)}
.project-tile h4{font-size:18px;max-width:80%}.project-tile .progress{margin-top:auto}
@media(max-width:560px){.team-tile{padding:16px;min-height:205px}.team-tile h3{font-size:19px}.team-tile-foot{align-items:flex-start;flex-direction:column}.team-tile-foot button{width:100%}.team-member-count{white-space:normal}}

</style>
</head>
<body data-app-mode="{{ 'mini' if mini_mode else 'full' }}">

<div class="topbar">
  <div class="brand">
    <span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
    <span class="brand-lockup"><b>TEAM<span>HUB</span></b><small>CREATIVE OPERATIONS</small></span>
    <span class="brand-badge">BETA 0.16</span>
  </div>
  <div id="top-actions" class="row"></div>
</div>

<div id="toast" class="toast"></div>

<!-- ЭКРАН ВХОДА / РЕГИСТРАЦИИ -->
<div id="auth-screen" class="container hidden" style="max-width:440px; padding-top:28px;">
  <div class="card auth-card">
    <div class="auth-emblem"><span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span><span>TEAM HUB <small>CREATIVE OPERATIONS</small></span></div>
    <div class="auth-kicker">ОДНА ПЛАТФОРМА · МНОГО ИСТОРИЙ</div>
    <h2 style="margin:0 0 9px;">Истории создают<br><em>вместе.</em></h2>
    <p class="muted" style="margin:0 0 22px;">Рабочее пространство для команд манги, манхвы и маньхуа. Найди своих людей и доводи каждый выпуск до финала.</p>
    <div id="tg-login-box" class="hidden" style="margin-bottom:14px;">
      <button class="btn-primary" style="width:100%;" onclick="loginTelegram()">⚡ Войти через Telegram Mini App</button>
    </div>
    <div class="tabs">
      <button id="tab-login" class="tab-btn active" onclick="switchAuthTab('login')">Вход</button>
      <button id="tab-reg" class="tab-btn" onclick="switchAuthTab('reg')">Регистрация</button>
    </div>
    <form id="form-login" class="stack" onsubmit="submitLogin(event)">
      <input name="username" placeholder="Логин (латиница)" required>
      <input name="password" type="password" placeholder="Пароль" required>
      <button class="btn-primary" type="submit">Войти</button>
    </form>
    <form id="form-reg" class="stack hidden" onsubmit="submitRegister(event)">
      <input name="name" placeholder="Отображаемое имя / ник" required>
      <input name="username" placeholder="Логин (a-z, 0-9, _)" required>
      <input name="password" type="password" placeholder="Пароль (минимум 8 символов)" required>
      <button class="btn-primary" type="submit">Создать аккаунт</button>
    </form>
  </div>
</div>

<!-- ОСНОВНОЕ ПРИЛОЖЕНИЕ -->
<div id="app-screen" class="container hidden">
  <!-- 1. ЛИЧНЫЙ КАБИНЕТ / МОИ ЗАДАЧИ -->
  <section id="view-cabinet">
    <div class="studio-hero" id="studio-hero">
      <div class="studio-hero-copy">
        <div class="hero-kicker"><span class="live-dot"></span> ТВОЁ ТВОРЧЕСКОЕ ПРОСТРАНСТВО <span class="hero-kicker-line"></span></div>
        <h1><span id="hero-greeting">С возвращением.</span><br><em>Пора создавать.</em></h1>
        <p class="hero-lead">Команды, главы и дедлайны — в одном ритме. Собирай людей, превращай идеи в проекты и выпускай истории вместе.</p>
        <div class="hero-actions">
          <button class="btn-primary hero-create" onclick="openCreateTeamModal()"><span>＋</span> Создать команду</button>
          <button class="hero-secondary" onclick="showMainView('teams')">Исследовать команды <span>↗</span></button>
        </div>
        <div class="hero-footnote"><span class="hero-footnote-mark">✳</span> Место, где творчество становится командной работой</div>
        <div class="hero-mini-stats"><span><b id="hero-team-count">0</b> <small>команд</small></span><i></i><span><b id="hero-task-count">0</b> <small>активных задач</small></span></div>
      </div>
      <div class="studio-hero-art" aria-hidden="true">
        <div class="art-glow"></div><div class="art-orbit orbit-one"></div><div class="art-orbit orbit-two"></div>
        <div class="art-sheet sheet-back"><span>CHAPTER / 08</span><b>余白</b><i>STORY IN MOTION</i></div>
        <div class="art-sheet sheet-mid"><span>TEAM NOTES</span><div class="art-lines"><i></i><i></i><i></i><i></i></div><b>01 — 04</b></div>
        <div class="art-sheet sheet-front"><span>ISSUE Nº 014</span><div class="art-cover-figure"><i></i><b></b><em></em></div><strong>MAKE<br>IT<br>TOGETHER<span>.</span></strong><small>YOUR NEXT RELEASE STARTS HERE</small></div>
        <div class="art-stamp">TH<br><small>STUDIO</small></div>
        <div class="art-caption"><span>01</span> / IDEAS INTO STORIES</div>
      </div>
    </div>
    <div class="card">
      <div class="row">
        <div>
          <h2 id="cab-name" style="margin:0;">—</h2>
          <div id="cab-sub" class="muted"></div>
        </div>
        <button class="btn-sm" onclick="openProfileModal()">⚙️ Профиль и тема</button>
      </div>
      <div class="grid-4" style="margin-top:14px;">
        <div class="stat-box"><div class="muted">Мои команды</div><div id="st-teams" class="stat-val">0</div></div>
        <div class="stat-box"><div class="muted">Активные задачи</div><div id="st-active" class="stat-val">0</div></div>
        <div class="stat-box"><div class="muted">Просрочено</div><div id="st-overdue" class="stat-val" style="color:var(--danger)">0</div></div>
        <div class="stat-box"><div class="muted">Выполнено</div><div id="st-done" class="stat-val" style="color:var(--ok)">0</div></div>
      </div>
    </div>

    <div class="tabs">
      <button class="tab-btn active" onclick="setCabSub('tasks', this)">📋 Мои задачи</button>
      <button class="tab-btn" onclick="setCabSub('projects', this)">📚 Текущие проекты</button>
      <button class="tab-btn" onclick="setCabSub('history', this)">✅ История работы</button>
      <button class="tab-btn" onclick="setCabSub('notes', this)">🔔 Уведомления <span id="badge-notes"></span></button>
    </div>

    <div id="cab-tasks"></div>
    <div id="cab-projects" class="hidden"></div>
    <div id="cab-history" class="hidden"></div>
    <div id="cab-notes" class="hidden"></div>
  </section>

  <!-- 2. КОМАНДЫ И ПОИСК -->
  <section id="view-teams" class="hidden">
    <div class="card">
      <div class="row">
        <h2 style="margin:0;">🌐 Команды</h2>
        <div class="row">
          <button class="btn-sm" onclick="openInviteAcceptModal()">🔗 Вступить по коду</button>
          <button class="btn-primary btn-sm" onclick="openCreateTeamModal()">+ Создать команду</button>
        </div>
      </div>
      <div class="row" style="margin-top:12px;">
        <input id="team-search-input" style="flex:1;" placeholder="Поиск открытых команд по названию или описанию..." oninput="searchTeams()">
      </div>
    </div>

    <h3>Мои команды</h3>
    <div id="my-teams-list" class="grid-2"></div>

    <h3 style="margin-top:20px;">Каталог команд</h3>
    <div id="public-teams-list" class="grid-2"></div>
    <h3 style="margin-top:24px;">🏆 Рейтинг команд</h3>
    <div id="team-leaderboard" class="leaderboard-list"></div>
  </section>

  <!-- 3. РАБОЧЕЕ ПРОСТРАНСТВО КОМАНДЫ -->
  <section id="view-workspace" class="hidden">
    <div class="card">
      <div class="row">
        <div>
          <div class="row" style="justify-content:flex-start;">
            <button class="btn-sm" onclick="showMainView('teams')">← Все команды</button>
            <span id="ws-role-pill" class="pill accent"></span>
            <span id="ws-pos-pill" class="pill"></span>
          </div>
          <h2 id="ws-title" style="margin:8px 0 4px;">Команда</h2>
          <div id="ws-desc" class="muted"></div>
        </div>
      </div>
    </div>

    <div class="tabs" id="ws-tabs">
      <button class="tab-btn active" onclick="switchWsTab('projects', this)">📚 Проекты и главы</button>
      <button class="tab-btn" onclick="switchWsTab('board', this)">🗂 Канбан-доска</button>
      <button class="tab-btn" onclick="switchWsTab('calendar', this)">🗓 Календарь</button>
      <button class="tab-btn" onclick="switchWsTab('activity', this)">⚡ Активность</button>
      <button class="tab-btn" onclick="switchWsTab('chat', this)">💬 Чат</button>
      <button class="tab-btn" onclick="switchWsTab('leaderboard', this)">🏆 Рейтинг</button>
      <button class="tab-btn" onclick="switchWsTab('files', this)">📁 Материалы</button>
      <button class="tab-btn" onclick="switchWsTab('members', this)">👥 Участники</button>
      <button class="tab-btn" id="ws-tab-analytics" onclick="switchWsTab('analytics', this)">📊 Статистика</button>
      <button class="tab-btn" id="ws-tab-admin" onclick="switchWsTab('admin', this)">⚙️ Управление</button>
    </div>

    <div id="ws-projects"></div>
    <div id="ws-board" class="hidden"></div>
    <div id="ws-calendar" class="hidden"></div>
    <div id="ws-activity" class="hidden"></div>
    <div id="ws-chat" class="hidden"></div>
    <div id="ws-leaderboard" class="hidden"></div>
    <div id="ws-files" class="hidden"></div>
    <div id="ws-members" class="hidden"></div>
    <div id="ws-analytics" class="hidden"></div>
    <div id="ws-admin" class="hidden"></div>
  </section>

  <!-- ЛИЧНЫЕ СООБЩЕНИЯ -->
  <section id="view-messages" class="hidden">
    <div class="card">
      <div class="row"><div><h2 style="margin:0 0 5px">✉️ Личные сообщения</h2><div class="muted">Переписка с участниками общих команд и пользователями, открывшими профиль для каталога специалистов.</div></div><button class="btn-sm" onclick="renderDmInbox()">↻ Обновить</button></div>
    </div>
    <div id="dm-root"></div>
  </section>

  <!-- КАТАЛОГ СПЕЦИАЛИСТОВ -->
  <section id="view-specialists" class="hidden">
    <div class="card">
      <div class="row"><div><h2 style="margin:0 0 5px">🧩 Каталог специалистов</h2><div class="muted">Находи переводчиков, клиннеров, тайперов и других участников TEAM HUB.</div></div><button class="btn-sm" onclick="openProfileModal()">Настроить видимость</button></div>
      <div class="grid-2" style="margin-top:14px;">
        <input id="specialist-search" placeholder="Имя, логин или описание…" oninput="searchSpecialists()">
        <select id="specialist-position" onchange="searchSpecialists()"><option value="">Все специализации</option><option>Переводчик</option><option>Клиннер</option><option>Тайпер</option><option>Редактор</option><option>Корректор</option><option>Универсал</option></select>
      </div>
      <div class="muted" style="margin-top:9px;font-size:12px;">В каталоге отображаются только пользователи, которые сами включили публичную видимость профиля.</div>
    </div>
    <div id="specialist-results" class="grid-2"></div>
  </section>

  <!-- 4. СИСТЕМНАЯ ПАНЕЛЬ ПЛАТФОРМЫ -->
  <section id="view-platform" class="hidden">
    <div class="card">
      <h2 style="margin:0 0 6px;">🛡 Системная панель платформы</h2>
      <p class="muted" style="margin:0;">Глобальный мониторинг всех команд и пользователей TEAM HUB.</p>
      <div id="plat-stats" class="grid-4" style="margin-top:14px;"></div>
    </div>
    <div class="grid-2">
      <div class="card"><h3>Все команды</h3><div id="plat-teams"></div></div>
      <div class="card"><h3>Пользователи</h3><div id="plat-users"></div></div>
    </div>
  </section>
</div>

<!-- НИЖНЯЯ НАВИГАЦИЯ -->
<nav id="bottom-nav" class="bottom-nav hidden">
  <button class="nav-item active" id="nav-cabinet" onclick="showMainView('cabinet')"><span>👤</span><span>Кабинет</span></button>
  <button class="nav-item" id="nav-teams" onclick="showMainView('teams')"><span>🌐</span><span>Команды</span></button>
  <button class="nav-item" id="nav-messages" onclick="showMainView('messages')"><span>✉️</span><span>Сообщения</span></button>
  <button class="nav-item" id="nav-specialists" onclick="showMainView('specialists')"><span>🧩</span><span>Специалисты</span></button>
  <button class="nav-item hidden" id="nav-workspace" onclick="showMainView('workspace')"><span>🚀</span><span>Пространство</span></button>
  <button class="nav-item hidden" id="nav-platform" onclick="showMainView('platform')"><span>🛡</span><span>Платформа</span></button>
</nav>

<!-- МОДАЛЬНОЕ ОКНО -->
<div id="modal-bg" class="modal-bg" onclick="if(event.target===this) closeModal()">
  <div class="modal" id="modal-body"></div>
</div>

<script>
let STATE = { user: null, csrf: "", teams: [], my_tasks: [], my_projects: [], done_history: [], positions: [], stages: [], statuses: [], chapter_statuses: [] };
let WS = { teamId: null, team: null, members: [], projects: [], selectedProject: null, chapters: [], selectedChapter: null };
let DM = { userId: null, userName: "", inbox: [] };
let LIVE_POLL = null;
let LIVE_MODE = "";

const tgApp = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tgApp) { tgApp.ready(); tgApp.expand(); }

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(window._tTimer);
  window._tTimer = setTimeout(() => el.style.display = "none", 3200);
}

function stopLivePolling() {
  if (LIVE_POLL) clearInterval(LIVE_POLL);
  LIVE_POLL = null; LIVE_MODE = "";
}

function startLivePolling(mode) {
  stopLivePolling(); LIVE_MODE = mode;
  LIVE_POLL = setInterval(() => {
    if (document.hidden) return;
    if (LIVE_MODE === "team-chat") refreshTeamChat();
    if (LIVE_MODE === "dm") refreshDmConversation();
  }, 7000);
}

async function api(url, opts = {}) {
  const headers = opts.headers || {};
  if (STATE.csrf && opts.method && opts.method !== "GET") headers["X-CSRF-Token"] = STATE.csrf;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.json);
  }
  const res = await fetch(url, { ...opts, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "Ошибка запроса");
  return data;
}

function fmtDate(ts) {
  if (!ts) return "";
  return new Date(ts * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}
function fmtSize(b) {
  if (b < 1024) return b + " Б";
  if (b < 1024 * 1024) return (b / 1024).toFixed(1) + " КБ";
  return (b / 1024 / 1024).toFixed(2) + " МБ";
}
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function openModal(html) {
  document.getElementById("modal-body").innerHTML = html;
  document.getElementById("modal-bg").classList.add("open");
}
function closeModal() { document.getElementById("modal-bg").classList.remove("open"); }

function switchAuthTab(tab) {
  document.getElementById("tab-login").classList.toggle("active", tab === "login");
  document.getElementById("tab-reg").classList.toggle("active", tab === "reg");
  document.getElementById("form-login").classList.toggle("hidden", tab !== "login");
  document.getElementById("form-reg").classList.toggle("hidden", tab !== "reg");
}

async function submitLogin(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    await api("/api/auth/login", { method: "POST", json: Object.fromEntries(f) });
    await boot();
  } catch (err) { toast(err.message); }
}

async function submitRegister(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    await api("/api/auth/register", { method: "POST", json: Object.fromEntries(f) });
    toast("Аккаунт создан!");
    await boot();
  } catch (err) { toast(err.message); }
}

async function loginTelegram() {
  if (!tgApp || !tgApp.initData) return toast("Откройте приложение внутри Telegram.");
  try {
    await api("/api/auth/telegram", { method: "POST", json: { initData: tgApp.initData } });
    await boot();
  } catch (err) { toast(err.message); }
}

async function logout() {
  await api("/api/auth/logout", { method: "POST" });
  STATE.user = null;
  WS.teamId = null;
  await boot();
}

async function boot() {
  const me = await api("/api/me");
  if (!me.user) {
    document.getElementById("auth-screen").classList.remove("hidden");
    document.getElementById("app-screen").classList.add("hidden");
    document.getElementById("bottom-nav").classList.add("hidden");
    document.getElementById("top-actions").innerHTML = "";
    if (tgApp && tgApp.initData) document.getElementById("tg-login-box").classList.remove("hidden");
    return;
  }
  STATE = me;
  document.documentElement.setAttribute("data-theme", me.user.theme || "cyber");
  document.getElementById("auth-screen").classList.add("hidden");
  document.getElementById("app-screen").classList.remove("hidden");
  document.getElementById("bottom-nav").classList.remove("hidden");
  const miniMode = document.body.dataset.appMode === "mini";
  document.getElementById("nav-platform").classList.toggle("hidden", miniMode || !me.platform_admin);
  const adminTab = document.getElementById("ws-tab-admin");
  if (adminTab) adminTab.classList.toggle("hidden", miniMode);
  document.getElementById("top-actions").innerHTML = `
    ${miniMode ? `<button class="btn-sm" onclick="openFullVersion()">Полная версия ↗</button>` : ``}
    <button class="btn-sm" onclick="showMainView('cabinet'); setCabSub('notes')">🔔 ${me.unread_notes || 0}</button>
    ${me.bootstrap_available ? `<button class="btn-sm" onclick="openPlatformBootstrapModal()">🛡 Активировать админа</button>` : ""}
    <button class="btn-sm" onclick="logout()">Выйти</button>
  `;
  renderCabinet();
  if (!WS.teamId) {
    showMainView(me.teams.length ? "cabinet" : "teams");
  }
}

function openFullVersion() {
  const url = window.location.origin + "/";
  if (tgApp && typeof tgApp.openLink === "function") tgApp.openLink(url);
  else window.location.href = url;
}

function showMainView(name) {
  if (document.body.dataset.appMode === "mini" && name === "platform") name = "cabinet";
  ["cabinet", "teams", "messages", "specialists", "workspace", "platform"].forEach(v => {
    document.getElementById("view-" + v).classList.toggle("hidden", v !== name);
    const nav = document.getElementById("nav-" + v);
    if (nav) nav.classList.toggle("active", v === name);
  });
  if (name === "teams") { renderMyTeams(); searchTeams(); }
  if (name === "specialists") { stopLivePolling(); searchSpecialists(); }
  if (name === "messages") { stopLivePolling(); startLivePolling("dm"); renderDmInbox(); }
  else if (name !== "workspace") stopLivePolling();
  if (name === "platform") loadPlatform();
}

function setCabSub(sub, btn) {
  if (btn) {
    btn.parentElement.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
  }
  ["tasks", "projects", "history", "notes"].forEach(s => {
    document.getElementById("cab-" + s).classList.toggle("hidden", s !== sub);
  });
  if (sub === "notes") loadNotifications();
}

function renderCabinet() {
  const u = STATE.user;
  const firstName = String(u.name || "").trim().split(/\s+/)[0] || "снова";
  const hour = new Date().getHours();
  const greeting = hour < 6 ? "Не спится," : hour < 12 ? "Доброе утро," : hour < 18 ? "Хорошего дня," : "Добрый вечер,";
  const heroGreeting = document.getElementById("hero-greeting");
  if (heroGreeting) heroGreeting.textContent = `${greeting} ${firstName}.`;
  const heroTeams = document.getElementById("hero-team-count");
  if (heroTeams) heroTeams.textContent = STATE.teams.length;
  const heroTasks = document.getElementById("hero-task-count");
  if (heroTasks) heroTasks.textContent = STATE.my_tasks.filter(t => t.status !== "Готово").length;
  document.getElementById("cab-name").textContent = u.name + (u.username ? ` (@${u.username})` : "");
  document.getElementById("cab-sub").textContent = u.bio || "Участник переводческих команд TEAM HUB";
  const active = STATE.my_tasks.filter(t => t.status !== "Готово");
  const overdue = active.filter(t => t.overdue);
  document.getElementById("st-teams").textContent = STATE.teams.length;
  document.getElementById("st-active").textContent = active.length;
  document.getElementById("st-overdue").textContent = overdue.length;
  document.getElementById("st-done").textContent = STATE.done_history.length;
  document.getElementById("badge-notes").textContent = STATE.unread_notes ? `(${STATE.unread_notes})` : "";

  const tBox = document.getElementById("cab-tasks");
  if (!STATE.my_tasks.length) {
    tBox.innerHTML = `<div class="card muted">У вас пока нет назначенных задач.</div>`;
  } else {
    tBox.innerHTML = STATE.my_tasks.map(t => `
      <div class="card">
        <div class="row">
          <div>
            <span class="pill accent">${esc(t.team_name)}</span>
            <span class="pill">${esc(t.stage)}</span>
            ${t.overdue ? '<span class="pill danger">Просрочено</span>' : (t.due_soon ? '<span class="pill warn">Скоро дедлайн</span>' : '')}
            <h4 style="margin:8px 0 4px;">${esc(t.project_title)} — Глава ${esc(t.chapter_number)}</h4>
            <div class="muted">${esc(t.details || "Без описания")} ${t.due ? "• Дедлайн: " + esc(t.due) : ""}</div>
          </div>
          <select onchange="quickTaskStatus(${t.id}, this.value)">
            ${STATE.statuses.map(s => `<option value="${s}" ${s === t.status ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
      </div>
    `).join("");
  }

  document.getElementById("cab-projects").innerHTML = STATE.my_projects.length
    ? `<div class="grid-2">${STATE.my_projects.map(p => `
        <div class="card" onclick="openWorkspace(${p.team_id})" style="cursor:pointer;">
          <span class="pill accent">${esc(p.team_name)}</span>
          <span class="pill">${esc(p.section)}</span>
          <h4 style="margin:8px 0 4px;">${esc(p.title)}</h4>
          <div class="muted">${esc(p.description || "Открыть рабочее пространство команды →")}</div>
        </div>`).join("")}</div>`
    : `<div class="card muted">Нет активных проектов.</div>`;

  document.getElementById("cab-history").innerHTML = STATE.done_history.length
    ? STATE.done_history.map(h => `
        <div class="card row">
          <div><b>${esc(h.stage)}</b> • ${esc(h.project_title)}, гл. ${esc(h.chapter_number)} <span class="muted">(${esc(h.team_name)})</span></div>
          <span class="pill ok">Готово • ${fmtDate(h.updated)}</span>
        </div>`).join("")
    : `<div class="card muted">История выполненных задач пока пуста.</div>`;
}

async function quickTaskStatus(tid, status) {
  try {
    await api(`/api/tasks/${tid}`, { method: "PATCH", json: { status } });
    toast("Статус обновлён");
    await boot();
  } catch (err) { toast(err.message); }
}

async function loadNotifications() {
  const list = await api("/api/notifications");
  const box = document.getElementById("cab-notes");
  box.innerHTML = `<div class="row" style="margin-bottom:10px;"><span class="muted">Последние оповещения</span><button class="btn-sm" onclick="markNotesRead()">Отметить прочитанными</button></div>` +
    (list.length ? list.map(n => `
      <div class="card row" style="${n.read ? 'opacity:.7' : 'border-color:var(--accent)'}">
        <div>${esc(n.msg)}</div>
        <span class="muted">${fmtDate(n.created)}</span>
      </div>`).join("") : `<div class="card muted">Уведомлений нет.</div>`);
}

async function markNotesRead() {
  await api("/api/notifications/read", { method: "POST" });
  await boot();
  await loadNotifications();
}

function openProfileModal() {
  const u = STATE.user;
  openModal(`
    <h3>⚙️ Настройки аккаунта</h3>
    <form class="stack" onsubmit="saveProfile(event)">
      <label class="muted">Отображаемое имя</label>
      <input name="name" value="${esc(u.name)}" required>
      <label class="muted">О себе / специализация</label>
      <textarea name="bio" rows="2">${esc(u.bio)}</textarea>
      <label class="muted">Заголовок профиля</label>
      <input name="profile_title" maxlength="60" placeholder="Например: Переводчик / редактор" value="${esc(u.profile_title || "")}">
      <label class="muted">Специализации</label>
      <div class="grid-2">${STATE.positions.map(pos => `<label class="specialist-check"><input type="checkbox" name="profile_positions" value="${esc(pos)}" ${(u.profile_positions || []).includes(pos) ? "checked" : ""}> ${esc(pos)}</label>`).join("")}</div>
      <label class="specialist-visibility"><input type="checkbox" name="profile_discoverable" ${u.profile_discoverable ? "checked" : ""}> Показывать мой профиль в каталоге специалистов</label>
      <div class="muted" style="font-size:12px;">При включении будут видны имя, логин, описание, заголовок, статус и выбранные специализации. Telegram ID, почта и команды не публикуются.</div>
      <label class="muted">Статус</label>
      <select name="profile_status">${["На связи","Занят","Не беспокоить","В отпуске"].map(x=>`<option ${u.profile_status===x?'selected':''}>${x}</option>`).join("")}</select>
      <label class="muted">Акцент профиля</label>
      <input name="profile_color" type="color" value="${esc(u.profile_color || "#8b5cf6")}" style="height:42px;padding:4px;">
      <label class="muted">Тема оформления</label>
      <select name="theme">
        <option value="light" ${u.theme==='light'?'selected':''}>Light — светлая</option>
        <option value="dark" ${u.theme==='dark'?'selected':''}>Dark — тёмная</option>
        <option value="rgb" ${u.theme==='rgb'?'selected':''}>RGB — неоновая</option>
        <option value="cyber" ${u.theme==='cyber'?'selected':''}>Cyber Purple</option>
        <option value="emerald" ${u.theme==='emerald'?'selected':''}>Emerald Matrix</option>
        <option value="crimson" ${u.theme==='crimson'?'selected':''}>Crimson Manga</option>
        <option value="amber" ${u.theme==='amber'?'selected':''}>Amber Gold</option>
      </select>
      <div class="stat-box stack" style="gap:8px;">
        <div><b>Telegram</b><div class="muted">${u.telegram_linked ? "Аккаунт привязан — доступны Telegram-уведомления." : "Привяжите Telegram, чтобы получать уведомления и использовать Mini App с этим аккаунтом."}</div></div>
        ${u.telegram_linked ? `<button type="button" class="btn-sm" onclick="unlinkTelegramAccount()">Отвязать Telegram</button>` : (tgApp && tgApp.initData ? `<button type="button" class="btn-sm btn-primary" onclick="linkTelegramAccount()">Привязать этот Telegram</button>` : `<span class="muted">Для привязки откройте настройки из Telegram Mini App.</span>`)}
      </div>
      <label><input type="checkbox" name="tg_notify" ${u.tg_notify ? "checked" : ""} ${u.telegram_linked ? "" : "disabled"}> Получать уведомления в Telegram</label>
      ${u.has_password ? `<input name="current_password" type="password" autocomplete="current-password" placeholder="Текущий пароль для подтверждения">` : `<div class="muted">У аккаунта пока нет пароля: можно задать его прямо сейчас.</div>`}
      <input name="password" type="password" autocomplete="new-password" placeholder="Новый пароль (8–128 символов)">
      <div class="row">
        <button type="button" onclick="closeModal()">Отмена</button>
        <button type="submit" class="btn-primary">Сохранить</button>
      </div>
    </form>
  `);
}

async function linkTelegramAccount() {
  if (!tgApp || !tgApp.initData) { toast("Откройте TEAM HUB из Telegram Mini App"); return; }
  try {
    await api("/api/me/telegram/link", { method: "POST", json: { initData: tgApp.initData } });
    toast("Telegram привязан к аккаунту");
    await boot(); openProfileModal();
  } catch (err) { toast(err.message); }
}

async function unlinkTelegramAccount() {
  if (!confirm("Отвязать Telegram от аккаунта?")) return;
  try {
    await api("/api/me/telegram/link", { method: "DELETE" });
    toast("Telegram отвязан");
    await boot(); openProfileModal();
  } catch (err) { toast(err.message); }
}

async function saveProfile(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  const payload = {
    name: f.get("name"),
    bio: f.get("bio"),
    profile_title: f.get("profile_title"),
    profile_status: f.get("profile_status"),
    profile_color: f.get("profile_color"),
    profile_discoverable: !!f.get("profile_discoverable"),
    profile_positions: f.getAll("profile_positions"),
    theme: f.get("theme"),
    tg_notify: !!f.get("tg_notify"),
  };
  if (f.get("password")) {
    payload.password = f.get("password");
    if (f.get("current_password")) payload.current_password = f.get("current_password");
  }
  try {
    await api("/api/me", { method: "PATCH", json: payload });
    closeModal();
    toast("Настройки сохранены");
    await boot();
  } catch (err) { toast(err.message); }
}

function renderMyTeams() {
  const box = document.getElementById("my-teams-list");
  if (!STATE.teams.length) {
    box.innerHTML = `<div class="card muted">Вы ещё не состоите ни в одной команде. Создайте свою или подайте заявку!</div>`;
    return;
  }
  box.innerHTML = STATE.teams.map((t, i) => `
    <article class="card team-tile">
      <div class="team-tile-head">
        <div class="team-glyph">${esc(String(t.name || "TH").slice(0,2).toUpperCase())}</div>
        <div class="team-overline">МОЯ КОМАНДА <span>№ ${String(i+1).padStart(2,"0")}</span></div>
        <span class="pill accent">${esc(t.role)} · ${esc(t.position)}</span>
      </div>
      <h3>${esc(t.name)}</h3>
      <p class="muted">${esc(t.description || "Рабочее пространство команды")}</p>
      <div class="team-tile-foot">
        <span class="team-member-count"><i></i> ${t.members_count} участников</span>
        <button class="btn-primary btn-sm" onclick="openWorkspace(${t.id})">Открыть пространство <span>↗</span></button>
      </div>
    </article>
  `).join("");
}

async function searchTeams() {
  const q = document.getElementById("team-search-input").value;
  const list = await api("/api/teams/search?q=" + encodeURIComponent(q));
  const box = document.getElementById("public-teams-list");
  box.innerHTML = list.length ? list.map(t => `
    <article class="card team-tile catalog-tile">
      <div class="team-tile-head">
        <div class="team-glyph">${esc(String(t.name || "TH").slice(0,2).toUpperCase())}</div>
        <div class="team-overline">ОТКРЫТАЯ КОМАНДА</div>
        <span class="team-index">TH / ${String(t.id).padStart(3,"0")}</span>
      </div>
      <h4>${esc(t.name)}</h4>
      <p class="muted">${esc(t.description || "Команда ищет единомышленников")}</p>
      <div class="team-tile-foot">
        <span class="team-member-count"><i></i> ${t.members} участников · ${t.projects} проектов</span>
        ${t.is_member ? `<button class="btn-primary btn-sm" onclick="openWorkspace(${t.id})">Открыть <span>↗</span></button>` :
          t.is_pending ? `<span class="pill warn">Заявка на рассмотрении</span>` :
          `<button class="btn-primary btn-sm" onclick="applyToTeam(${t.id}, '${esc(t.name)}')">Подать заявку <span>↗</span></button>`}
      </div>
    </article>
  `).join("") : `<div class="card muted">Открытые команды не найдены.</div>`;
  renderTeamLeaderboard();
}

async function renderTeamLeaderboard() {
  const box=document.getElementById("team-leaderboard");
  if(!box) return;
  try {
    const rows=await api("/api/teams/leaderboard");
    box.innerHTML=rows.length?rows.slice(0,10).map(t=>`<article class="leader-row"><div class="leader-rank ${t.rank<=3?'top':''}">${t.rank<=3?['🥇','🥈','🥉'][t.rank-1]:t.rank}</div><div class="leader-avatar" style="--member-accent:${esc(t.accent)}">${esc(t.name.slice(0,1).toUpperCase())}</div><div class="leader-info"><b>${esc(t.name)}</b><div class="muted">${t.members} участников · ${t.projects} проектов · ${t.completed} задач выполнено</div></div><div class="leader-stats"><b>${t.score} XP</b></div></article>`).join(""):`<div class="card muted">Пока нет открытых команд.</div>`;
  } catch(e) { box.innerHTML=`<div class="card muted">Рейтинг пока недоступен.</div>`; }
}

async function applyToTeam(tid, name) {
  openModal(`
    <h3>Заявка в команду «${esc(name)}»</h3>
    <form class="stack" onsubmit="submitJoin(event, ${tid})">
      <textarea name="message" rows="3" placeholder="Напишите пару слов о вашем опыте (перевод, клин, тайп...)"></textarea>
      <div class="row">
        <button type="button" onclick="closeModal()">Отмена</button>
        <button type="submit" class="btn-primary">Отправить заявку</button>
      </div>
    </form>
  `);
}

async function submitJoin(e, tid) {
  e.preventDefault();
  const msg = new FormData(e.target).get("message");
  try {
    await api(`/api/teams/${tid}/join`, { method: "POST", json: { message: msg } });
    closeModal();
    toast("Заявка отправлена администрации команды!");
    searchTeams();
  } catch (err) { toast(err.message); }
}

function openCreateTeamModal() {
  openModal(`
    <h3>🚀 Создать новую команду</h3>
    <form class="stack" onsubmit="submitCreateTeam(event)">
      <input name="name" placeholder="Название команды (например, Игрушечный кролик)" required>
      <textarea name="description" rows="2" placeholder="Описание команды и тайтлов"></textarea>
      <label class="muted">Акцентный цвет команды</label>
      <select name="accent">
        <option value="#7c3aed">Фиолетовый неон</option>
        <option value="#06b6d4">Кибер-циан</option>
        <option value="#10b981">Изумрудный</option>
        <option value="#f43f5e">Малиновый</option>
        <option value="#f59e0b">Янтарный</option>
      </select>
      <label><input type="checkbox" name="is_public" checked> Показывать в общем поиске команд</label>
      <div class="row">
        <button type="button" onclick="closeModal()">Отмена</button>
        <button type="submit" class="btn-primary">Создать</button>
      </div>
    </form>
  `);
}

async function submitCreateTeam(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    const res = await api("/api/teams", {
      method: "POST",
      json: { name: f.get("name"), description: f.get("description"), accent: f.get("accent"), is_public: !!f.get("is_public") }
    });
    closeModal();
    toast("Команда создана!");
    await boot();
    await openWorkspace(res.id);
  } catch (err) { toast(err.message); }
}

function openInviteAcceptModal() {
  openModal(`
    <h3>🔗 Вступление по приглашению</h3>
    <form class="stack" onsubmit="submitInviteCode(event)">
      <input name="token" placeholder="Вставьте токен приглашения" required>
      <div class="row">
        <button type="button" onclick="closeModal()">Отмена</button>
        <button type="submit" class="btn-primary">Вступить</button>
      </div>
    </form>
  `);
}

async function submitInviteCode(e) {
  e.preventDefault();
  const token = new FormData(e.target).get("token").trim();
  try {
    const res = await api(`/api/invites/${encodeURIComponent(token)}/accept`, { method: "POST" });
    closeModal();
    toast("Заявка отправлена. Доступ появится после одобрения команды.");
    await boot();
  } catch (err) { toast(err.message); }
}

// ---------- РАБОЧЕЕ ПРОСТРАНСТВО КОМАНДЫ ----------
async function openWorkspace(tid) {
  WS.teamId = tid;
  WS.selectedProject = null;
  WS.selectedChapter = null;
  WS.team = await api(`/api/teams/${tid}`);
  WS.members = await api(`/api/teams/${tid}/members`);
  WS.projects = await api(`/api/teams/${tid}/projects`);

  document.getElementById("nav-workspace").classList.remove("hidden");
  document.getElementById("ws-title").textContent = WS.team.name;
  document.getElementById("ws-desc").textContent = WS.team.description || "Изолированное рабочее пространство команды";
  document.getElementById("ws-role-pill").textContent = WS.team.my_role;
  document.getElementById("ws-pos-pill").textContent = WS.team.my_position;

  const isMgr = ["manager", "admin", "owner"].includes(WS.team.my_role);
  document.getElementById("ws-tab-admin").classList.toggle("hidden", !isMgr);

  showMainView("workspace");
  switchWsTab("projects", document.querySelector("#ws-tabs .tab-btn"));
}

function switchWsTab(tab, btn) {
  stopLivePolling();
  if (tab === "chat") startLivePolling("team-chat");
  if (btn) {
    document.querySelectorAll("#ws-tabs .tab-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
  }
  ["projects", "board", "calendar", "activity", "chat", "leaderboard", "files", "members", "analytics", "admin"].forEach(t => {
    document.getElementById("ws-" + t).classList.toggle("hidden", t !== tab);
  });
  if (tab === "projects") renderWsProjects();
  if (tab === "board") renderWsBoard();
  if (tab === "calendar") renderWsCalendar();
  if (tab === "activity") renderWsActivity();
  if (tab === "chat") renderWsChat();
  if (tab === "leaderboard") renderWsLeaderboard();
  if (tab === "files") renderWsFiles();
  if (tab === "members") renderWsMembers();
  if (tab === "analytics") renderWsAnalytics();
  if (tab === "admin") renderWsAdmin();
}

function isWsManager() {
  return WS.team && ["manager", "admin", "owner"].includes(WS.team.my_role);
}

async function renderWsProjects() {
  const box = document.getElementById("ws-projects");
  if (WS.selectedChapter) {
    return renderChapterDetail(WS.selectedChapter);
  }
  if (WS.selectedProject) {
    const p = WS.projects.find(x => x.id === WS.selectedProject);
    const chapters = await api(`/api/projects/${p.id}/chapters`);
    WS.chapters = chapters;
    box.innerHTML = `
      <div class="card">
        <div class="row">
          <button class="btn-sm" onclick="WS.selectedProject=null; renderWsProjects()">← Все проекты</button>
          ${isWsManager() ? `<button class="btn-primary btn-sm" onclick="openAddChapterModal(${p.id})">+ Добавить главу</button>` : ""}
        </div>
        <h3 style="margin:10px 0 4px;">${esc(p.title)} <span class="pill">${esc(p.section)}</span></h3>
        <div class="muted">${esc(p.description || "")}</div>
      </div>
      ${chapters.length ? chapters.map(c => {
        const pct = c.tasks ? Math.round((c.done / c.tasks) * 100) : 0;
        return `
          <div class="card" onclick="WS.selectedChapter=${c.id}; renderWsProjects()" style="cursor:pointer;">
            <div class="row">
              <div>
                <b>Глава ${esc(c.number)}</b> ${c.title ? "— " + esc(c.title) : ""}
                <div class="muted" style="margin-top:4px;">
                  Статус: <b>${esc(c.status)}</b>
                  ${c.lead_name ? `• Ответственный: ${esc(c.lead_name)}` : ""}
                  ${c.due ? `• Дедлайн: ${esc(c.due)}` : ""}
                </div>
              </div>
              <div class="row">
                ${c.overdue ? '<span class="pill danger">Просрочена</span>' : ''}
                <span class="pill ok">${c.done}/${c.tasks} этапов (${pct}%)</span>
              </div>
            </div>
            <div class="progress"><div style="width:${pct}%"></div></div>
          </div>`;
      }).join("") : `<div class="card muted">В проекте пока нет глав.</div>`}
    `;
    return;
  }

  WS.projects = await api(`/api/teams/${WS.teamId}/projects`);
  const sections = [...new Set(WS.projects.map(p => p.section))];
  box.innerHTML = `
    <div class="row" style="margin-bottom:12px;">
      <span class="muted">Всего проектов: ${WS.projects.length}</span>
      ${isWsManager() ? `<button class="btn-primary btn-sm" onclick="openAddProjectModal()">+ Новый проект</button>` : ""}
    </div>
    ${!WS.projects.length ? `<div class="card muted">Проектов пока нет. Создайте первый тайтл!</div>` :
      sections.map(sec => `
        <h4 style="margin:12px 0 8px; color:var(--muted);">📂 Раздел: ${esc(sec)}</h4>
        <div class="grid-2">
          ${WS.projects.filter(p => p.section === sec).map(p => {
            const pct = p.tasks ? Math.round((p.done / p.tasks) * 100) : 0;
            return `
              <div class="card project-tile" onclick="WS.selectedProject=${p.id}; renderWsProjects()" style="cursor:pointer;">
                <div class="row">
                  <h4 style="margin:0;">${esc(p.title)}</h4>
                  <span class="pill">${esc(p.status)}</span>
                </div>
                <p class="muted">${esc(p.description || "Нажмите, чтобы открыть главы")}</p>
                <div class="row muted">
                  <span>Глав: ${p.done_chapters}/${p.chapters}</span>
                  <span>Задач: ${p.done}/${p.tasks} (${pct}%)</span>
                </div>
                <div class="progress"><div style="width:${pct}%"></div></div>
              </div>`;
          }).join("")}
        </div>
      `).join("")}
  `;
}

async function renderChapterDetail(cid) {
  const box = document.getElementById("ws-projects");
  const c = WS.chapters.find(x => x.id === cid);
  const [tasks, files] = await Promise.all([
    api(`/api/teams/${WS.teamId}/tasks?chapter_id=${cid}`),
    api(`/api/teams/${WS.teamId}/files?chapter_id=${cid}`)
  ]);
  box.innerHTML = `
    <div class="card">
      <div class="row">
        <button class="btn-sm" onclick="WS.selectedChapter=null; renderWsProjects()">← К списку глав</button>
        ${isWsManager() ? `
          <div class="row">
            <select onchange="updateChapterMeta(${cid}, {status: this.value})">
              ${STATE.chapter_statuses.map(s => `<option value="${s}" ${s===c.status?'selected':''}>${s}</option>`).join("")}
            </select>
            <button class="btn-primary btn-sm" onclick="openAddTaskModal(${cid})">+ Задача</button>
          </div>` : `<span class="pill accent">${esc(c.status)}</span>`}
      </div>
      <h3 style="margin:10px 0 4px;">Глава ${esc(c.number)} ${c.title ? "— " + esc(c.title) : ""}</h3>
      <div class="muted">${c.lead_name ? "Ответственный: " + esc(c.lead_name) : ""} ${c.due ? "• Дедлайн: " + esc(c.due) : ""}</div>
    </div>

    <h4>📋 Этапы и задачи главы</h4>
    ${tasks.length ? tasks.map(t => `
      <div class="card">
        <div class="row">
          <div>
            <span class="pill accent">${esc(t.stage)}</span>
            <b>${esc(t.assignee_name || "Не назначен")}</b>
            ${t.overdue ? '<span class="pill danger">Просрочено</span>' : ''}
            <div class="muted" style="margin-top:4px;">${esc(t.details || "")} ${t.due ? "• Срок: " + esc(t.due) : ""}</div>
          </div>
          <div class="row">
            <button class="btn-sm" onclick="openTaskModal(${t.id})">💬 Детали</button>
            <select onchange="patchTask(${t.id}, {status: this.value})">
              ${STATE.statuses.map(s => `<option value="${s}" ${s===t.status?'selected':''}>${s}</option>`).join("")}
            </select>
          </div>
        </div>
      </div>`).join("") : `<div class="card muted">Задач по главе пока нет.</div>`}

    <h4>🗂 Файлы главы</h4>
    <div class="card">
      <form class="row" onsubmit="uploadChapterFile(event, ${cid})">
        <input type="file" name="file" required style="flex:1;">
        <button type="submit" class="btn-primary btn-sm">Загрузить</button>
      </form>
    </div>
    ${files.map(f => `
      <div class="card row">
        <div>
          <b>${esc(f.name)}</b> <span class="pill">v${f.version}</span>
          <div class="muted">${fmtSize(f.size)} • Загрузил: ${esc(f.uploader_name)}</div>
        </div>
        <a class="btn-sm" style="background:var(--bg-elev); border:1px solid var(--border); border-radius:8px;" href="/api/files/${f.id}/download">⬇ Скачать</a>
      </div>`).join("")}
  `;
}

async function updateChapterMeta(cid, payload) {
  try {
    await api(`/api/chapters/${cid}`, { method: "PATCH", json: payload });
    toast("Глава обновлена");
    WS.chapters = await api(`/api/projects/${WS.selectedProject}/chapters`);
    renderWsProjects();
  } catch (err) { toast(err.message); }
}

function openAddProjectModal() {
  openModal(`
    <h3>📚 Новый проект</h3>
    <form class="stack" onsubmit="submitAddProject(event)">
      <input name="title" placeholder="Название тайтла" required>
      <input name="section" placeholder="Раздел (например: Манхва, Маньхуа, Ваншоты)" value="Основные">
      <textarea name="description" rows="2" placeholder="Краткое описание"></textarea>
      <div class="row">
        <button type="button" onclick="closeModal()">Отмена</button>
        <button type="submit" class="btn-primary">Создать проект</button>
      </div>
    </form>
  `);
}

async function submitAddProject(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    await api(`/api/teams/${WS.teamId}/projects`, { method: "POST", json: Object.fromEntries(f) });
    closeModal();
    toast("Проект добавлен");
    renderWsProjects();
  } catch (err) { toast(err.message); }
}

function openAddChapterModal(pid) {
  openModal(`
    <h3>📄 Добавить главу</h3>
    <form class="stack" onsubmit="submitAddChapter(event, ${pid})">
      <input name="number" placeholder="Номер главы (например: 15 или 15.5)" required>
      <input name="title" placeholder="Название главы (необязательно)">
      <label class="muted">Ответственный за главу</label>
      <select name="lead_id">
        <option value="">— Не выбран —</option>
        ${WS.members.map(m => `<option value="${m.id}">${esc(m.name)} (${esc(m.position)})</option>`).join("")}
      </select>
      <label class="muted">Дедлайн главы</label>
      <input name="due" type="date">
      <label><input type="checkbox" name="auto_pipeline" checked> Автоматически создать задачи на все этапы (Перевод → Публикация)</label>
      <div class="row">
        <button type="button" onclick="closeModal()">Отмена</button>
        <button type="submit" class="btn-primary">Добавить</button>
      </div>
    </form>
  `);
}

async function submitAddChapter(e, pid) {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    await api(`/api/projects/${pid}/chapters`, {
      method: "POST",
      json: {
        number: f.get("number"),
        title: f.get("title"),
        lead_id: f.get("lead_id") || null,
        due: f.get("due"),
        auto_pipeline: !!f.get("auto_pipeline"),
      }
    });
    closeModal();
    toast("Глава создана");
    renderWsProjects();
  } catch (err) { toast(err.message); }
}

function openAddTaskModal(cid) {
  openModal(`
    <h3>📋 Новая задача</h3>
    <form class="stack" onsubmit="submitAddTask(event, ${cid})">
      <label class="muted">Этап работы</label>
      <select name="stage">${STATE.stages.map(s => `<option value="${s}">${s}</option>`).join("")}</select>
      <label class="muted">Конкретный исполнитель</label>
      <select name="assignee">
        <option value="">— Автоподбор по должности ниже —</option>
        ${WS.members.map(m => `<option value="${m.id}">${esc(m.name)} (${esc(m.position)})</option>`).join("")}
      </select>
      <label class="muted">Или назначить по должности (наименьшая загрузка)</label>
      <select name="by_position">
        <option value="">— Не выбирать —</option>
        ${STATE.positions.map(p => `<option value="${p}">${p}</option>`).join("")}
      </select>
      <input name="due" type="date">
      <textarea name="details" rows="2" placeholder="Комментарий / инструкция к задаче"></textarea>
      <div class="row">
        <button type="button" onclick="closeModal()">Отмена</button>
        <button type="submit" class="btn-primary">Создать задачу</button>
      </div>
    </form>
  `);
}

async function submitAddTask(e, cid) {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    await api(`/api/chapters/${cid}/tasks`, {
      method: "POST",
      json: {
        stage: f.get("stage"),
        assignee: f.get("assignee") ? Number(f.get("assignee")) : null,
        by_position: f.get("by_position"),
        due: f.get("due"),
        details: f.get("details"),
      }
    });
    closeModal();
    toast("Задача создана");
    renderWsProjects();
  } catch (err) { toast(err.message); }
}

async function patchTask(tid, payload) {
  try {
    await api(`/api/tasks/${tid}`, { method: "PATCH", json: payload });
    toast("Задача обновлена");
    if (!document.getElementById("ws-board").classList.contains("hidden")) renderWsBoard();
    else renderWsProjects();
  } catch (err) { toast(err.message); }
}

async function openTaskModal(tid) {
  const t = await api(`/api/tasks/${tid}`);
  openModal(`
    <div class="row">
      <span class="pill accent">${esc(t.stage)}</span>
      <span class="pill">${esc(t.project_title)} • Глава ${esc(t.chapter_number)}</span>
    </div>
    <h3 style="margin:10px 0 4px;">Исполнитель: ${esc(t.assignee_name || "Не назначен")}</h3>
    <p class="muted">${esc(t.details || "Без описания")} ${t.due ? "• Дедлайн: " + esc(t.due) : ""}</p>
    ${isWsManager() ? `
      <div class="card stack">
        <label class="muted">Сменить исполнителя</label>
        <select onchange="patchTask(${t.id}, {assignee: this.value ? Number(this.value) : null})">
          <option value="">— Не назначен —</option>
          ${WS.members.map(m => `<option value="${m.id}" ${m.id===t.assignee?'selected':''}>${esc(m.name)} (${esc(m.position)})</option>`).join("")}
        </select>
      </div>` : ""}
    <h4>💬 Комментарии (${t.comments.length})</h4>
    <div class="stack" style="margin-bottom:10px;">
      ${t.comments.map(c => `<div class="stat-box"><b>${esc(c.name)}</b> <span class="muted">${fmtDate(c.created)}</span><div>${esc(c.body)}</div></div>`).join("") || '<div class="muted">Комментариев пока нет.</div>'}
    </div>
    <form class="row" onsubmit="sendTaskComment(event, ${t.id})">
      <input name="body" placeholder="Написать комментарий..." required style="flex:1;">
      <button type="submit" class="btn-primary btn-sm">Отправить</button>
    </form>
    <h4 style="margin-top:14px;">📜 История изменений</h4>
    <div class="muted">${t.history.map(h => `<div>• ${esc(h.name || "Система")} ${esc(h.msg)} (${fmtDate(h.created)})</div>`).join("") || "Пусто"}</div>
  `);
}

async function sendTaskComment(e, tid) {
  e.preventDefault();
  const body = new FormData(e.target).get("body");
  try {
    await api(`/api/tasks/${tid}/comments`, { method: "POST", json: { body } });
    openTaskModal(tid);
  } catch (err) { toast(err.message); }
}

// ---------- КАНБАН-ДОСКА С DRAG & DROP ----------
async function renderWsBoard() {
  const cols = await api(`/api/teams/${WS.teamId}/board`);
  const box = document.getElementById("ws-board");
  box.innerHTML = `
    <div class="muted" style="margin-bottom:10px;">Перетаскивайте карточки между колонками или меняйте статус выпадающим списком.</div>
    <div class="kanban">
      ${STATE.statuses.map(st => `
        <div class="k-col" ondragover="event.preventDefault(); this.classList.add('drag-over')"
             ondragleave="this.classList.remove('drag-over')"
             ondrop="onDropCard(event, '${st}', this)">
          <div class="row" style="margin-bottom:10px;">
            <b>${st}</b>
            <span class="pill">${(cols[st] || []).length}</span>
          </div>
          ${(cols[st] || []).map(k => `
            <div class="k-card" draggable="true" ondragstart="event.dataTransfer.setData('text/plain', '${k.id}')">
              <div class="row">
                <span class="pill accent">${esc(k.stage)}</span>
                ${k.overdue ? '<span class="pill danger">!</span>' : ''}
              </div>
              <div style="font-weight:700; margin:6px 0 2px;">${esc(k.project_title)} • гл. ${esc(k.chapter_number)}</div>
              <div class="muted">👤 ${esc(k.assignee_name || "Свободна")}</div>
              ${k.due ? `<div class="muted">📅 ${esc(k.due)}</div>` : ""}
              <div class="row" style="margin-top:8px;">
                <button class="btn-sm" onclick="openTaskModal(${k.id})">💬</button>
                <select class="btn-sm" onchange="patchTask(${k.id}, {status: this.value})">
                  ${STATE.statuses.map(s => `<option value="${s}" ${s===k.status?'selected':''}>${s}</option>`).join("")}
                </select>
              </div>
            </div>
          `).join("")}
        </div>
      `).join("")}
    </div>
  `;
}

async function onDropCard(e, newStatus, colEl) {
  e.preventDefault();
  colEl.classList.remove("drag-over");
  const tid = e.dataTransfer.getData("text/plain");
  if (tid) await patchTask(Number(tid), { status: newStatus });
}

// ---------- КАЛЕНДАРЬ И ДЕДЛАЙНЫ ----------
async function renderWsCalendar() {
  const box = document.getElementById("ws-calendar");
  box.innerHTML = `<div class="card"><div class="row"><div><h3 style="margin:0 0 4px">Календарь команды</h3><div class="muted">Дедлайны задач и контрольные даты глав в одном месте.</div></div><span class="pill accent">LIVE DATA</span></div><div class="calendar-filters"><input id="cal-search" placeholder="Найти задачу, проект или исполнителя…" oninput="filterCalendar()"><select id="cal-status" onchange="filterCalendar()"><option value="">Все статусы</option>${STATE.statuses.map(x=>`<option>${esc(x)}</option>`).join("")}</select><select id="cal-range" onchange="filterCalendar()"><option value="all">Все даты</option><option value="7">Ближайшие 7 дней</option><option value="30">Ближайшие 30 дней</option><option value="overdue">Просроченные</option><option value="none">Без дедлайна</option></select></div></div><div id="calendar-results"><div class="card muted">Загружаем календарь…</div></div>`;
  try {
    const [tasks, chaptersByProject] = await Promise.all([
      api(`/api/teams/${WS.teamId}/tasks`),
      Promise.all(WS.projects.map(p => api(`/api/projects/${p.id}/chapters`).then(ch => ch.map(c => ({...c, project_title:p.title, project_id:p.id})))) )
    ]);
    WS.calendarItems = [
      ...tasks.map(t => ({kind:"task", id:t.id, title:`${t.project_title} • Глава ${t.chapter_number}`, subtitle:`${t.stage} · ${t.assignee_name || "Без исполнителя"}`, date:t.due || "", status:t.status, overdue:!!t.overdue, raw:t})),
      ...chaptersByProject.flat().filter(c=>c.due).map(c => ({kind:"chapter", id:c.id, title:`${c.project_title} • Глава ${c.number}`, subtitle:"Контрольная дата главы", date:c.due, status:c.status, overdue:c.due < new Date().toISOString().slice(0,10) && !["Готово","Опубликовано"].includes(c.status), raw:c}))
    ];
    filterCalendar();
  } catch(e) { box.innerHTML = `<div class="card muted">Не удалось загрузить календарь: ${esc(e.message)}</div>`; }
}

function filterCalendar() {
  const box = document.getElementById("calendar-results");
  if (!box || !WS.calendarItems) return;
  const query = (document.getElementById("cal-search")?.value || "").trim().toLowerCase();
  const status = document.getElementById("cal-status")?.value || "";
  const range = document.getElementById("cal-range")?.value || "all";
  const today = new Date(); today.setHours(0,0,0,0);
  const items = WS.calendarItems.filter(x => {
    const hay = `${x.title} ${x.subtitle}`.toLowerCase();
    if (query && !hay.includes(query)) return false;
    if (status && x.status !== status) return false;
    if (range === "none" && x.date) return false;
    if (range !== "all" && range !== "none") {
      if (!x.date) return false;
      const d = new Date(`${x.date}T00:00:00`);
      const diff = Math.round((d-today)/86400000);
      if (range === "overdue" ? !(diff < 0 && x.status !== "Готово") : !(diff >= 0 && diff <= Number(range))) return false;
    }
    return true;
  }).sort((a,b)=>(a.date||"9999").localeCompare(b.date||"9999"));
  if (!items.length) { box.innerHTML = `<div class="card empty-state"><div class="empty-icon">🗓</div><b>Ничего не найдено</b><div class="muted">Попробуйте изменить фильтры или добавить дедлайны задачам и главам.</div></div>`; return; }
  const groups = {};
  items.forEach(x => { const key=x.date || "Без дедлайна"; (groups[key] ||= []).push(x); });
  box.innerHTML = `<div class="calendar-summary"><div class="stat-box"><div class="muted">Всего событий</div><div class="stat-val">${items.length}</div></div><div class="stat-box"><div class="muted">Просрочено</div><div class="stat-val" style="color:var(--danger)">${items.filter(x=>x.overdue).length}</div></div><div class="stat-box"><div class="muted">Ближайшие 7 дней</div><div class="stat-val">${items.filter(x=>{if(!x.date)return false;let d=new Date(x.date+"T00:00:00");let n=new Date();n.setHours(0,0,0,0);let k=(d-n)/86400000;return k>=0&&k<=7}).length}</div></div></div>` + Object.entries(groups).map(([date,arr])=>`<section class="calendar-day"><div class="calendar-date"><span>${date === "Без дедлайна" ? "∞" : esc(date)}</span><span class="pill">${arr.length}</span></div><div class="calendar-events">${arr.map(x=>`<article class="calendar-event ${x.overdue?'is-overdue':''}"><span class="event-mark ${x.kind}"></span><div class="event-main"><b>${esc(x.title)}</b><div class="muted">${esc(x.subtitle)}</div></div><span class="pill ${x.overdue?'danger':x.status==='Готово'?'ok':'accent'}">${esc(x.status)}</span>${x.kind==='task'?`<button class="btn-sm" onclick="openTaskModal(${x.id})">Открыть</button>`:`<button class="btn-sm" onclick="WS.selectedProject=${x.raw.project_id}; WS.selectedChapter=${x.id}; switchWsTab('projects',document.querySelector('#ws-tabs .tab-btn'))">Открыть</button>`}</article>`).join("")}</div></section>`).join("");
}

// ---------- ЛЕНТА СОБЫТИЙ ----------
async function renderWsActivity() {
  const box = document.getElementById("ws-activity");
  box.innerHTML = `<div class="card"><div class="row"><div><h3 style="margin:0 0 4px">Журнал команды</h3><div class="muted">История изменений и действий участников.</div></div><button class="btn-sm" onclick="renderWsActivity()">↻ Обновить</button></div></div><div class="card muted">Загружаем события…</div>`;
  try {
    const feed = await api(`/api/teams/${WS.teamId}/activity`);
    box.innerHTML = `<div class="card"><div class="row"><div><h3 style="margin:0 0 4px">Журнал команды</h3><div class="muted">Последние действия в рабочем пространстве.</div></div><button class="btn-sm" onclick="renderWsActivity()">↻ Обновить</button></div></div>` + (feed.length ? `<div class="activity-stream">${feed.map((a,i)=>`<article class="activity-item"><div class="activity-dot">${i===0?'✦':'•'}</div><div class="activity-copy"><div><b>${esc(a.name || "Система")}</b> ${esc(a.msg)}</div><div class="muted">${fmtDate(a.created)}</div></div></article>`).join("")}</div>` : `<div class="card empty-state"><div class="empty-icon">⚡</div><b>Пока тихо</b><div class="muted">Когда участники начнут работать с проектами и задачами, здесь появится история.</div></div>`);
  } catch(e) { box.innerHTML = `<div class="card muted">Не удалось загрузить журнал: ${esc(e.message)}</div>`; }
}

// ---------- ЧАТ КОМАНДЫ ----------
async function renderWsChat() {
  const box = document.getElementById("ws-chat");
  box.innerHTML = `<div class="card chat-shell"><div class="row"><div><h3 style="margin:0 0 4px">💬 Чат команды</h3><div class="muted">Общие обсуждения, вопросы и координация работы.</div></div><button class="btn-sm" onclick="renderWsChat()">↻ Обновить</button></div><div class="muted" style="padding:22px;text-align:center">Загружаем сообщения…</div></div>`;
  try {
    const messages = await api(`/api/teams/${WS.teamId}/chat`);
    box.innerHTML = `<div class="card chat-shell"><div class="row"><div><h3 style="margin:0 0 4px">💬 Чат команды</h3><div class="muted">Сообщения видны только участникам этой команды.</div></div><button class="btn-sm" onclick="renderWsChat()">↻ Обновить</button></div><div class="chat-messages" id="chat-messages">${messages.length ? messages.map(renderChatMessage).join("") : `<div class="chat-empty"><div style="font-size:32px">✦</div><b>Здесь пока тихо</b><div class="muted">Начните обсуждение — первое сообщение за вами.</div></div>`}</div><form class="chat-compose" onsubmit="sendTeamMessage(event)"><textarea name="body" rows="2" maxlength="2000" placeholder="Напишите сообщение…" required></textarea><button class="btn-primary" type="submit">Отправить ↗</button></form><div class="muted chat-hint">Enter — новая строка · до 2000 символов</div></div>`;
    const stream = document.getElementById("chat-messages");
    if (stream) { stream.dataset.lastId = String(messages.length ? messages[messages.length - 1].id : 0); stream.scrollTop = stream.scrollHeight; }
  } catch (e) { box.innerHTML = `<div class="card">Не удалось открыть чат: ${esc(e.message)}</div>`; }
}

function renderChatMessage(m) {
  const mine = m.user_id === STATE.user.id;
  const color = /^#[0-9a-f]{6}$/i.test(m.profile_color || "") ? m.profile_color : "#8b5cf6";
  return `<article class="chat-message ${mine ? 'mine' : ''}"><div class="chat-avatar" style="--chat-accent:${color}">${esc((m.name || '?').slice(0,1).toUpperCase())}</div><div class="chat-bubble"><div class="chat-meta"><b>${esc(m.name)}</b>${m.profile_title ? `<span>${esc(m.profile_title)}</span>` : ''}<time>${fmtDate(m.created)}</time></div><div class="chat-body">${esc(m.body).replace(/\n/g, '<br>')}</div></div></article>`;
}

async function refreshTeamChat() {
  const stream = document.getElementById("chat-messages");
  if (!stream || !WS.teamId || document.getElementById("ws-chat").classList.contains("hidden")) return;
  try {
    const rows = await api(`/api/teams/${WS.teamId}/chat`);
    const last = rows.length ? rows[rows.length - 1].id : 0;
    if (String(last) === stream.dataset.lastId) return;
    const wasNearBottom = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 80;
    stream.innerHTML = rows.length ? rows.map(renderChatMessage).join("") : `<div class="chat-empty"><b>Здесь пока тихо</b></div>`;
    stream.dataset.lastId = String(last);
    if (wasNearBottom) stream.scrollTop = stream.scrollHeight;
  } catch (_) { /* временная сетевая ошибка не должна ломать открытый чат */ }
}

async function sendTeamMessage(e) {
  e.preventDefault();
  const form = e.target;
  const field = form.elements.body;
  const value = field.value.trim();
  if (!value) return;
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await api(`/api/teams/${WS.teamId}/chat`, { method: "POST", json: { body: value } });
    await renderWsChat();
    const next = document.querySelector('#ws-chat textarea[name="body"]');
    if (next) next.focus();
  } catch (err) { toast(err.message); button.disabled = false; }
}

// ---------- КАТАЛОГ СПЕЦИАЛИСТОВ ----------
let SPECIALIST_SEARCH_SEQ = 0;
async function searchSpecialists() {
  const box = document.getElementById("specialist-results");
  if (!box || document.getElementById("view-specialists").classList.contains("hidden")) return;
  const seq = ++SPECIALIST_SEARCH_SEQ;
  const query = (document.getElementById("specialist-search")?.value || "").trim();
  const position = document.getElementById("specialist-position")?.value || "";
  box.innerHTML = `<div class="card muted">Ищем специалистов…</div>`;
  try {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (position) params.set("position", position);
    const rows = await api(`/api/specialists?${params.toString()}`);
    if (seq !== SPECIALIST_SEARCH_SEQ) return;
    box.innerHTML = rows.length ? rows.map(u => {
      const accent = /^#[0-9a-f]{6}$/i.test(u.profile_color || "") ? u.profile_color : "#8b5cf6";
      const positions = (u.profile_positions || []).map(x => `<span class="pill accent">${esc(x)}</span>`).join("");
      const status = u.profile_status || "Статус не указан";
      return `<article class="card specialist-card"><div class="specialist-card-head"><div class="specialist-avatar" style="--specialist-accent:${accent}">${esc((u.name || "?").slice(0,1).toUpperCase())}</div><div style="min-width:0;flex:1"><b>${esc(u.name)}</b><div class="muted">${u.username ? "@" + esc(u.username) : "Пользователь TEAM HUB"}</div></div><span class="pill">${esc(status)}</span></div>${u.profile_title ? `<div><b>${esc(u.profile_title)}</b></div>` : ""}${u.bio ? `<div class="muted">${esc(u.bio)}</div>` : ""}<div class="specialist-tags">${positions || `<span class="muted">Специализации не указаны</span>`}</div><div class="row"><span class="muted" style="font-size:11px">Профиль открыт добровольно</span><button class="btn-primary btn-sm" onclick="contactSpecialist(${u.id},decodeURIComponent('${encodeURIComponent(u.name).replace(/'/g,"%27")}'))">Написать</button></div></article>`;
    }).join("") : `<div class="card empty-state"><div class="empty-icon">🧩</div><b>Пока никого не нашли</b><div class="muted">Попробуйте изменить запрос или специализацию. В каталог попадают только открытые профили.</div></div>`;
  } catch (err) {
    if (seq === SPECIALIST_SEARCH_SEQ) box.innerHTML = `<div class="card">Не удалось загрузить каталог: ${esc(err.message)}</div>`;
  }
}

function contactSpecialist(uid, name) {
  DM.userId = uid; DM.userName = name;
  showMainView("messages");
}

// ---------- ЛИЧНЫЕ СООБЩЕНИЯ ----------
async function renderDmInbox() {
  const root = document.getElementById("dm-root");
  root.innerHTML = `<div class="card muted">Загружаем переписки…</div>`;
  try {
    DM.inbox = await api("/api/messages");
    if (DM.userId && !DM.inbox.some(x => x.id === DM.userId)) { DM.userId = null; DM.userName = ""; }
    root.innerHTML = `<div class="dm-layout"><div class="card"><h3 style="margin-top:0">Контакты</h3><div class="dm-contacts">${DM.inbox.length ? DM.inbox.map(u => `<button class="dm-contact ${DM.userId===u.id?'active':''}" onclick="openDmConversation(${u.id},decodeURIComponent('${encodeURIComponent(u.name).replace(/'/g,"%27")}'))"><span class="dm-avatar" style="--dm-accent:${esc(u.profile_color||'#8b5cf6')}">${esc((u.name||'?').slice(0,1).toUpperCase())}</span><span class="dm-contact-copy"><b>${esc(u.name)}</b><small>${esc(u.last_body || u.profile_title || u.username || 'Начать переписку')}</small></span>${u.unread?`<span class="dm-unread">${u.unread}</span>`:''}</button>`).join('') : `<div class="empty-state"><div class="empty-icon">✉️</div><b>Пока нет контактов</b><div class="muted">Здесь появятся участники ваших команд и специалисты, с которыми вы начали общаться.</div></div>`}</div></div><div class="card dm-thread" id="dm-thread">${DM.userId?`<div class="muted">Открываем переписку…</div>`:`<div class="empty-state" style="margin:auto"><div class="empty-icon">💬</div><b>Выберите собеседника</b><div class="muted">Ваши контакты и начатые переписки появятся слева.</div></div>`}</div></div>`;
    if (DM.userId) await loadDmConversation();
  } catch(e) { root.innerHTML = `<div class="card">Не удалось загрузить сообщения: ${esc(e.message)}</div>`; }
}

async function openDmConversation(uid, name) {
  DM.userId = uid; DM.userName = name;
  await renderDmInbox();
}

async function loadDmConversation() {
  const thread = document.getElementById("dm-thread");
  if (!thread || !DM.userId) return;
  try {
    const rows = await api(`/api/messages/${DM.userId}`);
    thread.innerHTML = `<div class="row"><div><h3 style="margin:0">${esc(DM.userName)}</h3><div class="muted">Личная переписка</div></div><button class="btn-sm" onclick="renderDmInbox()">↻</button></div><div class="dm-stream" id="dm-stream">${rows.length ? rows.map(m => `<article class="dm-bubble ${m.sender_id===STATE.user.id?'mine':''}"><div>${esc(m.body).replace(/\n/g,'<br>')}</div><time>${fmtDate(m.created)}${m.sender_id===STATE.user.id?' · Вы':''}</time></article>`).join('') : `<div class="muted" style="margin:auto;text-align:center">Начните разговор — напишите первое сообщение.</div>`}</div><form class="dm-compose" onsubmit="sendDmMessage(event)"><textarea name="body" rows="2" maxlength="2000" placeholder="Сообщение…" required></textarea><button class="btn-primary" type="submit">Отправить ↗</button></form>`;
    const stream = document.getElementById("dm-stream"); if (stream) { stream.dataset.lastId = String(rows.length ? rows[rows.length - 1].id : 0); stream.scrollTop = stream.scrollHeight; }
    DM.inbox = await api("/api/messages");
  } catch(e) { thread.innerHTML = `<div class="muted">Не удалось открыть переписку: ${esc(e.message)}</div>`; }
}

async function refreshDmConversation() {
  if (!DM.userId || document.getElementById("view-messages").classList.contains("hidden")) return;
  const stream = document.getElementById("dm-stream");
  if (!stream) return;
  try {
    const rows = await api(`/api/messages/${DM.userId}`);
    const last = rows.length ? rows[rows.length - 1].id : 0;
    if (String(last) === stream.dataset.lastId) return;
    const wasNearBottom = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 80;
    stream.innerHTML = rows.length ? rows.map(m => `<article class="dm-bubble ${m.sender_id===STATE.user.id?'mine':''}"><div>${esc(m.body).replace(/\n/g,'<br>')}</div><time>${fmtDate(m.created)}${m.sender_id===STATE.user.id?' · Вы':''}</time></article>`).join("") : `<div class="muted" style="margin:auto;text-align:center">Начните разговор — напишите первое сообщение.</div>`;
    stream.dataset.lastId = String(last);
    if (wasNearBottom) stream.scrollTop = stream.scrollHeight;
  } catch (_) { /* сеть восстановится при следующем опросе */ }
}

async function sendDmMessage(e) {
  e.preventDefault(); const form=e.target; const field=form.elements.body; const value=field.value.trim();
  if (!value || !DM.userId) return;
  const button=form.querySelector('button[type="submit"]'); button.disabled=true;
  try { await api(`/api/messages/${DM.userId}`,{method:"POST",json:{body:value}}); await loadDmConversation(); const next=document.querySelector('#dm-thread textarea[name="body"]'); if(next) next.focus(); }
  catch(err){toast(err.message);button.disabled=false;}
}

// ---------- РЕЙТИНГ И ДОСТИЖЕНИЯ ----------
async function renderWsLeaderboard() {
  const box=document.getElementById("ws-leaderboard");
  box.innerHTML=`<div class="card"><h3>🏆 Рейтинг участников</h3><div class="muted">Очки рассчитываются по завершённым задачам внутри этой команды.</div></div><div class="card muted">Загружаем рейтинг…</div>`;
  try {
    const rows=await api(`/api/teams/${WS.teamId}/leaderboard`);
    box.innerHTML=`<div class="card leaderboard-hero"><div><span class="pill accent">TEAM LEADERBOARD</span><h2>Вклад каждого участника</h2><p class="muted">10 очков за выполненную задачу. Активные задачи учитываются отдельно.</p></div><div class="leaderboard-trophy">🏆</div></div>`+(rows.length?`<div class="leaderboard-list">${rows.map(r=>`<article class="leader-row"><div class="leader-rank ${r.rank<=3?'top':''}">${r.rank<=3?['🥇','🥈','🥉'][r.rank-1]:r.rank}</div><div class="leader-avatar" style="--member-accent:${esc(r.profile_color||'#8b5cf6')}">${esc((r.name||'?').slice(0,1).toUpperCase())}</div><div class="leader-info"><b>${esc(r.name)}</b><div class="muted">${esc(r.profile_title||r.position||'Участник')} · ${esc(r.profile_status||'')}</div><div class="achievement-tags">${(r.achievements||[]).map(a=>`<span class="pill accent">${esc(a)}</span>`).join('')}</div></div><div class="leader-stats"><b>${r.score||0} XP</b><span class="muted">${r.completed||0} готово</span></div></article>`).join('')}</div>`:`<div class="card empty-state">Пока нет участников или задач для рейтинга.</div>`);
  } catch(e) { box.innerHTML=`<div class="card">Не удалось загрузить рейтинг: ${esc(e.message)}</div>`; }
}

// ---------- ФАЙЛЫ КОМАНДЫ ----------
async function renderWsFiles() {
  const files = await api(`/api/teams/${WS.teamId}/files`);
  const box = document.getElementById("ws-files");
  box.innerHTML = files.length ? files.map(f => `
    <div class="card row">
      <div>
        <b>${esc(f.name)}</b> <span class="pill">v${f.version}</span>
        <div class="muted">${esc(f.project_title || "")} ${f.chapter_number ? "• Глава " + esc(f.chapter_number) : ""} • ${fmtSize(f.size)} • ${esc(f.uploader_name)}</div>
      </div>
      <div class="row">
        <a class="btn-sm" style="background:var(--bg-elev); border:1px solid var(--border); border-radius:8px;" href="/api/files/${f.id}/download">⬇ Скачать</a>
        <button class="btn-sm" onclick="openFileVersions(${f.id})">Версии</button>
        ${f.can_delete ? `<button class="btn-danger btn-sm" onclick="deleteFile(${f.id})">🗑</button>` : ""}
      </div>
    </div>
  `).join("") : `<div class="card muted">Загруженных материалов пока нет. Загрузить файлы можно внутри любой главы.</div>`;
}

async function openFileVersions(fid) {
  try {
    const data = await api(`/api/files/${fid}/versions`);
    openModal(`<div class="row"><div><h3 style="margin:0">История версий</h3><div class="muted">${esc(data.name)}</div></div><button class="btn-sm" onclick="closeModal()">Закрыть</button></div>
      <div class="stack" style="margin-top:14px">${data.versions.map(v => `<div class="stat-box row"><div><b>Версия v${v.version}</b><div class="muted">${fmtSize(v.size)} · ${esc(v.user_name)} · ${fmtDate(v.created)}</div></div><a class="btn-sm" href="/api/files/${fid}/download?v=${v.version}">Скачать</a></div>`).join("")}</div>
      ${data.can_upload ? `<form class="stack" style="margin-top:16px" onsubmit="uploadFileVersion(event, ${fid})"><label class="muted">Загрузить следующую версию (имя файла должно совпадать)</label><input type="file" name="file" required><button class="btn-primary" type="submit">Загрузить новую версию</button></form>` : `<div class="muted" style="margin-top:14px">Загрузить новую версию может менеджер или исполнитель задачи этой главы.</div>`}`);
  } catch (err) { toast(err.message); }
}

async function uploadFileVersion(e, fid) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    const result = await api(`/api/files/${fid}/versions`, { method: "POST", body: fd });
    toast(`Загружена версия v${result.version}`);
    closeModal(); await renderWsFiles();
  } catch (err) { toast(err.message); }
}

async function uploadChapterFile(e, cid) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api(`/api/chapters/${cid}/files`, { method: "POST", body: fd });
    toast("Файл загружен");
    renderWsProjects();
  } catch (err) { toast(err.message); }
}

async function deleteFile(fid) {
  try {
    await api(`/api/files/${fid}`, { method: "DELETE" });
    toast("Файл удалён");
    renderWsFiles();
  } catch (err) { toast(err.message); }
}

// ---------- УЧАСТНИКИ ----------
async function renderWsMembers() {
  WS.members = await api(`/api/teams/${WS.teamId}/members`);
  const box = document.getElementById("ws-members");
  box.innerHTML = WS.members.map(m => `
    <div class="card row">
      <div>
        <b>${esc(m.name)}</b> ${m.username ? `<span class="muted">(@${esc(m.username)})</span>` : ""}
        <div style="margin-top:4px;">
          <span class="pill accent">${esc(m.role)}</span>
          <span class="pill">${esc(m.position)}</span>
          <span class="pill ok">Готово: ${m.done_tasks}</span>
          <span class="pill">В работе: ${m.active_tasks}</span>
        </div>
        ${m.bio ? `<div class="muted" style="margin-top:4px;">${esc(m.bio)}</div>` : ""}
      </div>
      ${isWsManager() && m.role !== "owner" ? `
        <div class="row">
          <select onchange="changeMember(${m.id}, {position: this.value})">
            ${STATE.positions.map(p => `<option value="${p}" ${p===m.position?'selected':''}>${p}</option>`).join("")}
          </select>
          ${WS.team.my_role === "owner" || WS.team.my_role === "admin" ? `
            <select onchange="changeMember(${m.id}, {role: this.value})">
              <option value="member" ${m.role==='member'?'selected':''}>member</option>
              <option value="manager" ${m.role==='manager'?'selected':''}>manager</option>
              ${WS.team.my_role === "owner" ? `<option value="admin" ${m.role==='admin'?'selected':''}>admin</option>` : ""}
            </select>` : ""}
          ${WS.team.my_role === "owner" ? `<button class="btn-sm" onclick="transferOwnership(${m.id}, decodeURIComponent('${encodeURIComponent(m.name)}'))">Передать владельца</button>` : ""}
          <button class="btn-danger btn-sm" onclick="kickMember(${m.id})">Исключить</button>
        </div>` : ""}
    </div>
  `).join("");
}

async function changeMember(uid, payload) {
  try {
    await api(`/api/teams/${WS.teamId}/members/${uid}`, { method: "PATCH", json: payload });
    toast("Данные участника обновлены");
    renderWsMembers();
  } catch (err) { toast(err.message); }
}

async function transferOwnership(uid, name) {
  if (!confirm(`Передать владение командой участнику «${name}»? Вы станете администратором команды.`)) return;
  try {
    await api(`/api/teams/${WS.teamId}/transfer-ownership`, { method: "POST", json: { user_id: uid } });
    toast("Владение командой передано");
    await openWorkspace(WS.teamId);
  } catch (err) { toast(err.message); }
}

async function kickMember(uid) {
  try {
    await api(`/api/teams/${WS.teamId}/members/${uid}`, { method: "DELETE" });
    toast("Участник исключён");
    renderWsMembers();
  } catch (err) { toast(err.message); }
}

// ---------- АНАЛИТИКА ----------
async function renderWsAnalytics() {
  const [data, feed] = await Promise.all([
    api(`/api/teams/${WS.teamId}/analytics`),
    api(`/api/teams/${WS.teamId}/activity`)
  ]);
  const s = data.summary;
  document.getElementById("ws-analytics").innerHTML = `
    <div class="grid-4" style="margin-bottom:14px;">
      <div class="stat-box"><div class="muted">Завершено глав</div><div class="stat-val">${s.done_chapters}/${s.total_chapters}</div></div>
      <div class="stat-box"><div class="muted">Выполнено задач</div><div class="stat-val">${s.done_tasks}/${s.total_tasks}</div></div>
      <div class="stat-box"><div class="muted">Просрочено задач</div><div class="stat-val" style="color:var(--danger)">${s.overdue_tasks}</div></div>
      <div class="stat-box"><div class="muted">Участников</div><div class="stat-val">${data.members.length}</div></div>
    </div>
    <div class="grid-2">
      <div class="card">
        <h3>🏆 Личная статистика участников</h3>
        ${data.members.map(m => `
          <div class="row" style="padding:8px 0; border-bottom:1px solid var(--border);">
            <div><b>${esc(m.name)}</b> <span class="muted">(${esc(m.position)})</span></div>
            <div><span class="pill ok">✓ ${m.done}</span> <span class="pill">⏳ ${m.in_progress}</span></div>
          </div>`).join("")}
      </div>
      <div class="card">
        <h3>📜 Активность команды</h3>
        ${feed.slice(0, 20).map(a => `<div style="padding:6px 0; border-bottom:1px solid var(--border); font-size:13px;"><b>${esc(a.name || "Система")}</b> ${esc(a.msg)} <span class="muted">• ${fmtDate(a.created)}</span></div>`).join("") || '<div class="muted">Пока пусто</div>'}
      </div>
    </div>
  `;
}

// ---------- ПАНЕЛЬ АДМИНИСТРАТОРА КОМАНДЫ ----------
async function renderWsAdmin() {
  const [reqs, invites, perms] = await Promise.all([
    api(`/api/teams/${WS.teamId}/requests`),
    api(`/api/teams/${WS.teamId}/invites`),
    api(`/api/teams/${WS.teamId}/permissions`)
  ]);
  const canAdminTeam = ["admin", "owner"].includes(WS.team.my_role);
  document.getElementById("ws-admin").innerHTML = `
    <div class="grid-2">
      <div class="card">
        <h3>📩 Заявки на вступление (${reqs.length})</h3>
        ${reqs.length ? reqs.map(r => `
          <div class="stat-box" style="margin-bottom:8px;">
            <div class="row"><b>${esc(r.name)}</b><span class="muted">${fmtDate(r.created)}</span></div>
            <p class="muted">${esc(r.message || "Без сообщения")}</p>
            <div class="row">
              <button class="btn-primary btn-sm" onclick="resolveReq(${r.id}, 'approve')">Принять</button>
              <button class="btn-danger btn-sm" onclick="resolveReq(${r.id}, 'decline')">Отклонить</button>
            </div>
          </div>`).join("") : '<div class="muted">Новых заявок нет.</div>'}
      </div>

      <div class="card">
        <div class="row">
          <h3 style="margin:0;">🔗 Приглашения</h3>
          <button class="btn-primary btn-sm" onclick="createTeamInvite()">+ Создать код</button>
        </div>
        <div style="margin-top:10px;">
          ${invites.map(i => `<div class="stat-box row" style="margin-bottom:6px;"><code>${esc(i.token)}</code><span class="muted">Исп: ${i.uses}${i.max_uses ? "/"+i.max_uses : ""}</span></div>`).join("") || '<div class="muted">Активных приглашений нет.</div>'}
        </div>
      </div>
    </div>

    ${canAdminTeam ? `<div class="card">
      <h3>⚙️ Настройки команды</h3>
      <form class="stack" onsubmit="saveTeamSettings(event)">
        <label class="muted">Название команды</label><input name="name" maxlength="60" value="${esc(WS.team.name)}" required>
        <label class="muted">Описание</label><textarea name="description" maxlength="300" rows="2">${esc(WS.team.description || "")}</textarea>
        <label class="muted">Акцент</label><select name="accent">
          ${[["#7c3aed","Фиолетовый"],["#06b6d4","Бирюзовый"],["#10b981","Зелёный"],["#f43f5e","Красный"],["#f59e0b","Янтарный"]].map(([v,n])=>`<option value="${v}" ${WS.team.accent===v?'selected':''}>${n}</option>`).join("")}
        </select>
        <label><input type="checkbox" name="is_public" ${WS.team.is_public ? "checked" : ""}> Показывать команду в публичном каталоге</label>
        <button type="submit" class="btn-primary">Сохранить настройки команды</button>
      </form>
    </div>` : ""}
    ${canAdminTeam ? `<div class="card">
      <h3>🔐 Права должностей по этапам</h3>
      <form onsubmit="saveTeamPerms(event)">
        ${STATE.positions.map(pos => `
          <div style="padding:8px 0; border-bottom:1px solid var(--border);">
            <b>${pos}:</b>
            <div class="row" style="justify-content:flex-start; margin-top:6px;">
              ${STATE.stages.map(st => `
                <label class="pill" style="cursor:pointer;">
                  <input type="checkbox" name="${pos}" value="${st}" ${(perms[pos]||[]).includes(st) ? "checked" : ""}> ${st}
                </label>`).join("")}
            </div>
          </div>`).join("")}
        <button type="submit" class="btn-primary" style="margin-top:12px;">Сохранить права</button>
      </form>
    </div>` : ""}
  `;
}

async function saveTeamSettings(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  const payload = {
    name: f.get("name"),
    description: f.get("description"),
    accent: f.get("accent"),
    is_public: !!f.get("is_public")
  };
  try {
    await api(`/api/teams/${WS.teamId}`, { method: "PATCH", json: payload });
    WS.team = await api(`/api/teams/${WS.teamId}`);
    document.getElementById("ws-title").textContent = WS.team.name;
    document.getElementById("ws-desc").textContent = WS.team.description || "Изолированное рабочее пространство команды";
    toast("Настройки команды сохранены");
    renderWsAdmin();
  } catch (err) { toast(err.message); }
}

async function resolveReq(rid, verdict) {
  await api(`/api/requests/${rid}/${verdict}`, { method: "POST" });
  toast(verdict === "approve" ? "Участник принят" : "Заявка отклонена");
  renderWsAdmin();
}

function createTeamInvite() {
  openModal(`<h3>Создать приглашение</h3>
    <form class="stack" onsubmit="submitTeamInvite(event)">
      <label class="muted">Срок действия</label><select name="days"><option value="1">1 день</option><option value="7" selected>7 дней</option><option value="14">14 дней</option><option value="30">30 дней</option></select>
      <label class="muted">Лимит использований (пусто — без лимита)</label><input name="max_uses" type="number" min="1" max="1000" placeholder="Без лимита">
      <div class="row"><button type="button" onclick="closeModal()">Отмена</button><button class="btn-primary" type="submit">Создать код</button></div>
    </form>`);
}

async function submitTeamInvite(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  const payload = { days: Number(f.get("days")) };
  if (f.get("max_uses")) payload.max_uses = Number(f.get("max_uses"));
  try {
    const res = await api(`/api/teams/${WS.teamId}/invites`, { method: "POST", json: payload });
    closeModal();
    openModal(`<h3>Приглашение создано</h3><p class="muted">Код можно отправить пользователю. Принятие кода создаст заявку, но доступ в команду появится только после одобрения менеджером.</p><div class="stat-box" style="word-break:break-all"><code id="new-invite-token">${esc(res.token)}</code></div><div class="row" style="margin-top:12px"><button onclick="closeModal()">Закрыть</button><button class="btn-primary" onclick="copyInviteToken()">Копировать код</button></div>`);
    window.TEAM_HUB_NEW_INVITE = res.token;
    renderWsAdmin();
  } catch (err) { toast(err.message); }
}

async function copyInviteToken() {
  const token = window.TEAM_HUB_NEW_INVITE || "";
  try { await navigator.clipboard.writeText(token); toast("Код скопирован"); }
  catch (_) { prompt("Скопируйте код приглашения:", token); }
}

async function saveTeamPerms(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  const payload = {};
  STATE.positions.forEach(p => payload[p] = f.getAll(p));
  try {
    await api(`/api/teams/${WS.teamId}/permissions`, { method: "PUT", json: payload });
    toast("Права должностей сохранены");
  } catch (err) { toast(err.message); }
}

// ---------- СИСТЕМНАЯ ПАНЕЛЬ ПЛАТФОРМЫ ----------
function openPlatformBootstrapModal() {
  openModal(`<h3>Первичная активация администратора</h3>
    <p class="muted">Введите PLATFORM_BOOTSTRAP_TOKEN, который вы сами добавили в Environment Variables Render. После активации первичная настройка автоматически закроется.</p>
    <form class="stack" onsubmit="submitPlatformBootstrap(event)">
      <input name="token" type="password" autocomplete="off" placeholder="Ключ активации" minlength="32" required>
      <div class="row"><button type="button" onclick="closeModal()">Отмена</button><button type="submit" class="btn-primary">Активировать</button></div>
    </form>`);
}

async function submitPlatformBootstrap(e) {
  e.preventDefault();
  const token = new FormData(e.target).get("token");
  try {
    await api("/api/platform/bootstrap", { method: "POST", json: { token } });
    closeModal(); toast("Системный администратор активирован"); await boot();
  } catch (err) { toast(err.message); }
}

async function loadPlatform() {
  const data = await api("/api/platform/stats");
  const s = data.stats;
  document.getElementById("plat-stats").innerHTML = `
    <div class="stat-box"><div class="muted">Пользователи</div><div class="stat-val">${s.users}</div></div>
    <div class="stat-box"><div class="muted">Команды</div><div class="stat-val">${s.teams}</div></div>
    <div class="stat-box"><div class="muted">Проекты</div><div class="stat-val">${s.projects}</div></div>
    <div class="stat-box"><div class="muted">Задачи</div><div class="stat-val">${s.tasks}</div></div>
  `;
  document.getElementById("plat-teams").innerHTML = data.teams.map(t => `
    <div class="stat-box row" style="margin-bottom:8px;">
      <div><b>${esc(t.name)}</b> <span class="muted">• 👥 ${t.members} • 📚 ${t.projects}</span></div>
    </div>`).join("");
  document.getElementById("plat-users").innerHTML = data.users.map(u => `
    <div class="stat-box row" style="margin-bottom:8px;">
      <div><b>${esc(u.name)}</b> ${u.is_superadmin ? '<span class="pill accent">Admin</span>' : ''} ${u.is_banned ? '<span class="pill danger">Бан</span>' : ''}</div>
      ${!u.is_superadmin ? `<button class="btn-sm" onclick="toggleBan(${u.id})">${u.is_banned ? "Разбанить" : "Бан"}</button>` : ""}
    </div>`).join("");
}

async function toggleBan(uid) {
  await api(`/api/platform/users/${uid}/toggle-ban`, { method: "POST" });
  loadPlatform();
}

if ('serviceWorker' in navigator && location.protocol === 'https:') {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
}

boot();
</script>
</body>
</html>
"""

app = create_app()

if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)), debug=False)
