"""Быстрые проверки целостности сборки без запуска Flask-сервера."""
import ast
import pathlib
import sqlite3
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / "app.py"


class BuildIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = APP.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.constants = {}
        for node in cls.tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                        cls.constants[target.id] = node.value.value

    def test_python_parses(self):
        compile(self.source, str(APP), "exec")

    def test_sqlite_schema_creates_tables(self):
        db = sqlite3.connect(":memory:")
        db.executescript(self.constants["SCHEMA"])
        tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        self.assertTrue({"users", "teams", "members", "projects", "chapters", "tasks", "files", "team_messages"}.issubset(tables))

    def test_dual_entry_points_exist(self):
        self.assertIn('@app.get("/")', self.source)
        self.assertIn('@app.get("/miniapp")', self.source)
        self.assertIn('data-app-mode="{{ \'mini\' if mini_mode else \'full\' }}"', self.source)

    def test_public_profile_does_not_expose_platform_privilege_flag(self):
        start = self.source.index("    def public_user(u):")
        end = self.source.index("    def today():", start)
        public_profile = self.source[start:end]
        self.assertNotIn('"is_superadmin"', public_profile)


    def test_invite_creates_request_instead_of_membership(self):
        start = self.source.index('    @app.post("/api/invites/<token>/accept")')
        end = self.source.index('    # ---------- Участники, профили и права ----------', start)
        invite_handler = self.source[start:end]
        self.assertIn('insert into requests', invite_handler)
        self.assertIn('pending=True', invite_handler)
        self.assertIn('), 202', invite_handler)
        self.assertNotIn('add_member(', invite_handler)

    def test_invite_ui_explains_approval_is_required(self):
        self.assertIn('Заявка отправлена. Доступ появится после одобрения команды.', self.source)

    def test_platform_privilege_is_returned_separately_for_own_session(self):
        self.assertIn('platform_admin=bool(u["is_superadmin"])', self.source)
        self.assertIn('def need_superadmin():', self.source)

    def test_personal_task_history_requires_current_team_membership(self):
        self.assertGreaterEqual(
            self.source.count("exists(select 1 from members m where m.team_id=k.team_id and m.user_id=?)"),
            2,
        )
        self.assertIn("where k.assignee=? and k.status='Готово'", self.source)

    def test_auth_attempts_are_persisted_in_sqlite(self):
        db = sqlite3.connect(":memory:")
        db.executescript(self.constants["SCHEMA"])
        tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        self.assertIn("auth_attempts", tables)
        self.assertIn("on conflict(attempt_key) do update", self.source.lower())

    def test_telegram_initdata_default_lifetime_is_one_hour(self):
        self.assertIn("def verify_telegram(init_data, bot_token, max_age=3600):", self.source)
        self.assertIn('version="0.16.0-beta"', self.source)

    def test_render_uses_gunicorn_and_wsgi_entrypoint(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        render = (ROOT / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("gunicorn>=", requirements)
        self.assertIn("app:app", render)
        self.assertIn("/api/health", render)

    def test_persistent_storage_paths_are_configurable(self):
        self.assertIn('os.environ.get("TEAMHUB_DATA_DIR")', self.source)
        self.assertIn('os.environ.get("DATABASE_PATH")', self.source)
        self.assertIn('os.environ.get("UPLOAD_DIR")', self.source)

    def test_production_requires_stable_secret_key(self):
        self.assertIn('if app_env == "production":', self.source)
        self.assertIn("необходимо задать сильный SECRET_KEY", self.source)
        self.assertIn('"Strict-Transport-Security"', self.source)

    def test_json_body_must_be_an_object(self):
        self.assertIn('if not isinstance(payload, dict):', self.source)
        self.assertIn('Тело JSON-запроса должно быть объектом.', self.source)

    def test_password_change_uses_same_upper_bound_as_registration(self):
        self.assertIn('not 8 <= len(new_password) <= 128', self.source)

    def test_login_rate_limit_includes_ip_bucket(self):
        self.assertIn('ip_key = auth_attempt_key("", "login-ip")', self.source)
        self.assertIn('check_auth_limit(ip_key)', self.source)

    def test_calendar_and_activity_views_are_wired(self):
        self.assertIn('id="ws-calendar"', self.source)
        self.assertIn('id="ws-activity"', self.source)
        self.assertIn("async function renderWsCalendar()", self.source)
        self.assertIn("async function renderWsActivity()", self.source)
        self.assertIn("/api/teams/${WS.teamId}/tasks", self.source)
        self.assertIn("/api/teams/${WS.teamId}/activity", self.source)

    def test_calendar_filters_include_status_and_due_ranges(self):
        self.assertIn('id="cal-status"', self.source)
        self.assertIn('id="cal-range"', self.source)
        self.assertIn('Ближайшие 30 дней', self.source)
        self.assertIn('Просроченные', self.source)

    def test_profile_customization_fields_are_migrated(self):
        db = sqlite3.connect(":memory:")
        db.executescript(self.constants["SCHEMA"])
        cols = {r[1] for r in db.execute("pragma table_info(users)")}
        self.assertTrue({"profile_title", "profile_color", "profile_status"}.issubset(cols))
        self.assertIn('alter table users add column profile_title', self.source)

    def test_leaderboard_endpoints_and_ui_are_wired(self):
        self.assertIn('@app.get("/api/teams/leaderboard")', self.source)
        self.assertIn('@app.get("/api/teams/<int:tid>/leaderboard")', self.source)
        self.assertIn('id="ws-leaderboard"', self.source)
        self.assertIn("async function renderWsLeaderboard()", self.source)
        self.assertIn("Очки рассчитываются по завершённым задачам", self.source)

    def test_profile_customization_is_validated_and_saved(self):
        self.assertIn('Недопустимый статус профиля.', self.source)
        self.assertIn('re.fullmatch(r"#[0-9a-f]{6}", color)', self.source)
        self.assertIn('name="profile_color" type="color"', self.source)

    def test_local_server_defaults_to_loopback(self):
        self.assertIn('os.environ.get("HOST", "127.0.0.1")', self.source)

    def test_registration_and_login_password_length_is_bounded(self):
        self.assertIn("8 <= len(password) <= 128", self.source)
        self.assertIn("len(password) > 128", self.source)


    def test_team_chat_endpoints_are_membership_protected(self):
        start = self.source.index('    @app.get("/api/teams/<int:tid>/chat")')
        end = self.source.index('    @app.get("/api/teams/<int:tid>/activity")', start)
        chat_routes = self.source[start:end]
        self.assertEqual(chat_routes.count("need(tid)"), 2)
        self.assertIn('text(b.get("body"), 1, 2000, "Сообщение")', chat_routes)
        self.assertIn("order by x.id desc limit 100", chat_routes)
        self.assertIn("insert into team_messages", chat_routes)

    def test_team_chat_ui_is_connected_to_workspace_tabs(self):
        self.assertIn("switchWsTab('chat', this)", self.source)
        self.assertIn('id="ws-chat"', self.source)
        self.assertIn("async function renderWsChat()", self.source)
        self.assertIn("async function sendTeamMessage(e)", self.source)
        self.assertIn("Сообщения видны только участникам этой команды.", self.source)

    def test_direct_message_schema_exists(self):
        db = sqlite3.connect(":memory:")
        db.executescript(self.constants["SCHEMA"])
        cols = {r[1] for r in db.execute("pragma table_info(direct_messages)")}
        self.assertTrue({"sender_id", "recipient_id", "body", "created", "is_read"}.issubset(cols))
        indexes = {r[1] for r in db.execute("pragma index_list(direct_messages)")}
        self.assertIn("idx_dm_pair_id", indexes)
        self.assertIn("idx_dm_recipient_unread", indexes)

    def test_direct_message_api_and_ui_are_wired(self):
        self.assertIn('@app.get("/api/messages")', self.source)
        self.assertIn('@app.get("/api/messages/<int:uid>")', self.source)
        self.assertIn('@app.post("/api/messages/<int:uid>")', self.source)
        self.assertIn("def can_direct_message(user_a, user_b):", self.source)
        self.assertIn("a.user_id=? and b.user_id=?", self.source)
        self.assertIn('id="view-messages"', self.source)
        self.assertIn('id="nav-messages"', self.source)
        self.assertIn("async function renderDmInbox()", self.source)
        self.assertIn("async function sendDmMessage(e)", self.source)


    def test_telegram_linking_is_authenticated_and_prevents_duplicate_links(self):
        self.assertIn('@app.post("/api/me/telegram/link")', self.source)
        self.assertIn('@app.delete("/api/me/telegram/link")', self.source)
        start = self.source.index('    @app.post("/api/me/telegram/link")')
        end = self.source.index('    # ---------- Команды и поиск ----------', start)
        routes = self.source[start:end]
        self.assertIn('u = me()', routes)
        self.assertIn('verify_telegram(init_data or "", bot_token)', routes)
        self.assertIn('linked["id"] != u["id"]', routes)
        self.assertIn('if not u["pw"]', routes)

    def test_file_version_history_and_upload_are_available(self):
        self.assertIn('@app.get("/api/files/<int:fid>/versions")', self.source)
        self.assertIn('@app.post("/api/files/<int:fid>/versions")', self.source)
        self.assertIn('max(version),0)+1', self.source)
        self.assertIn('Новую версию может загрузить менеджер', self.source)
        self.assertIn('async function openFileVersions(fid)', self.source)
        self.assertIn('async function uploadFileVersion(e, fid)', self.source)

    def test_team_ownership_transfer_is_owner_only_and_atomic(self):
        self.assertIn('@app.post("/api/teams/<int:tid>/transfer-ownership")', self.source)
        start = self.source.index('    @app.post("/api/teams/<int:tid>/transfer-ownership")')
        end = self.source.index('    @app.get("/api/teams/<int:tid>/permissions")', start)
        route = self.source[start:end]
        self.assertIn('caller = need(tid, "owner")', route)
        self.assertIn("role='admin'", route)
        self.assertIn("role='owner'", route)
        self.assertIn('target["is_banned"]', route)
        self.assertIn('transferOwnership(uid, name)', self.source)

    def test_chat_and_dm_refresh_automatically_without_full_page_reload(self):
        self.assertIn('setInterval(() => {', self.source)
        self.assertIn('refreshTeamChat()', self.source)
        self.assertIn('refreshDmConversation()', self.source)
        self.assertIn('}, 7000);', self.source)

    def test_team_file_permissions_are_exposed_to_ui(self):
        self.assertIn('item["can_upload_version"] = can_upload(m, row["chapter_id"])', self.source)
        self.assertIn('item["can_delete"] = is_mgr(m) or row["uploader"] == session["uid"]', self.source)

    def test_release_version_metadata_is_consistent(self):
        self.assertIn('version="0.16.0-beta"', self.source)
        self.assertIn('BETA 0.16', self.source)
        self.assertIn('Beta 0.16', self.source)


    def test_first_platform_admin_bootstrap_is_authenticated_and_one_time(self):
        self.assertIn('@app.post("/api/platform/bootstrap")', self.source)
        start = self.source.index('    @app.post("/api/platform/bootstrap")')
        end = self.source.index('    @app.get("/api/platform/stats")', start)
        route = self.source[start:end]
        self.assertIn('u = me()', route)
        self.assertIn('hmac.compare_digest(supplied, configured)', route)
        self.assertIn('connection.execute("BEGIN IMMEDIATE")', route)
        self.assertIn('select 1 from users where is_superadmin=1 limit 1', route)
        self.assertIn('PLATFORM_BOOTSTRAP_TOKEN', self.source)
        self.assertIn('openPlatformBootstrapModal()', self.source)

    def test_file_history_endpoint_is_membership_and_visibility_checked(self):
        start = self.source.index('    @app.get("/api/files/<int:fid>/versions")')
        end = self.source.index('    @app.get("/api/files/<int:fid>/download")', start)
        route = self.source[start:end]
        self.assertIn('f, _member = get_file(fid)', route)
        self.assertIn('f, member = get_file(fid)', route)
        self.assertIn('can_upload(member, f["chapter_id"])', route)



    def test_team_settings_have_admin_only_controls_and_validated_visibility(self):
        self.assertIn('const canAdminTeam = ["admin", "owner"].includes(WS.team.my_role)', self.source)
        self.assertIn('onsubmit="saveTeamSettings(event)"', self.source)
        self.assertIn('async function saveTeamSettings(e)', self.source)
        self.assertIn('Параметр публичности должен быть true или false.', self.source)

    def test_invitation_ui_supports_expiry_and_usage_limit(self):
        self.assertIn('async function submitTeamInvite(e)', self.source)
        self.assertIn('name="days"', self.source)
        self.assertIn('name="max_uses"', self.source)
        self.assertIn('max_uses = Number(f.get("max_uses"))', self.source)
        self.assertIn('window.TEAM_HUB_NEW_INVITE = res.token', self.source)

    def test_telegram_init_data_rejects_duplicate_parameters(self):
        self.assertIn('pairs = parse_qsl(init_data, keep_blank_values=True)', self.source)
        self.assertIn('if len(data) != len(pairs):', self.source)


    def test_password_change_requires_current_password_for_password_accounts(self):
        start = self.source.index('    @app.patch("/api/me")')
        end = self.source.index('    # ---------- Команды и поиск ----------', start)
        route = self.source[start:end]
        self.assertIn('if u["pw"]:', route)
        self.assertIn('check_password_hash(u["pw"], current_password)', route)
        self.assertIn('Для смены пароля введите текущий пароль.', route)
        self.assertIn('name="current_password"', self.source)


    def test_database_has_unique_file_version_numbers_and_query_indexes(self):
        db = sqlite3.connect(":memory:")
        db.executescript(self.constants["SCHEMA"])
        indexes = {r[1] for r in db.execute("pragma index_list(file_versions)")}
        self.assertIn("idx_file_versions_unique", indexes)
        self.assertIn("create unique index if not exists idx_file_versions_unique", self.source)
        self.assertIn("BEGIN IMMEDIATE", self.source)

if __name__ == "__main__":
    unittest.main()


class VisualIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = APP.read_text(encoding="utf-8")

    def test_dashboard_has_custom_creative_hero(self):
        self.assertIn('id="studio-hero"', self.source)
        self.assertIn('MAKE<br>IT<br>TOGETHER', self.source)
        self.assertIn('function renderCabinet()', self.source)
        self.assertIn('id="hero-greeting"', self.source)

    def test_brand_and_responsive_navigation_are_present(self):
        self.assertIn('class="brand-mark"', self.source)
        self.assertIn('YOUR WORKSPACE', self.source)
        self.assertIn('@media(max-width:899px)', self.source)

    def test_reduced_motion_and_keyboard_focus_are_supported(self):
        self.assertIn('prefers-reduced-motion:reduce', self.source)
        self.assertIn(':focus-visible', self.source)

    def test_release_version_metadata_is_consistent(self):
        self.assertIn('version="0.16.0-beta"', self.source)
        self.assertIn('BETA 0.16', self.source)
        self.assertIn('Beta 0.16', self.source)

    def test_team_and_project_cards_have_custom_browsing_components(self):
        self.assertIn('class="card team-tile"', self.source)
        self.assertIn('class="card team-tile catalog-tile"', self.source)
        self.assertIn('class="card project-tile"', self.source)
        self.assertIn('.team-glyph', self.source)
        self.assertIn('.project-tile:after', self.source)
    def test_pwa_manifest_service_worker_and_install_metadata_exist(self):
        self.assertIn('@app.get("/manifest.webmanifest")', self.source)
        self.assertIn('@app.get("/sw.js")', self.source)
        self.assertIn('<link rel="manifest" href="/manifest.webmanifest">', self.source)
        self.assertIn("navigator.serviceWorker.register('/sw.js')", self.source)
        self.assertIn("u.pathname.startsWith('/api/')", self.source)

    def test_backup_cli_uses_sqlite_online_backup_and_includes_uploads(self):
        self.assertIn('@app.cli.command("backup")', self.source)
        self.assertIn('source.backup(destination)', self.source)
        self.assertIn('os.walk(upload_dir)', self.source)
        self.assertIn('teamhub-backup-{stamp}.zip', self.source)

    def test_specialist_directory_is_opt_in_and_excludes_banned_users(self):
        self.assertIn('profile_discoverable integer not null default 0', self.source)
        self.assertIn('@app.get("/api/specialists")', self.source)
        start = self.source.index('    @app.get("/api/specialists")')
        end = self.source.index('    @app.get("/api/teams/<int:tid>")', start)
        route = self.source[start:end]
        self.assertIn('profile_discoverable=1 and is_banned=0 and id!=?', route)
        self.assertIn('if position and position not in POSITIONS:', route)

    def test_specialist_profile_fields_are_private_by_default_and_validated(self):
        self.assertIn('alter table users add column profile_discoverable integer not null default 0', self.source)
        self.assertIn("alter table users add column profile_positions text not null default '[]'", self.source)
        self.assertIn('Параметр видимости профиля должен быть true или false.', self.source)
        self.assertIn('Выберите специализации из предложенного списка.', self.source)
        self.assertIn('name="profile_discoverable"', self.source)
        self.assertIn('name="profile_positions"', self.source)

    def test_discoverable_users_can_be_contacted_and_inbox_keeps_existing_threads(self):
        self.assertIn('or exists(select 1 from users where id=? and profile_discoverable=1 and is_banned=0)', self.source)
        self.assertIn('exists(select 1 from users where id=? and is_banned=0)', self.source)
        self.assertIn('select case when d.sender_id=? then d.recipient_id else d.sender_id end', self.source)
        self.assertIn('recent >= 30', self.source)
        self.assertIn('function contactSpecialist(uid, name)', self.source)
        self.assertIn('async function searchSpecialists()', self.source)

