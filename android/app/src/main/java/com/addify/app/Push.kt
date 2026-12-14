package com.addify.app

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import com.google.firebase.messaging.FirebaseMessaging
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/* Push, the Android side of ios/Addify/Push.swift (same message, same reply). Roham + Konnor,
   Sun 13 Dec 2026: "we'll notify you when the exact edit is found". Server side: engine/push.py.

   Page -> 'addifyPush' (through NativeShim, engine origin only):
     {type:'arm', pn:'n'+32 hex, url:<clip link>, ask:Boolean, leave:Boolean}
         -> {"ok":true} or {"ok":false,"why":"denied"|"not asked"|"no token"|"net"|"http 409"|"push off"}
         Android 13+ asks for POST_NOTIFICATIONS only when `ask` (the user tapped "Go back to
         scrolling"), never at launch. leave: after arming, open the clip's own link so Android
         hands it to TikTok or Instagram.
     {type:'status'} -> "authorized" | "denied" | "notDetermined"
     {type:'pending'} -> the notification tap that opened the app, once: {"pn":..,"url":..} or null
   A tapped notification opens MainActivity with the message's data ("pn", "url") as intent extras.

   FIREBASE. There is no Firebase project yet, so there is no google-services.json and no Google
   Services plugin. The app starts Firebase itself from four values in
   ~/.addify-keys/fcm.properties (appId, apiKey, projectId, senderId), compiled in as BuildConfig
   fields. Without them BuildConfig.PUSH_ENABLED is false: ADDIFY_NATIVE has no `push` key, the
   page never offers the button, Firebase is never started and no token is ever made.
   Auto-init is off in the manifest, so a token exists only after a user asks for a notification. */
object AddifyPush {
    const val PROTOCOL = 1
    val enabled: Boolean get() = BuildConfig.PUSH_ENABLED

    private val pool = Executors.newSingleThreadExecutor()
    private val pnRe = Regex("^n[a-f0-9]{32}$")
    @Volatile private var started = false
    private var pending: Triple<String, String, Long>? = null

    /* Asks POST_NOTIFICATIONS for arm(); MainActivity owns the launcher. */
    var askPermission: ((done: (Boolean) -> Unit) -> Unit)? = null

    fun validPN(s: String) = pnRe.matches(s)

    fun clipUri(s: String): Uri? {
        val u = try { Uri.parse(s) } catch (e: Exception) { return null }
        if (u.scheme?.lowercase() != "https" || u.userInfo != null) return null
        val h = u.host?.lowercase() ?: return null
        val ok = listOf("tiktok.com", "instagram.com").any { h == it || h.endsWith(".$it") }
        return if (ok) u else null
    }

    private fun start(ctx: Context): Boolean {
        if (!enabled) return false
        if (started) return true
        synchronized(this) {
            if (!started) {
                if (FirebaseApp.getApps(ctx).isEmpty()) {
                    val opts = FirebaseOptions.Builder()
                        .setApplicationId(BuildConfig.FCM_APP_ID)
                        .setApiKey(BuildConfig.FCM_API_KEY)
                        .setProjectId(BuildConfig.FCM_PROJECT_ID)
                        .setGcmSenderId(BuildConfig.FCM_SENDER_ID)
                        .build()
                    FirebaseApp.initializeApp(ctx.applicationContext, opts)
                }
                started = true
            }
        }
        return true
    }

