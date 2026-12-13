package com.addify.app

import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.io.InputStream
import java.math.BigInteger
import java.net.HttpCookie
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.Executors

/* Phone fetch, the Android side of ios/Addify/InstagramFetch.swift (same message, same reply).

   The engine names the song from the reel's audio and used to read the reel's public embed page
   from its own server address, which Instagram slows down in bursts. This build reads the same
   public page on the phone's own connection and the page hands the engine what it found: the
   video link on Instagram's CDN, the music credit and the caption. The engine checks it, downloads
   the video itself, and reads the reel on its own if the phone does not answer within a few
   seconds. Server side: engine/phone_fetch.py.

   crate.html calls window.webkit.messageHandlers.addifyIG.postMessage({type:'fetch', code, v, doc})
   (NativeShim forwards it here, origin-locked to the engine). We GET the logged-out embed page; if it
   withholds the video (licensed music), the logged-out GraphQL query instagram.com's own public post
   page asks. The reply is one JSON string:
     {"v":1,"ok":true,"code":..,"via":"embed"|"graphql","sm":{..},"pi":{..},"ms":..,"embed_st":..}
     {"v":1,"ok":false,"code":..,"why":"login"|"http 429"|"none"|"gated"|"fail"|..,"ms":..}

   NO LOGIN: no account and no stored cookies. The anonymous visitor cookies the embed page sets are
   kept in a local map for the one GraphQL request that follows and dropped with it; the WebView's
   cookies are never read. NOTHING IS DOWNLOADED: two small text answers, never the video. */
object InstagramFetch {
    const val PROTOCOL = 1
    private const val APP_ID = "936619743392459"
    private const val DEFAULT_DOC = "27130156389949648"
    private const val FRIENDLY = "PolarisLoggedOutDesktopWWWPostRootContentQuery"
    private const val TIMEOUT_MS = 3500
    private const val MAX_BODY = 2 * 1024 * 1024
    private const val ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    private val LSD = Regex("""\["LSD",\[\],\{"token":"([^"]+)"""")
    private val pool = Executors.newFixedThreadPool(2)

    /* The Chrome major version of this phone's WebView, for a normal Chrome-on-Android agent. */
    @Volatile private var chromeMajor = "131"

    fun noteWebViewAgent(ua: String?) {
        Regex("""Chrome/(\d{2,4})\.""").find(ua ?: "")?.let { chromeMajor = it.groupValues[1] }
    }

    /* The reduced user agent Chrome on Android sends (UA reduction: "Android 10; K"). */
    val userAgent: String
        get() = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) " +
            "Chrome/$chromeMajor.0.0.0 Mobile Safari/537.36"

    fun validCode(code: String): Boolean =
        code.isNotEmpty() && code.length <= 28 && code.all { ALPHABET.indexOf(it) >= 0 }

    private fun validDoc(doc: String): Boolean = doc.length in 5..25 && doc.all { it in '0'..'9' }

    fun mediaId(code: String): String? {
        var v = BigInteger.ZERO
        val b64 = BigInteger.valueOf(64)
        for (c in code) {
            val i = ALPHABET.indexOf(c)
            if (i < 0) return null
            v = v.multiply(b64).add(BigInteger.valueOf(i.toLong()))
        }
        return if (v.bitLength() <= 63) v.toString() else null
    }

    /* The page's message. Answers on a worker thread; `reply` posts back on the UI thread. */
    fun handle(body: JSONObject?, reply: (Any?, String?) -> Unit) {
        val code = (body?.opt("code") as? String) ?: ""
        if (body?.opt("type") != "fetch" || !validCode(code)) {
            reply(null, "bad message")
            return
        }
        val doc = (body.opt("doc") as? String) ?: ""
        pool.execute {
            val out = try {
                read(code, doc)
            } catch (e: Exception) {
                JSONObject().put("v", PROTOCOL).put("ok", false).put("code", code).put("why", "error").toString()
            }
            reply(out, null)
        }
    }

