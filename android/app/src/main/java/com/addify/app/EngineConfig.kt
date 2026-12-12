package com.addify.app

import android.net.Uri

/* The Android side of ios/Addify/EngineConfig.swift: one compiled-in engine address, which
   origins may talk to the native side, and which pages stay inside the web view. */
object EngineConfig {
    val base: Uri = Uri.parse(BuildConfig.ENGINE_BASE)

    /* WebViewCompat origin rules: only the engine page gets the bridge object and the shim. */
    val originRules: Set<String> = setOf(BuildConfig.ENGINE_BASE)

    /* Same as EngineConfig.appPagePaths on iOS: the paths that serve the app itself. */
    private val appPagePaths = setOf("", "/", "/index.html", "/crate.html", "/share")

    /* Same as EngineConfig.legalPaths on iOS. These open over the app, not inside it. */
    private val legalPaths = setOf("/privacy", "/privacy.html", "/support", "/support.html", "/terms", "/terms.html")

    fun isTrusted(uri: Uri?): Boolean {
        if (uri == null) return false
        val scheme = uri.scheme?.lowercase() ?: return false
        val host = uri.host?.lowercase() ?: return false
        val port = if (uri.port == -1) 443 else uri.port
        return scheme == base.scheme && host == base.host?.lowercase() && port == 443
    }

    fun isAppPage(uri: Uri?): Boolean = isTrusted(uri) && (uri?.path ?: "") in appPagePaths

    /* Legal and support pages: a legal path on the engine, or anything on support.addify.app. */
    fun isLegalPage(uri: Uri?): Boolean {
        if (uri == null) return false
        if (uri.scheme?.lowercase() != "https") return false
        if (uri.host?.lowercase() == "support.addify.app") return true
        return isTrusted(uri) && (uri.path ?: "") in legalPaths
    }

    /* Hosts the main frame may show besides the engine: Spotify's PKCE sign-in navigates the page
       itself there and back with ?code= (EngineWebView.swift staysInside). */
    fun staysInside(uri: Uri): Boolean {
        if (isLegalPage(uri)) return false
        if (isTrusted(uri)) return true
        val host = uri.host?.lowercase() ?: return true
        return host == "accounts.spotify.com" || host == "api.spotify.com"
    }

    /* <engine>/share?url=<link>, the page's own share landing. A '+' goes as %2B so the page's
       URLSearchParams does not read it as a space (same fix as iOS shareURL). */
    fun shareUrl(link: String): String =
        base.buildUpon().path("/share").encodedQuery("url=" + Uri.encode(link).replace("+", "%2B")).build().toString()
}