    private fun allowed(ctx: Context): Boolean {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            return false
        }
        return NotificationManagerCompat.from(ctx).areNotificationsEnabled()
    }

    fun status(ctx: Context): String {
        if (allowed(ctx)) return "authorized"
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            return "notDetermined"
        }
        return "denied"
    }

    /* The page's message. `reply` posts back on the UI thread (MainActivity.onPageMessage). */
    fun handle(act: Activity, body: JSONObject?, reply: (Any?, String?) -> Unit) {
        when (body?.optString("type")) {
            "status" -> reply(status(act), null)
            "pending" -> reply(takePending(), null)
            "arm" -> arm(act, body, reply)
            else -> reply(null, "bad message")
        }
    }

    private fun arm(act: Activity, body: JSONObject, reply: (Any?, String?) -> Unit) {
        val pn = body.optString("pn")
        if (!validPN(pn)) { reply(null, "bad message"); return }
        if (!start(act)) { reply(JSONObject().put("ok", false).put("why", "push off").toString(), null); return }
        val ask = body.optBoolean("ask", false)
        val leave = body.optBoolean("leave", false)
        val clip = clipUri(body.optString("url"))
        val afterPermission: (Boolean) -> Unit = { ok ->
            if (!ok) {
                reply(JSONObject().put("ok", false).put("why", if (ask) "denied" else "not asked").toString(), null)
            } else {
                token { tok ->
                    if (tok == null) {
                        reply(JSONObject().put("ok", false).put("why", "no token").toString(), null)
                    } else {
                        pool.execute {
                            val r = post(JSONObject().put("pn", pn).put("token", tok).put("platform", "android")
                                .put("env", "production"))
                            act.runOnUiThread {
                                if (r.optBoolean("ok") && leave && clip != null) {
                                    try {
                                        act.startActivity(Intent(Intent.ACTION_VIEW, clip).addCategory(Intent.CATEGORY_BROWSABLE))
                                    } catch (e: Exception) { /* no app and no browser: stay */ }
                                }
                                reply(r.toString(), null)
                            }
                        }
                    }
                }
            }
        }
        when {
            allowed(act) -> afterPermission(true)
            !ask -> afterPermission(false)
            Build.VERSION.SDK_INT >= 33 && status(act) == "notDetermined" ->
                askPermission?.invoke { granted -> afterPermission(granted && allowed(act)) } ?: afterPermission(false)
            else -> afterPermission(false)          // turned off in Settings: the page says so
        }
    }

    private fun token(done: (String?) -> Unit) {
        try {
            FirebaseMessaging.getInstance().token.addOnCompleteListener { t ->
                done(if (t.isSuccessful) t.result else null)
            }
        } catch (e: Exception) {
            done(null)
        }
    }

    /* POST /push/arm on the compiled-in engine. The token is never logged. */
    private fun post(body: JSONObject): JSONObject {
        return try {
            val url = URL(EngineConfig.base.buildUpon().path("/push/arm").build().toString())
            val c = url.openConnection() as HttpURLConnection
            c.requestMethod = "POST"
            c.connectTimeout = 10000
            c.readTimeout = 10000
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json")
            c.outputStream.use { it.write(body.toString().toByteArray()) }
            val st = c.responseCode
            c.disconnect()
            if (st == 200) JSONObject().put("ok", true) else JSONObject().put("ok", false).put("why", "http $st")
        } catch (e: Exception) {
            JSONObject().put("ok", false).put("why", "net")
        }
    }

    // ---------- a tapped notification ----------

    /* MainActivity.onCreate / onNewIntent. True when the intent was a tapped Addify notification. */
    fun fromIntent(intent: Intent?): Boolean {
        val pn = intent?.getStringExtra("pn") ?: return false
        val url = intent.getStringExtra("url") ?: return false
        if (!validPN(pn) || clipUri(url) == null) return false
        pending = Triple(pn, url, System.currentTimeMillis())
        intent.removeExtra("pn")
        intent.removeExtra("url")
        return true
    }

    /* For evaluateJavascript on a page that is up; null when nothing is pending. */
    fun openScript(): String? {
        val p = pending ?: return null
        val o = JSONObject().put("pn", p.first).put("url", p.second)
        return "window.addifyPushOpen ? window.addifyPushOpen($o) === true : false"
    }

    fun delivered() { pending = null }

    fun takePending(): String? {
        val p = pending ?: return null
        pending = null
        if (System.currentTimeMillis() - p.third > 600_000) return null
        return JSONObject().put("pn", p.first).put("url", p.second).toString()
    }
}