    fun read(code: String, doc: String): String {
        val t0 = System.currentTimeMillis()
        val out = JSONObject().put("v", PROTOCOL).put("code", code)
        fun done(vararg kv: Pair<String, Any>): String {
            for ((k, v) in kv) out.put(k, v)
            out.put("ms", System.currentTimeMillis() - t0)
            return out.toString()
        }
        val ua = userAgent
        val cookies = LinkedHashMap<String, String>()

        // 1. the embed page
        val e = request("https://www.instagram.com/reel/$code/embed/captioned/", ua, null, null, cookies)
            ?: return done("ok" to false, "why" to "net")
        out.put("embed_st", e.status)
        if (e.finalUrl.contains("/accounts/login")) return done("ok" to false, "why" to "login")
        if (e.status != 200) return done("ok" to false, "why" to "http ${e.status}")
        val html = e.body
        val lsd = LSD.find(html)?.groupValues?.get(1)
        var sm: JSONObject? = null
        jsonStringField(html, "\"contextJSON\":\"")?.let { raw ->
            try {
                val inner = JSONTokener("\"" + raw + "\"").nextValue() as? String
                val media = JSONObject(inner ?: "").optJSONObject("gql_data")?.optJSONObject("shortcode_media")
                if (media != null && media.length() > 0) sm = trimEmbed(media)
            } catch (_: Exception) {
            }
        }
        val embedVideo = sm?.opt("video_url") as? String
        if (!embedVideo.isNullOrEmpty()) return done("ok" to true, "via" to "embed", "sm" to sm!!)

        // 2. the embed withheld the video: the logged-out GraphQL query, same visitor cookies
        val mid = mediaId(code) ?: return done("ok" to false, "why" to "fail")
        val form = mutableListOf(
            "fb_api_caller_class" to "RelayModern", "fb_api_req_friendly_name" to FRIENDLY,
            "server_timestamps" to "true", "doc_id" to (if (validDoc(doc)) doc else DEFAULT_DOC),
            "variables" to "{\"media_id\":\"$mid\"}")
        val hdr = linkedMapOf(
            "X-IG-App-ID" to APP_ID, "X-ASBD-ID" to "359341", "X-IG-WWW-Claim" to "0",
            "Origin" to "https://www.instagram.com", "Accept" to "*/*",
            "X-FB-Friendly-Name" to FRIENDLY, "X-Requested-With" to "XMLHttpRequest",
            "Content-Type" to "application/x-www-form-urlencoded",
            "Referer" to "https://www.instagram.com/reel/$code/")
        if (lsd != null) {
            hdr["X-FB-LSD"] = lsd
            form.add("lsd" to lsd)
        }
        val post = form.joinToString("&") { URLEncoder.encode(it.first, "UTF-8") + "=" + URLEncoder.encode(it.second, "UTF-8") }
        val g = request("https://www.instagram.com/api/graphql", ua, hdr, post, cookies)
            ?: return done("ok" to false, "why" to "net")
        out.put("gql_st", g.status)
        if (g.finalUrl.contains("/accounts/login")) return done("ok" to false, "why" to "login")
        val j = try { JSONObject(g.body) } catch (_: Exception) { null }
        if (j == null || !j.has("data")) return done("ok" to false, "why" to "fail")
        val media = j.optJSONObject("data")?.optJSONObject("xig_polaris_media")
            ?: return done("ok" to false, "why" to "none")
        val pi = media.optJSONObject("if_not_gated_logged_out")
            ?: return done("ok" to false, "why" to "gated")
        out.put("pi", trimProduct(pi))
        sm?.let { out.put("sm", it) }          // the embed still carries the music credit
        return done("ok" to true, "via" to "graphql")
    }

    // ---------- HTTP ----------

    private class Answer(val status: Int, val finalUrl: String, val body: String)

