package com.addify.app

import android.Manifest
import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Message
import android.provider.Settings
import android.util.Log
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.browser.customtabs.CustomTabColorSchemeParams
import androidx.browser.customtabs.CustomTabsIntent
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.lifecycleScope
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject
import java.io.File
import java.util.UUID

/* The whole Android app: one WebView showing the same engine page the iPhone app shows
   (https://addify.app), plus the native pieces the page asks for. The iOS counterparts are
   ios/Addify/EngineWebView.swift (web view, navigation rules, mic grant, handlers) and
   ios/Addify/EngineBridge.swift (handing a shared link to the page). */
class MainActivity : AppCompatActivity() {

    private lateinit var container: FrameLayout
    private lateinit var webView: WebView
    private lateinit var overlay: LinearLayout
    private lateinit var overlayText: TextView
    private lateinit var store: AddifyStore
    private val prefs by lazy { getSharedPreferences("addify", MODE_PRIVATE) }

    /* True once an app page (/, /share, ...) on the engine has finished loading. */
    private var pageReady = false
    private var pageLoading = false
    /* Set when the main-frame load failed, so its onPageFinished (WebView still calls it, for its
       own error page) does not count as the page arriving. */
    private var loadFailed = false
    /* The shared link no page has yet (EngineBridge.swift share.waiting). */
    private var pendingLink: String? = null
    private var lastDelivered: String? = null
    private var lastDeliveredAt = 0L
    /* The last engine page the main frame loaded, so Try again reloads exactly that page. */
    private var lastEngineUrl: String? = null

