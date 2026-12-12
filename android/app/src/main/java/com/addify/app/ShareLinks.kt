package com.addify.app

import android.net.Uri

/* Picks the TikTok or Instagram link out of what another app shared. TikTok and Instagram send
   text/plain: the link alone, or words around it ("Check out this video https://vm.tiktok.com/...").

   This is a SIMPLER reading than ios/Addify/SharedInbox.swift shareLink(in:), which also handles
   links glued to the word before them, full-width hosts, percent-encoded hosts and backslashes.
   The clip shapes below are copied from SharedInbox.readLink so both apps agree on what a clip is.
   TODO(parity): port the remaining SharedInbox cases and run the iOS share fixtures against this. */
object ShareLinks {
    private val hostSet = setOf("vt.tiktok.com", "vm.tiktok.com", "tiktok.com", "instagram.com", "instagr.am")

    // A run of URL characters that names one of those hosts, with or without a scheme.
    private val candidate = Regex(
        """(?i)(?:https?://)?(?:[a-z0-9-]+\.)*(?:tiktok\.com|instagram\.com|instagr\.am)(?::\d{1,5})?(?:[/?#][^\s<>"'`{}|\\^]*)?"""
    )

    private val tiktokShort = Regex("""^/(?:t/)?[A-Za-z0-9]{5,16}/?$""")
    private val tiktokLong = listOf(
        Regex("""^/@[A-Za-z0-9_.\-]{0,64}/(?:video|photo)/[0-9]{6,25}/?$"""),
        Regex("""^/t/[A-Za-z0-9]{5,16}/?$"""),
        Regex("""^/v/[0-9]{6,25}(?:\.html)?/?$"""),
    )
    private val instagramClip = Regex("""^/(?:[A-Za-z0-9_.]{1,30}/)?(?:reel|reels|p|tv)/[A-Za-z0-9_-]{5,40}/?$""")

    /* The first clip in the text, else the first TikTok or Instagram page (the page then says
       "That link is a TikTok page, not a clip"), else null. */
    fun shareLink(text: String?): String? {
        if (text.isNullOrBlank()) return null
        var page: String? = null
        for (m in candidate.findAll(text)) {
            val link = withScheme(trim(m.value))
            val read = read(link) ?: continue
            if (read.second) return read.first
            if (page == null) page = read.first
        }
        return page
    }

    /* A TikTok or Instagram clip (not a profile or sound page), as SharedInbox.clipLink decides. */
    fun isClip(link: String): Boolean = read(link)?.second == true

    /* Same test as SharedInbox.isScannable: the hosts the app opens for at all. */
    fun isScannable(url: String): Boolean {
        val u = url.lowercase()
        return "tiktok.com" in u || "instagram.com" in u || "instagr.am" in u
    }

    /* (link, isClip) for a TikTok or Instagram link, else null. */
    private fun read(link: String): Pair<String, Boolean>? {
        val uri = Uri.parse(link)
        var host = uri.host?.lowercase() ?: return null
        if (host.startsWith("www.")) host = host.removePrefix("www.") else if (host.startsWith("m.")) host = host.removePrefix("m.")
        if (host !in hostSet) return null
        val path = uri.encodedPath ?: ""
        val clip = when (host) {
            "vt.tiktok.com", "vm.tiktok.com" -> tiktokShort.matches(path)
            "tiktok.com" -> tiktokLong.any { it.matches(path) }
            else -> instagramClip.matches(path)
        }
        // instagr.am clips go over as www.instagram.com, as SharedInbox.readLink does.
        if (clip && host == "instagr.am") {
            val q = uri.encodedQuery?.let { "?$it" } ?: ""
            return Pair("https://www.instagram.com$path$q", true)
        }
        return Pair(link, clip)
    }

    // Trailing punctuation a sentence puts after a link.
    private fun trim(s: String): String = s.trimEnd('.', ',', ';', ':', '!', '?', ')', ']', '}', '\'', '"', '>')

    private fun withScheme(s: String): String =
        if (s.startsWith("http://", true) || s.startsWith("https://", true)) s else "https://$s"
}