    private fun request(url: String, ua: String, headers: Map<String, String>?, form: String?,
                        cookies: MutableMap<String, String>): Answer? {
        var c: HttpURLConnection? = null
        return try {
            c = URL(url).openConnection() as HttpURLConnection
            c.connectTimeout = TIMEOUT_MS
            c.readTimeout = TIMEOUT_MS
            c.instanceFollowRedirects = true
            c.useCaches = false
            c.setRequestProperty("User-Agent", ua)
            c.setRequestProperty("Accept-Language", "en-US,en;q=0.9")
            if (headers == null) {
                c.setRequestProperty("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
            } else {
                for ((k, v) in headers) c.setRequestProperty(k, v)
            }
            if (cookies.isNotEmpty()) {
                c.setRequestProperty("Cookie", cookies.entries.joinToString("; ") { it.key + "=" + it.value })
            }
            if (form != null) {
                c.requestMethod = "POST"
                c.doOutput = true
                c.outputStream.use { it.write(form.toByteArray(Charsets.UTF_8)) }
            }
            val status = c.responseCode
            for (h in c.headerFields["Set-Cookie"] ?: c.headerFields["set-cookie"] ?: emptyList()) {
                try {
                    for (k in HttpCookie.parse(h)) cookies[k.name] = k.value
                } catch (_: Exception) {
                }
            }
            val stream: InputStream? = if (status in 200..399) c.inputStream else c.errorStream
            Answer(status, c.url.toString(), stream?.use { readCapped(it) } ?: "")
        } catch (_: Exception) {
            null
        } finally {
            c?.disconnect()
        }
    }

    private fun readCapped(s: InputStream): String {
        val buf = java.io.ByteArrayOutputStream()
        val chunk = ByteArray(32 * 1024)
        while (buf.size() < MAX_BODY) {
            val n = s.read(chunk)
            if (n < 0) break
            buf.write(chunk, 0, n)
        }
        return buf.toString("UTF-8")
    }

    // ---------- cutting Instagram's objects down to what the engine reads ----------

    private fun cut(v: Any?, n: Int): String? = (v as? String)?.let { if (it.length > n) it.substring(0, n) else it }

    private fun str(v: Any?): String? = when (v) {
        null, JSONObject.NULL -> null
        is String -> v
        is Number, is Boolean -> v.toString()
        else -> null
    }

    private fun trimEmbed(m: JSONObject): JSONObject {
        val o = JSONObject()
        str(m.opt("id"))?.let { o.put("id", it) }
        for (k in listOf("shortcode", "video_url", "display_url", "thumbnail_src", "product_type", "__typename")) {
            cut(m.opt(k), 4096)?.let { o.put(k, it) }
        }
        (m.opt("is_video") as? Boolean)?.let { o.put("is_video", it) }
        (m.optJSONObject("owner")?.opt("username") as? String)?.let { o.put("owner", JSONObject().put("username", it)) }
        val mi = m.optJSONObject("clips_music_attribution_info")
        if (mi != null) {
            val x = JSONObject()
            for (k in listOf("artist_name", "song_name")) cut(mi.opt(k), 300)?.let { x.put(k, it) }
            str(mi.opt("audio_id"))?.let { x.put("audio_id", it) }
            for (k in listOf("uses_original_audio", "should_mute_audio")) (mi.opt(k) as? Boolean)?.let { x.put(k, it) }
            o.put("clips_music_attribution_info", x)
        } else {
            o.put("clips_music_attribution_info", JSONObject.NULL)   // withheld logged out: unknown to the engine
        }
        val text = m.optJSONObject("edge_media_to_caption")?.optJSONArray("edges")
            ?.optJSONObject(0)?.optJSONObject("node")?.opt("text")
        cut(text, 300)?.let {
            o.put("edge_media_to_caption", JSONObject().put("edges",
                JSONArray().put(JSONObject().put("node", JSONObject().put("text", it)))))
        }
        cut(m.opt("accessibility_caption"), 300)?.let { o.put("accessibility_caption", it) }
        return o
    }

    private fun firstVideo(vv: JSONArray?): JSONArray? {
        val u = vv?.optJSONObject(0)?.opt("url") as? String ?: return null
        return JSONArray().put(JSONObject().put("url", u))
    }

    private fun trimProduct(p: JSONObject): JSONObject {
        val o = JSONObject()
        str(p.opt("pk"))?.let { o.put("pk", it) }
        str(p.opt("id"))?.let { o.put("id", it) }
        cut(p.opt("code"), 64)?.let { o.put("code", it) }
        (p.opt("media_type") as? Int)?.let { o.put("media_type", it) }
        (p.opt("has_audio") as? Boolean)?.let { o.put("has_audio", it) }
        firstVideo(p.optJSONArray("video_versions"))?.let { o.put("video_versions", it) }
        p.optJSONArray("carousel_media")?.let { items ->
            val a = JSONArray()
            for (i in 0 until minOf(items.length(), 20)) {
                val it = items.optJSONObject(i) ?: continue
                val c = JSONObject()
                (it.opt("has_audio") as? Boolean)?.let { v -> c.put("has_audio", v) }
                (it.opt("media_type") as? Int)?.let { v -> c.put("media_type", v) }
                firstVideo(it.optJSONArray("video_versions"))?.let { v -> c.put("video_versions", v) }
                a.put(c)
            }
            o.put("carousel_media", a)
        }
        (p.optJSONObject("user")?.opt("username") as? String)?.let { o.put("user", JSONObject().put("username", it)) }
        (p.optJSONObject("image_versions2")?.optJSONArray("candidates")?.optJSONObject(0)?.opt("url") as? String)?.let {
            o.put("image_versions2", JSONObject().put("candidates", JSONArray().put(JSONObject().put("url", it))))
        }
        cut(p.optJSONObject("caption")?.opt("text"), 300)?.let { o.put("caption", JSONObject().put("text", it)) }
        return o
    }

    /* The raw value of a JSON string field inside an HTML page, escapes kept (ig.py
       _extract_json_string): from just after `key` up to the first unescaped quote. */
    fun jsonStringField(text: String, key: String): String? {
        var i = text.indexOf(key)
        if (i < 0) return null
        i += key.length
        val sb = StringBuilder()
        while (i < text.length) {
            val c = text[i]
            if (c == '\\') {
                sb.append(text, i, minOf(i + 2, text.length))
                i += 2
                continue
            }
            if (c == '"') return sb.toString()
            sb.append(c)
            i++
        }
        return null
    }
}
