"""Static checks for the Android preview packaging."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android"


class AndroidPackagingTests(unittest.TestCase):
    def read(self, path):
        return (ROOT / path).read_text(encoding="utf-8")

    def test_android_gradle_project_exists(self):
        self.assertTrue((ANDROID / "settings.gradle.kts").is_file())
        self.assertTrue((ANDROID / "app/build.gradle.kts").is_file())
        self.assertIn('include(":app")', self.read("android/settings.gradle.kts"))

    def test_sdk_and_java_targets_are_explicit(self):
        gradle = self.read("android/app/build.gradle.kts")
        self.assertIn("compileSdk = 35", gradle)
        self.assertIn("targetSdk = 35", gradle)
        self.assertIn("minSdk = 26", gradle)
        self.assertIn('jvmTarget = "17"', gradle)

    def test_manifest_requires_internet_and_limits_loopback_cleartext(self):
        manifest = self.read("android/app/src/main/AndroidManifest.xml")
        network_config = self.read("android/app/src/main/res/xml/network_security_config.xml")
        self.assertIn('android.permission.INTERNET', manifest)
        self.assertIn('android:usesCleartextTraffic="true"', manifest)
        self.assertIn('@xml/network_security_config', manifest)
        self.assertIn('127.0.0.1', network_config)
        self.assertIn('localhost', network_config)

    def test_native_webview_supports_file_picker_and_downloads(self):
        kotlin = self.read("android/app/src/main/java/com/teamhub/mobile/MainActivity.kt")
        self.assertIn("onShowFileChooser", kotlin)
        self.assertIn("DownloadManager.Request", kotlin)
        self.assertIn("CookieManager.getInstance().getCookie(url)", kotlin)

    def test_server_is_configurable_for_https_or_local_http(self):
        kotlin = self.read("android/app/src/main/java/com/teamhub/mobile/MainActivity.kt")
        self.assertIn("normalizeServerUrl", kotlin)
        self.assertIn('uri.scheme.equals("https", ignoreCase = true)', kotlin)
        self.assertIn('uri.scheme.equals("http", ignoreCase = true)', kotlin)
        self.assertIn("127.0.0.1", kotlin)
        self.assertIn('getString(KEY_SERVER_URL', kotlin)

    def test_external_urls_are_separated_from_trusted_webview_origin(self):
        kotlin = self.read("android/app/src/main/java/com/teamhub/mobile/MainActivity.kt")
        self.assertIn("isTrustedServerUri", kotlin)
        self.assertIn("openExternal(uri)", kotlin)
        self.assertIn("MIXED_CONTENT_NEVER_ALLOW", kotlin)
        self.assertIn("setAcceptThirdPartyCookies(webView, false)", kotlin)
        self.assertIn("allowFileAccess = false", kotlin)
        self.assertIn("allowContentAccess = false", kotlin)
        self.assertNotIn("this@apply", kotlin)

    def test_github_actions_builds_and_uploads_debug_apk(self):
        workflow = self.read(".github/workflows/build-android-apk.yml")
        self.assertIn("assembleDebug", workflow)
        self.assertIn("actions/upload-artifact@v4", workflow)
        self.assertIn("app-debug.apk", workflow)

    def test_android_docs_explain_online_backend_requirement(self):
        docs = self.read("README_ANDROID_RU.md")
        self.assertIn("не содержит Python/Flask-сервер", docs)
        self.assertIn("HTTPS-адрес", docs)
        self.assertIn("GitHub Actions", docs)
