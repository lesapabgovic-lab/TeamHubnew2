package com.teamhub.mobile

import android.app.DownloadManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.DownloadListener
import android.webkit.PermissionRequest
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.ActivityResultLauncher
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat

/**
 * Native Android shell for the TEAM HUB Flask application.
 * The application data and API remain on the configured TEAM HUB server.
 */
class MainActivity : ComponentActivity() {
    private val prefs by lazy { getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE) }
    private lateinit var root: LinearLayout
    private lateinit var webView: WebView
    private lateinit var progress: ProgressBar
    private lateinit var filePicker: ActivityResultLauncher<Intent>
    private var pendingFileCallback: ValueCallback<Array<Uri>>? = null
    private var currentServerUrl: String = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        window.statusBarColor = Color.rgb(16, 16, 26)
        window.navigationBarColor = Color.rgb(16, 16, 26)
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        WindowCompat.setDecorFitsSystemWindows(window, false)

        filePicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            val callback = pendingFileCallback
            pendingFileCallback = null
            if (callback != null) {
                val files = WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data)
                callback.onReceiveValue(files)
            }
        }

        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.rgb(16, 16, 26))
        }
        ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            view.setPadding(0, bars.top, 0, bars.bottom)
            insets
        }
        setContentView(root)

        createWebView()
        currentServerUrl = prefs.getString(KEY_SERVER_URL, "") ?: ""
        if (currentServerUrl.isBlank() && BuildConfig.DEFAULT_SERVER_URL.isNotBlank()) {
            currentServerUrl = normalizeServerUrl(BuildConfig.DEFAULT_SERVER_URL) ?: ""
            if (currentServerUrl.isNotBlank()) prefs.edit().putString(KEY_SERVER_URL, currentServerUrl).apply()
        }

        if (currentServerUrl.isBlank()) {
            showSetupScreen()
        } else {
            showWebScreen()
            webView.loadUrl(currentServerUrl)
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (::webView.isInitialized && webView.visibility == View.VISIBLE && webView.canGoBack()) {
                    webView.goBack()
                } else {
                    finish()
                }
            }
        })
    }

    private fun createWebView() {
        // Create progress UI before attaching WebChromeClient callbacks.
        progress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 0
            visibility = View.GONE
            progressDrawable?.setTint(Color.rgb(167, 139, 250))
        }

        webView = WebView(this).apply {
            setBackgroundColor(Color.rgb(16, 16, 26))
            overScrollMode = View.OVER_SCROLL_NEVER
            isVerticalScrollBarEnabled = false
            isHorizontalScrollBarEnabled = false
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                databaseEnabled = true
                loadsImagesAutomatically = true
                cacheMode = WebSettings.LOAD_DEFAULT
                allowFileAccess = false
                allowContentAccess = false
                javaScriptCanOpenWindowsAutomatically = false
                setSupportMultipleWindows(false)
                mediaPlaybackRequiresUserGesture = true
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                safeBrowsingEnabled = true
                builtInZoomControls = false
                displayZoomControls = false
            }

            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    val uri = request.url
                    if (isTrustedServerUri(uri)) return false
                    openExternal(uri)
                    return true
                }

                override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) {
                    super.onPageStarted(view, url, favicon)
                    this@MainActivity.progress.visibility = View.VISIBLE
                    this@MainActivity.progress.progress = 5
                }

                override fun onPageFinished(view: WebView, url: String) {
                    super.onPageFinished(view, url)
                    this@MainActivity.progress.visibility = View.GONE
                    CookieManager.getInstance().flush()
                }

                override fun onReceivedError(
                    view: WebView,
                    request: WebResourceRequest,
                    error: WebResourceError
                ) {
                    super.onReceivedError(view, request, error)
                    if (request.isForMainFrame) {
                        Toast.makeText(this@MainActivity, "Не удалось загрузить TEAM HUB. Проверьте интернет и адрес сервера.", Toast.LENGTH_LONG).show()
                    }
                }
            }

            webChromeClient = object : WebChromeClient() {
                override fun onProgressChanged(view: WebView, newProgress: Int) {
                    this@MainActivity.progress.progress = newProgress
                    this@MainActivity.progress.visibility =
                        if (newProgress >= 100) View.GONE else View.VISIBLE
                }

                override fun onShowFileChooser(
                    webView: WebView,
                    filePathCallback: ValueCallback<Array<Uri>>,
                    fileChooserParams: FileChooserParams
                ): Boolean {
                    pendingFileCallback?.onReceiveValue(null)
                    pendingFileCallback = filePathCallback
                    return try {
                        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                            addCategory(Intent.CATEGORY_OPENABLE)
                            type = "*/*"
                            putExtra(Intent.EXTRA_ALLOW_MULTIPLE, fileChooserParams.mode == FileChooserParams.MODE_OPEN_MULTIPLE)
                            val accepted = fileChooserParams.acceptTypes
                                .flatMap { it.split(",") }
                                .map { it.trim() }
                                .filter { it.isNotBlank() && it.contains("/") }
                                .distinct()
                            if (accepted.isNotEmpty()) putExtra(Intent.EXTRA_MIME_TYPES, accepted.toTypedArray())
                        }
                        filePicker.launch(intent)
                        true
                    } catch (e: Exception) {
                        pendingFileCallback = null
                        filePathCallback.onReceiveValue(null)
                        Toast.makeText(this@MainActivity, "Не удалось открыть выбор файлов.", Toast.LENGTH_SHORT).show()
                        false
                    }
                }

                override fun onPermissionRequest(request: PermissionRequest) {
                    // Camera, microphone and other WebView runtime permissions stay disabled.
                    request.deny()
                }
            }

            setDownloadListener(DownloadListener { url, userAgent, contentDisposition, mimeType, _ ->
                enqueueDownload(url, userAgent, contentDisposition, mimeType)
            })
        }

        CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setAcceptThirdPartyCookies(webView, false)
        }

    }

    private fun showWebScreen() {
        root.removeAllViews()
        root.addView(buildToolbar(), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(58)
        ))
        root.addView(progress, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(3)
        ))
        webView.visibility = View.VISIBLE
        root.addView(webView, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))
    }

    private fun buildToolbar(): View {
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), 0, dp(10), 0)
            setBackgroundColor(Color.rgb(22, 21, 35))
        }
        val title = TextView(this).apply {
            text = "TEAM HUB"
            textSize = 18f
            setTextColor(Color.WHITE)
            letterSpacing = 0.06f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        }
        val subtitle = TextView(this).apply {
            text = currentServerHost()
            textSize = 10f
            setTextColor(Color.rgb(185, 179, 201))
            maxLines = 1
        }
        val titleGroup = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            addView(title)
            addView(subtitle)
        }
        bar.addView(titleGroup, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f))
        bar.addView(toolbarButton("↻") { if (::webView.isInitialized) webView.reload() })
        bar.addView(toolbarButton("⚙") { showServerSettings() })
        return bar
    }

    private fun toolbarButton(label: String, action: () -> Unit): TextView {
        return TextView(this).apply {
            text = label
            textSize = 23f
            gravity = Gravity.CENTER
            setTextColor(Color.WHITE)
            isClickable = true
            isFocusable = true
            setPadding(dp(11), 0, dp(11), 0)
            setOnClickListener { action() }
        }
    }

    private fun showSetupScreen() {
        root.removeAllViews()
        root.addView(buildToolbar(), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(58)
        ))

        val scroll = ScrollView(this)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(24), dp(34), dp(24), dp(28))
        }
        val mark = TextView(this).apply {
            text = "✦"
            textSize = 52f
            gravity = Gravity.CENTER
            setTextColor(Color.rgb(196, 181, 253))
        }
        val heading = TextView(this).apply {
            text = "Подключим TEAM HUB"
            textSize = 25f
            setTextColor(Color.WHITE)
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            gravity = Gravity.CENTER
        }
        val description = TextView(this).apply {
            text = "Укажи адрес локального сервера, например http://127.0.0.1:5000."
            textSize = 14f
            setTextColor(Color.rgb(185, 179, 201))
            gravity = Gravity.CENTER
            setPadding(0, dp(12), 0, dp(22))
        }
        val field = EditText(this).apply {
            hint = "http://127.0.0.1:5000"
            setSingleLine(true)
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_URI
            setTextColor(Color.WHITE)
            setHintTextColor(Color.rgb(130, 124, 148))
            setPadding(dp(14), dp(14), dp(14), dp(14))
            setBackgroundColor(Color.rgb(32, 30, 49))
            if (currentServerUrl.isNotBlank()) setText(currentServerUrl.substringBefore("/miniapp"))
        }
        val save = Button(this).apply {
            text = "Подключиться"
            isAllCaps = false
            setTextColor(Color.WHITE)
            setBackgroundTintList(android.content.res.ColorStateList.valueOf(Color.rgb(124, 58, 237)))
            setOnClickListener {
                val normalized = normalizeServerUrl(field.text.toString())
                if (normalized == null) {
                    field.error = "Введи корректный адрес сервера"
                    return@setOnClickListener
                }
                currentServerUrl = normalized
                prefs.edit().putString(KEY_SERVER_URL, currentServerUrl).apply()
                hideKeyboard(field)
                showWebScreen()
                webView.loadUrl(currentServerUrl)
            }
        }
        val note = TextView(this).apply {
            text = "По умолчанию используется локальный сервер http://127.0.0.1:5000."
            textSize = 12f
            setTextColor(Color.rgb(139, 133, 158))
            gravity = Gravity.CENTER
            setPadding(0, dp(18), 0, 0)
        }
        content.addView(mark)
        content.addView(heading)
        content.addView(description)
        content.addView(field, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(54)))
        content.addView(save, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(52)).apply { topMargin = dp(14) })
        content.addView(note)
        scroll.addView(content)
        root.addView(scroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
    }

    private fun showServerSettings() {
        val input = EditText(this).apply {
            setSingleLine(true)
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_URI
            setText(currentServerUrl.substringBefore("/miniapp"))
            hint = "http://127.0.0.1:5000"
        }
        val padding = dp(22)
        val container = LinearLayout(this).apply {
            setPadding(padding, dp(8), padding, 0)
            addView(input, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(52)))
        }
        android.app.AlertDialog.Builder(this)
            .setTitle("Адрес TEAM HUB")
            .setMessage("Измени адрес сервера. Сохранённая сессия зависит от домена.")
            .setView(container)
            .setNegativeButton("Отмена", null)
            .setNeutralButton("Отключить") { _, _ ->
                prefs.edit().remove(KEY_SERVER_URL).apply()
                currentServerUrl = ""
                webView.stopLoading()
                webView.loadUrl("about:blank")
                showSetupScreen()
            }
            .setPositiveButton("Сохранить") { _, _ ->
                val normalized = normalizeServerUrl(input.text.toString())
                if (normalized == null) {
                    Toast.makeText(this, "Нужен корректный адрес сервера.", Toast.LENGTH_LONG).show()
                } else {
                    currentServerUrl = normalized
                    prefs.edit().putString(KEY_SERVER_URL, currentServerUrl).apply()
                    showWebScreen()
                    webView.loadUrl(currentServerUrl)
                }
            }
            .show()
    }

    private fun normalizeServerUrl(raw: String): String? {
        var value = raw.trim()
        if (value.isBlank()) return null
        if (!value.startsWith("https://", ignoreCase = true) && !value.startsWith("http://", ignoreCase = true)) {
            value = if (value.startsWith("localhost", ignoreCase = true) ||
                value.startsWith("127.0.0.1", ignoreCase = true)
            ) "http://$value" else "https://$value"
        }
        val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return null
        if (!uri.scheme.equals("https", ignoreCase = true) &&
            !uri.scheme.equals("http", ignoreCase = true)
        ) return null
        if (uri.host.isNullOrBlank() || uri.userInfo != null) return null
        val isLocalHttp =
            uri.scheme.equals("http", ignoreCase = true) &&
                (uri.host.equals("localhost", true) || uri.host == "127.0.0.1")
        val isHttps = uri.scheme.equals("https", ignoreCase = true)
        if (!isHttps && !isLocalHttp) return null
        val path = (uri.path ?: "").trimEnd('/')
        val finalPath = if (path.isBlank()) "/miniapp" else path
        return uri.buildUpon()
            .scheme(if (isHttps) "https" else "http")
            .path(finalPath)
            .clearQuery()
            .fragment(null)
            .build()
            .toString()
    }

    private fun isTrustedServerUri(uri: Uri): Boolean {
        val trusted = runCatching { Uri.parse(currentServerUrl) }.getOrNull() ?: return false
        return (uri.scheme.equals("https", true) || uri.scheme.equals("http", true)) &&
            uri.host.equals(trusted.host, true) &&
            (uri.port == -1 || trusted.port == -1 || uri.port == trusted.port)
    }

    private fun currentServerHost(): String {
        return runCatching { Uri.parse(currentServerUrl).host ?: "Сервер не настроен" }
            .getOrDefault("Сервер не настроен")
    }

    private fun openExternal(uri: Uri) {
        val scheme = uri.scheme?.lowercase().orEmpty()
        if (scheme !in setOf("https", "http", "mailto", "tel", "tg")) {
            Toast.makeText(this, "Ссылка не поддерживается приложением.", Toast.LENGTH_SHORT).show()
            return
        }
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri))
        } catch (_: Exception) {
            Toast.makeText(this, "Не найдено приложение для открытия ссылки.", Toast.LENGTH_SHORT).show()
        }
    }

    private fun enqueueDownload(url: String, userAgent: String, contentDisposition: String?, mimeType: String?) {
        val uri = runCatching { Uri.parse(url) }.getOrNull()
        if (uri == null || (!uri.scheme.equals("https", true) && !uri.scheme.equals("http", true))) {
            Toast.makeText(this, "Ссылка загрузки не поддерживается.", Toast.LENGTH_LONG).show()
            return
        }
        if (!isTrustedServerUri(uri)) {
            openExternal(uri)
            return
        }
        try {
            val filename = URLUtil.guessFileName(url, contentDisposition, mimeType)
                .replace(Regex("[^a-zA-Z0-9._() -]"), "_")
                .take(120)
            val request = DownloadManager.Request(uri).apply {
                setTitle(filename)
                setDescription("Загрузка из TEAM HUB")
                mimeType?.let { setMimeType(it) }
                setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, filename)
                addRequestHeader("User-Agent", userAgent)
                CookieManager.getInstance().getCookie(url)?.let { addRequestHeader("Cookie", it) }
            }
            val manager = getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
            manager.enqueue(request)
            Toast.makeText(this, "Загрузка добавлена. Файл появится в «Загрузках».", Toast.LENGTH_LONG).show()
        } catch (_: Exception) {
            Toast.makeText(this, "Не удалось начать загрузку файла.", Toast.LENGTH_LONG).show()
        }
    }

    private fun hideKeyboard(view: View) {
        val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager
        imm.hideSoftInputFromWindow(view.windowToken, 0)
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    override fun onPause() {
        if (::webView.isInitialized) webView.onPause()
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        if (::webView.isInitialized) webView.onResume()
    }

    override fun onDestroy() {
        pendingFileCallback?.onReceiveValue(null)
        pendingFileCallback = null
        if (::webView.isInitialized) {
            webView.stopLoading()
            webView.loadUrl("about:blank")
            webView.removeAllViews()
            webView.destroy()
        }
        super.onDestroy()
    }

    companion object {
        private const val PREFS_NAME = "teamhub_android_settings"
        private const val KEY_SERVER_URL = "server_url"
    }
}