    /* Listen mode: the page's getUserMedia request, held while the disclosure and the system
       prompt are up. */
    private var pendingMic: PermissionRequest? = null
    private val micLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val r = pendingMic
        pendingMic = null
        if (r != null) {
            if (granted) r.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) else r.deny()
        }
    }

    /* PUSH (Push.kt): Android 13+ notification permission, asked only from "Go back to scrolling". */
    private var pendingNotif: ((Boolean) -> Unit)? = null
    private val notifLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val f = pendingNotif
        pendingNotif = null
        f?.invoke(granted)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        MetaEvents.start(application)        // Meta SDK: a no-op unless the build has meta.properties keys
        store = AddifyStore(this, lifecycleScope, { this.takeIf { !isFinishing && !isDestroyed } }, { entitlementsChanged() })
        buildViews()
        setUpWebView()
        AddifyPush.askPermission = { done ->
            if (Build.VERSION.SDK_INT >= 33) {
                pendingNotif = done
                notifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            } else done(true)
        }
        AddifyPush.fromIntent(intent)        // a tapped notification that launched the app (the page asks for it)

        /* Back: first whatever the page has open (the paywall, the player, a scan, a result or another tab goes
           back to Home, as the page's own back chevron does), then the web view's history, then out of the app. */
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (overlay.visibility == View.VISIBLE || !pageReady) { historyOrExit(); return }
                webView.evaluateJavascript(NativeShim.BACK) { v ->
                    if (v == "\"page\"") return@evaluateJavascript
                    historyOrExit()
                }
            }

            private fun historyOrExit() {
                if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                    isEnabled = true
                }
            }
        })

        if (savedInstanceState != null) {
            // Back after the WebView renderer died (onRenderProcessGone -> recreate()).
            pendingLink = savedInstanceState.getString(STATE_PENDING)
            lastEngineUrl = savedInstanceState.getString(STATE_LAST_URL)
            if (pendingLink != null) loadShare() else webView.loadUrl(lastEngineUrl ?: EngineConfig.base.toString())
        } else {
            val link = linkFrom(intent)
            if (link != null) {
                pendingLink = link
                loadShare()
            } else {
                webView.loadUrl(EngineConfig.base.toString())
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (AddifyPush.fromIntent(intent)) { deliverPush(); return }
        linkFrom(intent)?.let { deliver(it) }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(STATE_PENDING, pendingLink)
        outState.putString(STATE_LAST_URL, lastEngineUrl)
    }

    override fun onResume() {
        super.onResume()
        webView.onResume()
    }

    override fun onPause() {
        webView.onPause()
        super.onPause()
    }

    override fun onDestroy() {
        (webView.parent as? ViewGroup)?.removeView(webView)
        webView.destroy()
        store.end()
        super.onDestroy()
    }

    // ---------- views ----------

    private fun buildViews() {
        container = FrameLayout(this)
        container.setBackgroundColor(ContextCompat.getColor(this, R.color.ground_dark))
        webView = WebView(this)
        webView.setBackgroundColor(ContextCompat.getColor(this, R.color.ground_dark))
        container.addView(webView, FrameLayout.LayoutParams(MATCH, MATCH))

        overlay = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(ContextCompat.getColor(this@MainActivity, R.color.ground_dark))
            visibility = View.GONE
            setPadding(64, 64, 64, 64)
        }
        val title = TextView(this).apply {
            setText(R.string.unreachable_title)
            setTextColor(Color.WHITE)
            textSize = 20f
            gravity = Gravity.CENTER
        }
        overlayText = TextView(this).apply {
            setTextColor(Color.parseColor("#B3FFFFFF"))
            textSize = 15f
            gravity = Gravity.CENTER
            setPadding(0, 24, 0, 32)
        }
        val retry = Button(this).apply {
            setText(R.string.try_again)
            setOnClickListener { retry() }
        }
        overlay.addView(title)
        overlay.addView(overlayText)
        overlay.addView(retry)
        container.addView(overlay, FrameLayout.LayoutParams(MATCH, MATCH))
        setContentView(container)

        /* Target SDK 35+ is edge to edge. The page reads env(safe-area-inset-*), which Android
           WebView does not fill for the system bars, so the bars and the keyboard are kept off
           the page with padding instead. TODO(insets): pass the insets to the page as CSS
           variables if the design needs true edge to edge. */
        ViewCompat.setOnApplyWindowInsetsListener(container) { v, insets ->
            val b = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            WindowInsetsCompat.CONSUMED
        }
    }

    // ---------- web view ----------

    @SuppressLint("SetJavaScriptEnabled")
    private fun setUpWebView() {
        val s = webView.settings
        s.javaScriptEnabled = true
        s.domStorageEnabled = true                  // the library and the Spotify token live in localStorage
        s.mediaPlaybackRequiresUserGesture = false  // iOS: mediaTypesRequiringUserActionForPlayback = []
        s.setSupportMultipleWindows(true)           // target=_blank and window.open reach onCreateWindow
        s.javaScriptCanOpenWindowsAutomatically = true
        s.allowFileAccess = false
        s.allowContentAccess = false
        /* The page detects the app by ADDIFY_NATIVE and by its user agent token (crate.html: /Addify(-iOS|-Android)?\//). */
        InstagramFetch.noteWebViewAgent(s.userAgentString)   // its Chrome version, for the phone fetch agent
        s.userAgentString = s.userAgentString + " Addify-Android/" + BuildConfig.VERSION_NAME

        val bridged = WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) &&
            WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)
        if (bridged) {
            WebViewCompat.addWebMessageListener(webView, "addifyAndroid", EngineConfig.originRules) {
                    _, message, sourceOrigin, _, replyProxy ->
                onPageMessage(message, sourceOrigin, replyProxy)
            }
            WebViewCompat.addDocumentStartJavaScript(
                webView,
                NativeShim.script(BuildConfig.VERSION_NAME, BuildConfig.STORE_ENABLED),
                EngineConfig.originRules,
            )
        } else {
            /* A WebView too old for either API: the page runs as it does in a browser (no
               paywall, no native share sheet). TODO: decide whether to ask for a WebView update. */
            Log.w(TAG, "WebView lacks WEB_MESSAGE_LISTENER or DOCUMENT_START_SCRIPT; running without the bridge")
        }

        webView.webViewClient = EngineClient()
        webView.webChromeClient = EngineChrome()
    }

    private inner class EngineClient : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val uri = request.url
            val scheme = uri.scheme?.lowercase() ?: ""
            /* An embedded player (YouTube, SoundCloud) loading in its own frame stays in the page.
               It only leaves the app for a tap inside it (EngineWebView.swift decidePolicyFor). */
            if (!request.isForMainFrame) {
                if (scheme in FRAME_SCHEMES) return false
                if (request.hasGesture()) openExternal(uri)
                return true
            }
            if (scheme == "http" || scheme == "https") {
                if (EngineConfig.staysInside(uri)) return false
                /* While the error screen covers the page, an address that redirects elsewhere (a
                   captive portal) is a failed load, not a reason to open the browser. */
                if (overlay.visibility == View.VISIBLE) {
                    showUnreachable(offline = false)
                    return true
                }
                if (EngineConfig.isLegalPage(uri)) openLegal(uri) else openExternal(uri)
                return true
            }
            if (scheme in FRAME_SCHEMES) return false
            // spotify:, intent:, youtube: and friends belong to the OS.
            openExternal(uri)
            return true
        }

        override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
            pageReady = false
            pageLoading = true
            loadFailed = false
            val uri = url?.let(Uri::parse)
            if (EngineConfig.isTrusted(uri)) lastEngineUrl = url
        }

        override fun onPageFinished(view: WebView, url: String?) {
            pageLoading = false
            pageReady = !loadFailed && EngineConfig.isAppPage(url?.let(Uri::parse))
            if (pageReady) {
                overlay.visibility = View.GONE
                flushPending()
            }
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (!request.isForMainFrame) return
            val offline = error.errorCode == ERROR_HOST_LOOKUP || error.errorCode == ERROR_CONNECT ||
                error.errorCode == ERROR_TIMEOUT
            showUnreachable(offline)
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, errorResponse: WebResourceResponse) {
            /* Caddy answers an empty 502 while the engine restarts (EngineWebView.swift SERVER ERRORS). */
            if (request.isForMainFrame && EngineConfig.isTrusted(request.url) && errorResponse.statusCode >= 400) {
                showUnreachable(offline = false)
            }
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            /* The renderer died or was killed for memory. This WebView is unusable now: rebuild
               the activity (onDestroy drops this WebView), which reopens the held share or the
               last engine page. */
            recreate()
            return true
        }
    }

    private inner class EngineChrome : WebChromeClient() {
        /* Listen mode. Only the engine page may use the mic, and only after the in-app
           disclosure and the system prompt (Play User Data policy, Prominent Disclosure). */
        override fun onPermissionRequest(request: PermissionRequest) {
            runOnUiThread {
                val wantsMic = PermissionRequest.RESOURCE_AUDIO_CAPTURE in request.resources
                if (!wantsMic || !EngineConfig.isTrusted(request.origin)) {
                    request.deny()
                    return@runOnUiThread
                }
                if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.RECORD_AUDIO) ==
                    PackageManager.PERMISSION_GRANTED
                ) {
                    request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                } else {
                    askForMic(request)
                }
            }
        }

        override fun onPermissionRequestCanceled(request: PermissionRequest) {
            if (pendingMic == request) pendingMic = null
        }

        /* target=_blank and window.open: a throwaway WebView catches the first URL and it goes
           through the same rules as a tap (EngineWebView.swift createWebViewWith). */
        override fun onCreateWindow(view: WebView, isDialog: Boolean, isUserGesture: Boolean, resultMsg: Message): Boolean {
            val catcher = WebView(this@MainActivity)
            catcher.webViewClient = object : WebViewClient() {
                private var done = false
                private fun route(uri: Uri) {
                    if (done) return
                    done = true
                    if (EngineConfig.isLegalPage(uri)) openLegal(uri)
                    else if (EngineConfig.staysInside(uri)) webView.loadUrl(uri.toString())
                    else openExternal(uri)
                    catcher.post { catcher.destroy() }
                }
                override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest): Boolean {
                    route(r.url)
                    return true
                }
                override fun onPageStarted(v: WebView, url: String?, favicon: android.graphics.Bitmap?) {
                    url?.let { route(Uri.parse(it)) }
                }
            }
            (resultMsg.obj as WebView.WebViewTransport).webView = catcher
            resultMsg.sendToTarget()
            return true
        }
    }

    // ---------- the error screen ----------

    private fun showUnreachable(offline: Boolean) {
        pageReady = false
        loadFailed = true
        overlayText.setText(if (offline) R.string.unreachable_offline else R.string.unreachable_server)
        overlay.visibility = View.VISIBLE
    }

    private fun retry() {
        overlay.visibility = View.GONE
        if (pendingLink != null) loadShare() else webView.loadUrl(lastEngineUrl ?: EngineConfig.base.toString())
    }

    // ---------- shared links (EngineBridge.swift deliver / flushPending) ----------

    private fun linkFrom(intent: Intent?): String? {
        if (intent == null) return null
        /* Reopened from Recents after Android ended the app: the share that first opened it comes back with
           this flag. It was scanned then, so it is not scanned again. */
        if ((intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) return null
        val text: String? = when (intent.action) {
            Intent.ACTION_SEND -> intent.getStringExtra(Intent.EXTRA_TEXT)
                ?: intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()
            Intent.ACTION_VIEW -> intent.data?.takeIf { it.scheme == "addify" && it.host == "scan" }?.getQueryParameter("url")
            else -> null
        }
        if (text == null) return null
        val link = ShareLinks.shareLink(text)
        if (link == null || !ShareLinks.isScannable(link)) {
            // Words from SharedInbox.swift's isScannable note.
            Toast.makeText(this, "That does not look like a TikTok or Instagram link.", Toast.LENGTH_LONG).show()
            return null
        }
        return link
    }

    /* One share can arrive twice (a re-sent intent); the same link inside 5 s is the same share. */
    private fun deliver(link: String) {
        val now = System.currentTimeMillis()
        if (link == lastDelivered && now - lastDeliveredAt < 5000) return
        lastDelivered = link
        lastDeliveredAt = now
        pendingLink = link
        flushPending()
    }

    /* The page is up: call run(link). Otherwise open <engine>/share?url=, the page's own share landing. */
    private fun flushPending() {
        val link = pendingLink ?: return
        if (overlay.visibility == View.VISIBLE) { retry(); return }
        if (!pageReady) {
            if (!pageLoading) loadShare()   // a load in progress calls back here from onPageFinished
            return
        }
        webView.evaluateJavascript(NativeShim.runScan(link)) { v ->
            if (pendingLink != link) return@evaluateJavascript
            when (v) {
                "true", "\"over\"" -> pendingLink = null   // started, queued, or handled (paywall, not a clip)
                else -> notAClipOrLoad(link)                // busy: a scan is running
            }
        }
    }

    /* CHAOS-R9-01 on iOS: a non-clip link must not restart a running scan; the page says what it is. */
    private fun notAClipOrLoad(link: String) {
        if (ShareLinks.isClip(link)) { loadShare(); return }
        webView.evaluateJavascript(NativeShim.notAClip(link)) { v ->
            if (pendingLink != link) return@evaluateJavascript
            if (v == "true") pendingLink = null else loadShare()
        }
    }

    private fun loadShare() {
        val link = pendingLink ?: return
        // The share page takes the link from its own URL, so the app lets go of it here.
        // TODO(parity): iOS holds it until the page posts a result (PendingShare / HeldShare) so a
        // reload after a crash or a kill restarts the scan; port that if testers lose shares.
        pendingLink = null
        pageReady = false
        val url = EngineConfig.shareUrl(link)
        lastEngineUrl = url
        webView.loadUrl(url)
    }

    // ---------- messages from the page ----------

    private fun onPageMessage(message: WebMessageCompat, sourceOrigin: Uri, replyProxy: JavaScriptReplyProxy) {
        /* The listener is origin-locked already; this is the same test once more, as iOS
           checks isTrustedEngineFrame in every handler. */
        if (!EngineConfig.isTrusted(sourceOrigin)) return
        val m = try { JSONObject(message.data ?: return) } catch (e: Exception) { return }
        val id = m.optInt("id")
        val body = m.optJSONObject("body")
        val reply: (Any?, String?) -> Unit = { value, error ->
            val out = JSONObject().put("id", id)
            if (error != null) out.put("error", error) else out.put("value", value ?: JSONObject.NULL)
            runOnUiThread { replyProxy.postMessage(out.toString()) }
        }
        when (m.optString("h")) {
            "addify" -> onAddify(body)
            "addifyStore" -> store.handle(body, reply)
            "addifyIG" -> InstagramFetch.handle(body, reply)     // phone fetch (engine/phone_fetch.py)
            "addifyPush" -> AddifyPush.handle(this, body, reply)  // one notification for a hunt the user left (engine/push.py)
            "exportFinds" -> exportFinds(body, reply)
            "openSettings" -> openAppSettings(reply)
            else -> reply(null, "bad message")
        }
    }

    /* The fire-and-forget handler: theme, screen, share, result. */
    private fun onAddify(body: JSONObject?) {
        val d = body ?: return
        when (d.optString("type")) {
            "theme" -> applyTheme(d.optString("theme") == "light")
            "screen" -> Log.d(TAG, "screen ${d.optString("from")} -> ${d.optString("to")}")
            "share" -> shareSheet(d.optString("url"), d.optString("text"), d.optString("title"))
            "result" -> {
                // iOS: success haptic plus a native "Match found" toast (ResultToast.swift).
                // TODO(result): a native banner with the song line if the page alone is not enough.
                val c = if (Build.VERSION.SDK_INT >= 30) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.VIRTUAL_KEY
                webView.performHapticFeedback(c)
            }
        }
    }

    private fun applyTheme(light: Boolean) {
        val color = ContextCompat.getColor(this, if (light) R.color.ground_light else R.color.ground_dark)
        container.setBackgroundColor(color)
        WindowInsetsControllerCompat(window, container).apply {
            isAppearanceLightStatusBars = light
            isAppearanceLightNavigationBars = light
        }
    }

    /* The song's share button: the real Android share sheet (WebView has no navigator.share). */
    private fun shareSheet(url: String, text: String, title: String) {
        val body = listOf(text, url).filter { it.isNotBlank() }.joinToString("\n")
        if (body.isBlank()) return
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, body)
            if (title.isNotBlank()) putExtra(Intent.EXTRA_SUBJECT, title)
        }
        startActivity(Intent.createChooser(send, null))
    }

    /* exportFinds: {filename, mimeType, text} -> a file in the share sheet, as ExportFindsHandler on iOS. */
    private fun exportFinds(body: JSONObject?, reply: (Any?, String?) -> Unit) {
        if (body == null || !body.has("text")) { reply(null, "bad message"); return }
        val text = body.optString("text")
        val bytes = text.toByteArray(Charsets.UTF_8)
        if (bytes.size > 5 * 1024 * 1024) { reply(null, "too large"); return }
        try {
            val root = File(cacheDir, "exports")
            root.deleteRecursively()   // the last export's sheet is long closed
            val dir = File(root, UUID.randomUUID().toString()).apply { mkdirs() }
            val file = File(dir, safeFileName(body.optString("filename", ""), body.optString("mimeType", "")))
            file.writeBytes(bytes)
            val uri = FileProvider.getUriForFile(this, "$packageName.files", file)
            val send = Intent(Intent.ACTION_SEND).apply {
                type = body.optString("mimeType", "").ifBlank { "text/plain" }
                putExtra(Intent.EXTRA_STREAM, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivity(Intent.createChooser(send, null))
            reply(JSONObject().put("ok", true), null)
        } catch (e: Exception) {
            reply(null, "write failed")
        }
    }

    /* ExportFindsHandler.fileName, simplified: no separators, no leading dots, 80 characters, an extension. */
    private fun safeFileName(raw: String, mime: String): String {
        val cleaned = raw.replace(Regex("""[/\\:\u0000\r\n\p{Cntrl}]"""), "-").trim()
        val dot = cleaned.lastIndexOf('.')
        var base = if (dot > 0) cleaned.substring(0, dot) else cleaned
        var ext = if (dot > 0) cleaned.substring(dot + 1) else ""
        base = base.trimStart('.').take(80).ifBlank { "addify-finds" }
        if (ext.isBlank() || ext.length > 10) {
            ext = android.webkit.MimeTypeMap.getSingleton().getExtensionFromMimeType(mime) ?: "txt"
        }
        return "$base.$ext"
    }

    /* openSettings: Addify's own page in system Settings, where the mic switch is. */
    private fun openAppSettings(reply: (Any?, String?) -> Unit) {
        try {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))
            reply(JSONObject().put("ok", true), null)
        } catch (e: ActivityNotFoundException) {
            reply(null, "cannot open")
        }
    }

    /* PUSH: a tapped notification while the app runs. A page that is up opens it at once; one still loading asks
       for it when it boots ({type:'pending'}). */
    private fun deliverPush() {
        if (!pageReady) return
        val js = AddifyPush.openScript() ?: return
        webView.evaluateJavascript(js) { v -> if (v == "true") AddifyPush.delivered() }
    }

    /* Called by the store when a purchase lands that the page did not wait on (a pending purchase completing). */
    fun entitlementsChanged() {
        if (pageReady) webView.evaluateJavascript(NativeShim.ENTITLEMENTS_EVENT, null)
    }

    // ---------- the mic ----------

    private fun askForMic(request: PermissionRequest) {
        pendingMic?.deny()
        pendingMic = request
        /* Denied twice ("don't ask again"): Android will not show its prompt, so the page gets the
           denial at once and shows its own "Turn it on in Settings" with the Open Settings button. */
        val askedBefore = prefs.getBoolean(KEY_MIC_ASKED, false)
        if (askedBefore && !shouldShowRequestPermissionRationale(Manifest.permission.RECORD_AUDIO)) {
            pendingMic = null
            request.deny()
            return
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.mic_disclosure_title)
            .setMessage(R.string.mic_disclosure_body)
            .setCancelable(false)
            .setPositiveButton(R.string.mic_disclosure_continue) { _, _ ->
                prefs.edit().putBoolean(KEY_MIC_ASKED, true).apply()
                micLauncher.launch(Manifest.permission.RECORD_AUDIO)
            }
            .setNegativeButton(R.string.mic_disclosure_cancel) { _, _ ->
                if (pendingMic == request) pendingMic = null
                request.deny()
            }
            .show()
    }

    // ---------- leaving the app ----------

    /* Privacy, Terms and Support open in a Custom Tab over the app, so closing it returns exactly where the
       user was (iOS opens them in a Safari view for the same reason). No browser with Custom Tabs: the browser. */
    private fun openLegal(uri: Uri) {
        try {
            val ground = ContextCompat.getColor(this, R.color.ground_dark)
            CustomTabsIntent.Builder()
                .setDefaultColorSchemeParams(CustomTabColorSchemeParams.Builder().setToolbarColor(ground).build())
                .setColorScheme(CustomTabsIntent.COLOR_SCHEME_DARK)
                .setShowTitle(true)
                .build()
                .launchUrl(this, uri)
        } catch (e: ActivityNotFoundException) {
            openExternal(uri)
        }
    }

    /* Spotify, YouTube, Apple Music and SoundCloud links open their app if installed, else the browser. */
    private fun openExternal(uri: Uri) {
        val intent = if (uri.scheme.equals("intent", ignoreCase = true)) {
            try {
                Intent.parseUri(uri.toString(), Intent.URI_INTENT_SCHEME).apply {
                    addCategory(Intent.CATEGORY_BROWSABLE)
                    component = null
                    selector = null
                }
            } catch (e: Exception) {
                return
            }
        } else {
            Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE)
        }
        try {
            startActivity(intent)
        } catch (e: ActivityNotFoundException) {
            intent.getStringExtra("browser_fallback_url")?.let { fb ->
                try { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(fb)).addCategory(Intent.CATEGORY_BROWSABLE)) } catch (_: Exception) {}
            }
        }
    }

    private companion object {
        const val TAG = "Addify"
        const val MATCH = ViewGroup.LayoutParams.MATCH_PARENT
        const val STATE_PENDING = "pendingLink"
        const val STATE_LAST_URL = "lastEngineUrl"
        const val KEY_MIC_ASKED = "mic_asked"
        val FRAME_SCHEMES = setOf("http", "https", "about", "blob", "data")
    }
}
