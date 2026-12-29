import SwiftUI
import WebKit
import StoreKit
import SafariServices
import UniformTypeIdentifiers
import Security

/* ---------- the web view ----------
   This is where the app stops being a wrapper. Every delegate method below exists because
   a plain WKWebView gets it wrong for crate.html:
   - target=_blank / window.open (every Preview, Spotify, Apple Music, SoundCloud and edit
     link on the page) is silently dropped unless createWebViewWith hands it to the OS.
   - Spotify's PKCE login navigates the page itself to accounts.spotify.com and back with
     ?code=; if that is bounced to Safari the code never returns to the page.
   - The play triangles embed YouTube / SoundCloud players as iframes. Those are sub-frame
     loads and must stay in the page; treating them like links threw users out to YouTube.
   - getUserMedia (listen mode) re-prompts on every scan unless the delegate grants it.
   - A non-persistent data store would wipe the Spotify token and the library (both in
     localStorage) on every launch. */
struct EngineWebView: UIViewRepresentable {
    @ObservedObject var bridge: EngineBridge

    func makeCoordinator() -> Coordinator { Coordinator(bridge: bridge) }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .default()          // persistent: Spotify token + library live in localStorage
        cfg.allowsInlineMediaPlayback = true
        cfg.mediaTypesRequiringUserActionForPlayback = []
        /* WebKit puts this after "(KHTML, like Gecko) ", replacing its default "Mobile/15E148".
           Keep that token and add ours, so the agent reads
           Mozilla/5.0 (iPhone; CPU iPhone OS <v> like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Addify/<version>
           and never carries a "Safari" token. */
        cfg.applicationNameForUserAgent = Coordinator.userAgentApplicationName(default: cfg.applicationNameForUserAgent)

        let ucc = WKUserContentController()
        /* Lets the page know it is inside the app (feature-detect with window.ADDIFY_NATIVE).
           Injected at document start so it exists before any page script runs.
           shazamkit: this build can answer the engine's Shazam probes on the phone
           (ShazamProbe.swift). igfetch: this build can read a public Instagram reel on the
           phone (InstagramFetch.swift). push: this build can arm one notification for a long hunt
           the user leaves (Push.swift). The page uses each only when the engine also says so.
           1.2: redeem: this build can open Apple's own "redeem a code" sheet. att: iOS has not asked the
           tracking question on this phone yet, so the page says when the first run is over (MetaEvents). */
        let flag = "window.ADDIFY_NATIVE={platform:'ios',version:'\(Coordinator.appVersion)',share:true,shazamkit:\(ShazamProbe.protocolVersion),igfetch:\(InstagramFetch.protocolVersion),push:\(PushCenterInfo.protocolVersion),store:1,redeem:1,att:\(MetaEvents.wantsTracking ? 1 : 0)};"
        ucc.addUserScript(WKUserScript(source: flag, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        ucc.addUserScript(WKUserScript(source: Coordinator.themeScript, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        ucc.addUserScript(WKUserScript(source: Coordinator.screenScript, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        ucc.add(context.coordinator, name: "addify")
        ucc.addScriptMessageHandler(ShazamKitHandler(), contentWorld: .page, name: ShazamKitHandler.name)
        ucc.addScriptMessageHandler(InstagramFetchHandler(), contentWorld: .page, name: InstagramFetchHandler.name)
        ucc.addScriptMessageHandler(PushHandler(), contentWorld: .page, name: PushHandler.name)
        ucc.addScriptMessageHandler(StoreKitHandler(), contentWorld: .page, name: StoreKitHandler.name)
        ucc.addScriptMessageHandler(ExportFindsHandler(bridge: bridge), contentWorld: .page, name: ExportFindsHandler.name)
        ucc.addScriptMessageHandler(OpenSettingsHandler(), contentWorld: .page, name: OpenSettingsHandler.name)
        AddifyStore.shared.bridge = bridge
        AddifyStore.shared.start()
        cfg.userContentController = ucc

        let wv = WKWebView(frame: .zero, configuration: cfg)
        wv.navigationDelegate = context.coordinator
        wv.uiDelegate = context.coordinator
        wv.allowsBackForwardNavigationGestures = false
        wv.scrollView.contentInsetAdjustmentBehavior = .never   // the page manages its own safe areas
        wv.isOpaque = false
        wv.backgroundColor = UIColor(red: 0.090, green: 0.078, blue: 0.122, alpha: 1)   // #17141F, the page ground, so launch never flashes a second black
        bridge.webView = wv
        PushCenter.shared.webView = wv          // a tapped notification reaches the page through it
        bridge.openPage = { [weak coordinator = context.coordinator, weak wv] url in
            guard let c = coordinator, let wv = wv else { return }
            c.open(url, in: wv)
        }
        bridge.cancelReloads = { [weak coordinator = context.coordinator, weak wv] in
            guard let c = coordinator, let wv = wv else { return }
            c.cancelReloads(wv)
        }
        bridge.mainLoad = { [weak coordinator = context.coordinator, weak wv] in
            guard let c = coordinator, let wv = wv else { return (false, false) }
            return (wv.isLoading, wv.isLoading && c.mainFrameAnswered)
        }
        bridge.closeSheets = { [weak coordinator = context.coordinator, weak wv] done in
            guard let c = coordinator, let wv = wv else { done(); return }
            c.closeSheets(over: wv, then: done)
        }
        context.coordinator.boot(wv)
        return wv
    }

    func updateUIView(_ wv: WKWebView, context: Context) {
        /* NATIVE-R6-09 (build 31): while the loading or error screen covers the page, VoiceOver can't
           reach the page (or what is left of an old one) underneath. */
        wv.accessibilityElementsHidden = bridge.booting || bridge.unreachable
        if context.coordinator.seenReloadToken != bridge.reloadToken {
            context.coordinator.seenReloadToken = bridge.reloadToken
            context.coordinator.boot(wv)
        }
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        let bridge: EngineBridge
        var seenReloadToken = 0
        /* CALL-RETRY: quiet reloads spent on the current page load (see failed()). */
        var quietRetries = 0
        /* BUILD 19: the host load() last asked for, and how many times a failed load was moved
           to a newer engine address (see failed()). */
        var loadedHost: String?
        var hostSwitches = 0
        /* SERVER ERRORS: automatic reloads spent after an engine page answered 5xx or empty (see
           mainFrameFailed), and a counter that cancels the ones still waiting when a new boot
           starts or a page loads. */
        var autoRetries = 0
        var retryGeneration = 0
        /* Set when this code itself cancelled a main-frame load, so the WebKit error that the
           cancel produces (102, frame load interrupted) is not shown as a second failure. */
        var ownCancel = false
        /* The last engine page the main frame was allowed to load (a share, the stale-shell
           reload and Spotify's return included), so a failure can reload exactly that page. */
        var lastEngineURL: URL?
        /* Only the newest boot loads: two quick Try again taps must not start two page loads. */
        var bootGeneration = 0
        /* The page's alert or confirm that is up, answered the way its Cancel (or OK, for an alert)
           would answer it. closeSheets uses it; nil once answered. */
        var dialogAnswer: (() -> Void)?
        /* The #app check in flight (checkAppPage). A new main-frame load, a failed load or the
           check's own answer moves it on, and an answer for an older check is dropped. */
        var appCheck = 0
        /* NATIVE-R9-01 (build 34): the main-frame load running now has its response (allowed in decidePolicyFor
           navigationResponse) or has committed, so the page is arriving and the loading screen's Try again keeps
           it (EngineBridge tryAgainLoading). False again when a main-frame load starts, fails, is stopped here or
           counts as loaded. */
        var mainFrameAnswered = false

        init(bridge: EngineBridge) { self.bridge = bridge }

        /* NATIVE-R6-06 (build 31): reports the theme the page shows (data-theme on <html>, which the
           page always sets) when it loads and whenever it changes, so the status bar can follow it.
           Only the engine's own page is listened to (userContentController). */
        static let themeScript = "(function(){var w=window.webkit,h=w&&w.messageHandlers&&w.messageHandlers.addify,r=document.documentElement;"
            + "if(!h||!r)return;var last='';function send(){var t=r.getAttribute('data-theme')==='light'?'light':'dark';"
            + "if(t===last)return;last=t;try{h.postMessage({type:'theme',theme:t});}catch(e){}}send();"
            + "try{new MutationObserver(send).observe(r,{attributes:true,attributeFilter:['data-theme']});}catch(e){}})();"

        /* NATIVE-R7-05 (build 32): reports each change of the page's screen (#app's data-state) with the
           screen it left, so a shared link whose scan the user left is let go at once (EngineBridge
           screenChanged), not only when the app leaves the foreground. Only the engine's own page is
           listened to (userContentController).
           NATIVE-R8-01 (build 33): and the Addify+ paywall (#paywall, which the page adds to <body> and shows
           and hides with its hidden attribute) each time it opens, as a change to 'paywall'. At 0 free scans
           a shared clip opens it while #app stays on Home, so this is the only word that the share is over. */
        static let screenScript = "(function(){var w=window.webkit,h=w&&w.messageHandlers&&w.messageHandlers.addify,"
            + "a=document.getElementById('app');if(!h||!a)return;var last=a.getAttribute('data-state');"
            + "try{new MutationObserver(function(){var s=a.getAttribute('data-state');if(s===last&&s!=='scanning')return;"
            + "var f=last;last=s;try{h.postMessage({type:'screen',from:f,to:s});}catch(e){}})"
            + ".observe(a,{attributes:true,attributeFilter:['data-state']});}catch(e){}"
            + "var pw=false;function paywall(){var p=document.getElementById('paywall'),o=!!p&&!p.hidden;if(o===pw)return;pw=o;"
            + "if(o)try{h.postMessage({type:'screen',from:a.getAttribute('data-state'),to:'paywall'});}catch(e){}}"
            + "try{new MutationObserver(paywall).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden']});}catch(e){}"
            + "paywall();})();"

        /* NATIVE-R6-02 (build 31): a share arrived. Whatever this app presented over the page goes away
           first, so the scan, its banner and its haptic are not hidden behind it: an alert or confirm is
           answered as Cancel would answer it (so the page's script goes on), then the Safari view, a
           share sheet or the alert itself is dismissed. `done` runs once nothing is left over the page. */
        func closeSheets(over wv: WKWebView, then done: @escaping () -> Void) {
            if let answer = dialogAnswer { dialogAnswer = nil; answer() }
            #if DEBUG
            if bridge.showSettings { done(); return }   // the Debug address form is SwiftUI's own sheet
            #endif
            guard let base = baseController(of: wv), let shown = base.presentedViewController,
                  !shown.isBeingDismissed else { done(); return }
            base.dismiss(animated: true, completion: done)
        }

        static var appVersion: String {
            (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "0"
        }

        /* WebKit's own token (Mobile/15E148 on iOS) followed by Addify/<CFBundleShortVersionString>.
           Anything else WebKit might put in its default is dropped, and so is any Safari token. */
        static func userAgentApplicationName(default def: String?) -> String {
            let mobile = (def ?? "").split(separator: " ")
                .first { $0.hasPrefix("Mobile/") && !$0.localizedCaseInsensitiveContains("safari") }
                .map(String.init) ?? "Mobile/15E148"
            return "\(mobile) Addify/\(appVersion)"
        }

        /* Every launch, every Try again and every reload after WebKit killed the page starts here,
           under the native loading screen. NATIVE-B-R5-01 (build 30): with one compiled-in address
           (this build) the page load starts at once; a health check first could not change which
           page loads, and a /health that stalled held it back 14 s. With more than one (lab copies),
           BUILD 20's check runs first: all known addresses at once (6 s, then once more with 8 s),
           and the first that answers loads (EngineConfig beginLaunch). Either way the page load is
           the final word and failed() decides what the user sees. afterCrash: WebKit killed the
           page (load). */
        func boot(_ wv: WKWebView, afterCrash: Bool = false) {
            bridge.booting = true
            bridge.holdShares = true
            hostSwitches = 0
            autoRetries = 0
            cancelReloads(wv)
            bootGeneration += 1
            let generation = bootGeneration
            EngineConfig.beginLaunch { [weak self, weak wv] in
                guard let self = self, let wv = wv, generation == self.bootGeneration else { return }
                self.load(wv, afterCrash: afterCrash)
            }
        }

        /* BUILD 30: a launch check, Try again and a return to the app start over. The automatic and
           quiet reloads still waiting are cancelled, an #app check still waiting is dropped, and a
           main-frame load that is running is stopped (its -999 is not a failure: see failed()), so
           none of them can finish later, take a held share's link and leave this launch check to
           open Home over it. */
        func cancelReloads(_ wv: WKWebView) {
            retryGeneration += 1
            appCheck += 1
            mainFrameAnswered = false
            if wv.isLoading { wv.stopLoading() }
        }

        /* afterCrash: a reload after WebKit killed the page, which counts against a held share's
           limit (PendingShare.maxCrashReloads), so a share page that kills WebKit every time cannot
           reload forever. Launch checks and moves to another address do not count. */
        func load(_ wv: WKWebView, afterCrash: Bool = false) {
            /* A share that arrived during the launch check opens on the address it chose, through
               the page's own share landing, as a share always did when the page was not up. BUILD 30:
               the share stays held until its scan is over, so every later launch check (Try again,
               a return to the app, a reload after WebKit killed the page) opens it again instead of
               Home (PendingShare). */
            bridge.holdShares = false
            self.open(bridge.launchURL(afterCrash: afterCrash), in: wv)
        }

        /* Every main-frame engine load this code starts (a launch, a share, a move to another
           address), but not the automatic and quiet reloads of a failed load, which keep their
           counters. A reload still waiting from an earlier failure is cancelled, so loads never
           stack. */
        func open(_ url: URL, in wv: WKWebView) {
            bridge.pageReady = false
            quietRetries = 0
            ownCancel = false
            retryGeneration += 1
            loadedHost = url.host?.lowercased()
            var req = URLRequest(url: url)
            req.cachePolicy = .reloadIgnoringLocalCacheData   // the build stamp must be current or the stale-shell guard loops
            req.timeoutInterval = Self.mainFrameTimeout
            wv.load(req)
        }

        /* BUILD 20: 20 s, not WebKit's 60 s, so a stalled address hands over to the next one in
           seconds. NATIVE-R7-02 (build 32): with one compiled-in address (this build) there is no next
           one, and the 20 s cap only cut off a page whose first byte took longer, every reload too, so
           the app could never open on a slow network. With one address the main-frame load gets
           WebKit's own 60 s, under the loading screen, whose Try again shows after 8 s (BootView). */
        static var mainFrameTimeout: TimeInterval { EngineConfig.addressIsFixed ? 60 : 20 }

        /* Hosts allowed to render INSIDE the web view as the main page. Everything else opens
           in the OS, except the legal and support pages, which open in a Safari view over the app
           (BUILD 30, EngineConfig.opensInSafariView). Embedded players (sub-frames) are decided
           separately in decidePolicyFor. */
        private func staysInside(_ url: URL) -> Bool {
            guard let host = url.host?.lowercased() else { return true }   // about:blank etc.
            if EngineConfig.opensInSafariView(url) { return false }
            if EngineConfig.isTrusted(url) { return true }
            return host == "accounts.spotify.com" || host == "api.spotify.com"
        }

        /* Any compiled-in engine address, not just the one held right now: the page that loaded
           is the truth, whichever address answered the launch check first. */
        private func isEngineOrigin(_ url: URL?) -> Bool {
            EngineConfig.isTrusted(url)
        }

        // MARK: navigation

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url else { decisionHandler(.allow); return }
            let scheme = url.scheme?.lowercased() ?? ""
            /* A player the page embedded is a SUB-frame loading, not the page leaving. Every
               play triangle on the result screen inserts an iframe (youtube-nocookie.com or
               w.soundcloud.com), and each iframe load comes through here. Before this check
               those loads fell into the host test below and were handed to the OS, so the
               tap threw Konnor out to YouTube (09-25 09:08 and 10:38) instead of playing in
               the card. Apple: targetFrame is nil for a new window, so only real frames of
               this page match. Main-frame loads, target=_blank taps and a frame that tries
               to navigate the whole page still go through the link-out rules below, so
               tapping the title, the arrow or the YouTube logo inside the player still
               opens YouTube. */
            if let frame = action.targetFrame, !frame.isMainFrame {
                if scheme == "http" || scheme == "https" || scheme == "about" || scheme == "blob" || scheme == "data" {
                    decisionHandler(.allow)
                    return
                }
                /* An embed trying an app scheme (youtube:, vnd.youtube:) inside its own frame
                   only leaves the app when the user actually tapped a link in it. */
                if action.navigationType == .linkActivated { bridge.openExternal(url) }
                decisionHandler(.cancel)
                return
            }
            if scheme == "http" || scheme == "https" {
                if staysInside(url) {
                    if isEngineOrigin(url) { lastEngineURL = url }
                    decisionHandler(.allow)
                    return
                }
                /* While a native screen covers the page (loading, or the error screen and its
                   automatic reloads), the main frame only loads engine pages, and nobody can tap a
                   link. An address that redirects anywhere else (a parked domain, a captive portal)
                   is a failed load: show the error screen, never Safari with the loading screen
                   left up and nothing loading behind it. */
                if bridge.booting || bridge.unreachable {
                    ownCancel = true
                    decisionHandler(.cancel)
                    mainFrameFailed(retry: lastEngineURL ?? EngineConfig.baseURL)
                    return
                }
                /* A tap on Privacy policy, Support, Terms of Use or Privacy Policy (in place or
                   target=_blank, which arrives here first with no target frame), or a script
                   sending the page there. */
                if EngineConfig.opensInSafariView(url) {
                    /* The page stays as it is: a WebKit error for this cancel is not a failed load. */
                    if action.targetFrame != nil { ownCancel = true }
                    decisionHandler(.cancel)
                    presentSafariView(url, over: webView)
                    return
                }
                bridge.openExternal(url)
                decisionHandler(.cancel)
                return
            }
            if scheme == "about" || scheme == "blob" || scheme == "data" { decisionHandler(.allow); return }
            /* spotify:, music:, soundcloud: and friends: the OS owns these. */
            bridge.openExternal(url)
            decisionHandler(.cancel)
        }

        /* SERVER ERRORS (2026-10-31). While the engine restarts, Caddy answers the page with an
           empty 502, and WebKit reports an HTTP error page as a finished load: a blank screen with
           nothing to tap. A 4xx is the same failure with words on it ("404 page not found" as the
           whole screen, 2026-11-12). A main-frame engine response outside 200-299, or one with an
           empty body, is cancelled here and handled as a failed load (mainFrameFailed). */
        func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            guard navigationResponse.isForMainFrame,
                  let http = navigationResponse.response as? HTTPURLResponse,
                  let url = http.url, isEngineOrigin(url),
                  !(200...299).contains(http.statusCode) || http.expectedContentLength == 0 else {
                decisionHandler(.allow)
                if navigationResponse.isForMainFrame { mainFrameAnswered = true }
                return
            }
            ownCancel = true
            decisionHandler(.cancel)
            mainFrameFailed(retry: url)
        }

        /* A new main-frame load makes any #app check still waiting about a page that is going away. */
        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
            appCheck += 1
            mainFrameAnswered = false
        }

        /* NATIVE-R9-01 (build 34): the main frame's page has started to arrive. */
        func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
            mainFrameAnswered = true
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            ownCancel = false
            guard let url = webView.url, isEngineOrigin(url) else {
                bridge.pageReady = false
                return
            }
            /* The app page (/, /share) counts as loaded only once it holds the app: see checkAppPage. */
            if EngineConfig.isAppPage(url) {
                checkAppPage(webView, url: url)
                return
            }
            pageLoaded()
            /* A response without a Content-Length can still be empty, and an empty engine page is
               the same outage as a 5xx. If the document that just finished has nothing in it, it
               is handled as a failed load. */
            webView.evaluateJavaScript(Self.contentProbe) { [weak self, weak webView] value, _ in
                guard let self = self, let wv = webView, !wv.isLoading,
                      let n = value as? NSNumber, n.intValue == 0,
                      let u = wv.url, self.isEngineOrigin(u) else { return }
                self.mainFrameFailed(retry: u)
            }
        }

        /* An engine page is up: the native screens go, the automatic reloads still waiting are
           cancelled and a share that waited for the page is handed over. */
        private func pageLoaded() {
            mainFrameAnswered = false
            bridge.pageReady = true
            quietRetries = 0
            autoRetries = 0
            retryGeneration += 1
            bridge.unreachable = false
            bridge.offline = false
            bridge.booting = false
            bridge.engineLoaded()
        }

        /* Characters inside <head> and <body>; 0 only for an empty document. Used on the engine's
           other pages (/privacy, /support, /terms), which have no #app. */
        static let contentProbe = "(function(){var d=document,h=d.head,b=d.body;return ((h&&h.innerHTML.trim().length)||0)+((b&&b.innerHTML.trim().length)||0);})()"

        /* 2026-11-12: a 200 can still carry something that is not the app (a document cut off
           before the app's markup, a text page). When the app page finishes, this asks the page
           whether #app exists, and only an explicit false is a failed load (mainFrameFailed: the
           error screen and the same automatic reloads). An evaluation error, or no answer within
           appCheckTimeout, counts as loaded, so a working app never lands on the error screen
           because the check itself went wrong. Whatever native screen covers the page (loading,
           or the error screen during automatic reloads) stays up until the check answers, so a
           broken page is never shown and it does not reset the reload backoff. */
        static let appProbe = "document.getElementById('app')!==null"
        static let appCheckTimeout: TimeInterval = 3

        private func checkAppPage(_ wv: WKWebView, url: URL) {
            appCheck += 1
            let check = appCheck
            let settle: (Bool) -> Void = { [weak self] hasApp in
                guard let self = self, check == self.appCheck else { return }
                self.appCheck += 1      // answered: the probe or the timer, whichever comes second, is a no-op
                if hasApp { self.pageLoaded() } else { self.mainFrameFailed(retry: url) }
            }
            wv.evaluateJavaScript(Self.appProbe) { value, error in
                settle(!(error == nil && (value as? Bool) == false))
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + Self.appCheckTimeout) { settle(true) }
        }

        /* The native error screen (UnreachableView, whose Try again runs a fresh launch check),
           then the same page reloaded on its own 2, 4, 8 and 16 s later, so an engine restart
           heals without a tap. A new boot or a page that loads cancels the reloads still waiting.
           Network errors keep their own path (failed()). */
        static let autoRetryDelays: [TimeInterval] = [2, 4, 8, 16]

        private func mainFrameFailed(retry url: URL) {
            appCheck += 1
            bridge.pageReady = false
            bridge.booting = false
            bridge.offline = false
            bridge.unreachable = true
            scheduleAutoRetry(url)
        }

        /* REVIEWER RUNS 2026-11-12: network failures (no answer, DNS, timeouts) used to stop on
           the error screen until a tap. Both launch rejections were a network that failed at
           first, so they now get the same quiet reloads at 2, 4, 8 and 16 s as a failed page. */
        private func scheduleAutoRetry(_ url: URL) {
            guard autoRetries < Self.autoRetryDelays.count else { return }
            let delay = Self.autoRetryDelays[autoRetries]
            autoRetries += 1
            let generation = retryGeneration
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
                guard let self = self, generation == self.retryGeneration, self.bridge.unreachable,
                      let wv = self.bridge.webView else { return }
                self.ownCancel = false
                /* A share still held is what the user is waiting for: its page, whatever failed. */
                var req = URLRequest(url: self.bridge.retryURL(url))
                req.cachePolicy = .reloadIgnoringLocalCacheData
                req.timeoutInterval = Self.mainFrameTimeout
                wv.load(req)
            }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            failed(error, in: webView)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            failed(error, in: webView)
        }

        /* CALL-RETRY 2026-10-08 (Konnor, Alex call 42:14: "it'll just say couldn't load or you're
           not on Wi-Fi, but we are ... it will work after I say retry"). iOS reclaims a suspended
           app's sockets (Apple TN2277), so the first page load after the app comes back (a share
           from TikTok loads /share?url=, the stale-shell reload, a reload after WebKit killed the
           content process) can die with -1005 "network connection lost" on a connection that no
           longer exists, and the very next try works. Those codes get two quiet reloads of the
           SAME engine URL (0.5 s, then 1.5 s) before "Can't reach Addify" shows. Only engine
           URLs are retried, so a share keeps its link. The phone being offline is told apart
           from the engine not answering, and the screen says which (UnreachableView). */
        static let transientCodes: Set<Int> = [NSURLErrorNetworkConnectionLost, NSURLErrorTimedOut,
                                               NSURLErrorCannotConnectToHost, NSURLErrorCannotFindHost,
                                               NSURLErrorDNSLookupFailed, NSURLErrorSecureConnectionFailed]
        /* BUILD 20: a timeout already cost 20 s (60 s with one address, NATIVE-R7-02), so it is never
           retried on the same address; it moves to another address or ends in "Can't reach Addify". */
        static let quietRetryCodes: Set<Int> = transientCodes.subtracting([NSURLErrorTimedOut])
        static let offlineCodes: Set<Int> = [NSURLErrorNotConnectedToInternet, NSURLErrorDataNotAllowed,
                                             NSURLErrorInternationalRoamingOff, NSURLErrorCallIsActive]

        private func failed(_ error: Error, in webView: WKWebView) {
            mainFrameAnswered = false
            let e = error as NSError
            /* -999 is our own cancel from decidePolicyFor, not an outage. */
            if e.domain == NSURLErrorDomain && e.code == NSURLErrorCancelled { return }
            /* 102 (frame load interrupted) follows a main-frame load this code cancelled itself;
               mainFrameFailed has already decided what the user sees. */
            if ownCancel, e.code == 102, e.domain == "WebKitErrorDomain" || e.domain == WKError.errorDomain {
                ownCancel = false
                return
            }
            let failing = e.userInfo[NSURLErrorFailingURLErrorKey] as? URL
            let fh = failing?.host?.lowercased()
            /* BUILD 19 (App Review 2.1(a), 2026-10-15: "an error message showed up right after
               launch"). If the engine address changed while this load was running, load the
               current address instead of showing "Can't reach Addify". Only for a load of the
               host load() last asked for. hostSwitches caps BUILD 19 + BUILD 20 moves together,
               so this can never loop. */
            if let fh = fh, fh == loadedHost,
               let cur = EngineConfig.baseURL.host?.lowercased(), cur != fh, hostSwitches < 3 {
                hostSwitches += 1
                load(webView)
                return
            }
            /* BUILD 20 (App Review 2.1(a), 2026-10-30): this address did not answer. Ask the
               other known addresses (6 s) and move to the first that does. */
            if let fh = fh, fh == loadedHost, e.domain == NSURLErrorDomain,
               Self.transientCodes.contains(e.code), hostSwitches < 3 {
                hostSwitches += 1
                /* A load or launch check started meanwhile (Try again, a share) wins. */
                let generation = retryGeneration
                Task { [weak self, weak webView] in
                    let alt = await EngineConfig.pickReachable(excluding: fh, timeout: 6)
                    await MainActor.run {
                        guard let self = self, let wv = webView, generation == self.retryGeneration else { return }
                        if alt != nil { self.load(wv) } else { self.retryOrGiveUp(e, failing: failing, in: wv) }
                    }
                }
                return
            }
            retryOrGiveUp(e, failing: failing, in: webView)
        }

        private func retryOrGiveUp(_ e: NSError, failing: URL?, in webView: WKWebView) {
            if e.domain == NSURLErrorDomain, Self.quietRetryCodes.contains(e.code), quietRetries < 2,
               let failing = failing, isEngineOrigin(failing) {
                quietRetries += 1
                let delay = quietRetries == 1 ? 0.5 : 1.5
                let generation = retryGeneration
                DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self, weak webView] in
                    /* A load started meanwhile (a share, a launch check) wins: no second load on top. */
                    guard let self = self, let wv = webView, generation == self.retryGeneration else { return }
                    var req = URLRequest(url: self.bridge.retryURL(failing))
                    req.cachePolicy = .reloadIgnoringLocalCacheData
                    req.timeoutInterval = Self.mainFrameTimeout
                    wv.load(req)
                }
                return
            }
            bridge.pageReady = false
            bridge.booting = false
            bridge.offline = e.domain == NSURLErrorDomain && Self.offlineCodes.contains(e.code)
            bridge.unreachable = true
            let engineFailing = failing.flatMap { isEngineOrigin($0) ? $0 : nil }
            scheduleAutoRetry(engineFailing ?? lastEngineURL ?? EngineConfig.baseURL)
        }

        /* WebKit killed the content process (memory pressure while backgrounded). A blank
           white view is what the user sees otherwise. NATIVE-B-R5-04 (build 30): the reload is a
           launch (boot), so the loading screen covers it. A shared link whose scan is not over yet
           reopens its share page, so a scan cut off mid-way starts again instead of the user landing
           on Home with nothing; once the scan is over it opens Home (PendingShare). The reload
           counts against the link's limit (afterCrash). */
        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            bridge.pageReady = false
            boot(webView, afterCrash: true)
        }

        // MARK: ui delegate

        /* Fires for every target=_blank anchor and window.open() on the page. Returning
           nil after handing the URL to the OS is the whole native music-app handoff. The legal
           and support pages open in a Safari view over the app instead (BUILD 30). */
        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = action.request.url {
                if EngineConfig.opensInSafariView(url) {
                    if !(bridge.booting || bridge.unreachable) { presentSafariView(url, over: webView) }
                } else if staysInside(url) {
                    webView.load(action.request)
                } else {
                    bridge.openExternal(url)
                }
            }
            return nil
        }

        /* BUILD 30: a legal or support page in a Safari view presented over the app. Done
           (or a swipe down) closes it, and the page underneath is exactly as it was: no load, no
           splash, same tab, same paywall. One at a time: a second tap while one is up does nothing.
           If nothing can present it, the page opens in Safari as before. */
        private func presentSafariView(_ url: URL, over wv: WKWebView) {
            if topController(over: wv) is SFSafariViewController { return }
            let safari = SFSafariViewController(url: url)
            safari.modalPresentationStyle = .pageSheet
            if !presentOnTop(safari, over: wv) { bridge.openExternal(url) }
        }

        /* Listen mode: grant the page's getUserMedia once the OS mic prompt has passed,
           and only for the engine origin. Without this WebKit shows its own sheet on
           every single scan. */
        @available(iOS 15.0, *)
        func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                     initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                     decisionHandler: @escaping (WKPermissionDecision) -> Void) {
            let engine = EngineConfig.isTrusted(scheme: origin.protocol, host: origin.host, port: origin.port)
            if type == .microphone && engine { decisionHandler(.grant) }
            else { decisionHandler(.prompt) }
        }

        /* alert() from the page (Spotify "add your Client ID" etc.) needs a native host
           or it is silently swallowed. */
        func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
            var answered = false
            let answer = { [weak self] in
                guard !answered else { return }
                answered = true
                self?.dialogAnswer = nil
                completionHandler()
            }
            let ac = UIAlertController(title: nil, message: message, preferredStyle: .alert)
            ac.addAction(UIAlertAction(title: "OK", style: .default) { _ in answer() })
            dialogAnswer = answer
            present(ac, over: webView) ?? answer()
        }

        func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
            var answered = false
            let answer = { [weak self] (ok: Bool) in
                guard !answered else { return }
                answered = true
                self?.dialogAnswer = nil
                completionHandler(ok)
            }
            let ac = UIAlertController(title: nil, message: message, preferredStyle: .alert)
            ac.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in answer(false) })
            ac.addAction(UIAlertAction(title: "OK", style: .default) { _ in answer(true) })
            dialogAnswer = { answer(false) }
            present(ac, over: webView) ?? answer(false)
        }

        private func present(_ controller: UIViewController, over view: UIView) -> Void? {
            presentOnTop(controller, over: view) ? () : nil
        }

        // MARK: messages from the page

        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.name == "addify" else { return }
            /* Only the engine's own page may talk to the native side. */
            guard message.frameInfo.isTrustedEngineFrame else { return }
            if let d = message.body as? [String: Any], (d["type"] as? String) == "theme" {
                bridge.pageTheme = (d["theme"] as? String) == "light" ? "light" : "dark"
                return
            }
            if let d = message.body as? [String: Any], (d["type"] as? String) == "screen" {
                bridge.screenChanged(from: d["from"] as? String, to: d["to"] as? String)
                return
            }
            /* 1.2: the first run is closed and nothing is over Home, so iOS may ask its tracking question. */
            if let d = message.body as? [String: Any], (d["type"] as? String) == "onb_done" {
                MetaEvents.firstRunClosed()
                return
            }
            /* The song's share button. WKWebView never exposes navigator.share, so the page
               hands the link here and we raise the real iOS share sheet. */
            if let d = message.body as? [String: Any], (d["type"] as? String) == "share" {
                presentShare(url: (d["url"] as? String) ?? "", text: (d["text"] as? String) ?? "")
                return
            }
            /* NATIVE-B-R5-04 (build 30): one result per scan. Its shared link is done (PendingShare). */
            if let d = message.body as? [String: Any], (d["type"] as? String) == "result" {
                bridge.resultPosted()
            }
            if let payload = ResultPayload(message: message.body) {
                bridge.showResult(payload)
            }
        }

        private func presentShare(url: String, text: String) {
            guard let wv = bridge.webView else { return }
            var items: [Any] = []
            if !text.isEmpty { items.append(text) }
            if let u = URL(string: url) { items.append(u) } else if !url.isEmpty { items.append(url) }
            guard !items.isEmpty else { return }
            let ac = UIActivityViewController(activityItems: items, applicationActivities: nil)
            /* iPad presents this as a popover; without an anchor that is a crash, not a no-op. */
            if let pop = ac.popoverPresentationController {
                pop.sourceView = wv
                pop.sourceRect = CGRect(x: wv.bounds.midX, y: wv.bounds.midY, width: 0, height: 0)
                pop.permittedArrowDirections = []
            }
            _ = present(ac, over: wv)
        }
    }
}


/* PAYWALL 2026-09-30 (launch plan 4B; Roham: "five free scans and then paid"). StoreKit 2:
   a monthly and a yearly auto-renewing subscription in one group. The page asks through the
   addifyStore handler; prices always come from StoreKit, never from our server. */
@MainActor
final class AddifyStore {
    static let shared = AddifyStore()
    static let productIDs = ["com.addify.app.unlimited.monthly", "com.addify.app.unlimited.yearly"]
    private var products: [Product] = []
    private var updates: Task<Void, Never>?
    /* The page to tell when a transaction arrives on its own (transactionArrived). */
    weak var bridge: EngineBridge?

    /* Renewals, refunds and purchases made on another device arrive here; finishing them keeps
       the queue clean. Entitlement is always read fresh from currentEntitlements. */
    func start() {
        guard updates == nil else { return }
        updates = Task.detached {
            for await result in Transaction.updates {
                if case .verified(let t) = result {
                    await t.finish()
                    await AddifyStore.shared.transactionArrived()
                }
            }
        }
    }

    /* CHAOS-2-R5-03 (build 30): a verified transaction the page did not wait on (an Ask to Buy
       approval, a renewal, a purchase made on another device) is finished, then the page is told
       with the event addify:entitlements, so it reads its entitlement again at once instead of on
       the next return to the app (EngineBridge entitlementsChanged). */
    func transactionArrived() {
        bridge?.entitlementsChanged()
    }

    func load() async -> [Product] {
        if products.isEmpty {
            products = (try? await Product.products(for: Self.productIDs)) ?? []
        }
        return products.sorted { $0.price < $1.price }
    }

    func isPro() async -> Bool {
        for await result in Transaction.currentEntitlements {
            if case .verified(let t) = result, Self.productIDs.contains(t.productID), t.revocationDate == nil {
                return true
            }
        }
        return false
    }

    /* The purchase running now (2026-11-12). A sheet closed and reopened mid-purchase could
       otherwise start a second one; a buy that arrives while this runs answers 'busy' and starts
       nothing. */
    private var purchasing: Task<Answer, Never>?

    /* What the page gets back: pro, and error '' on success, else busy, not available,
       unverified, cancelled, pending, unknown or failed. 1.2: a failed one also says why, in the App Store's
       own code and words (StoreFailure). */
    struct Answer: Sendable {
        var pro: Bool
        var error: String
        var code = ""
        var words = ""
        var body: [String: Any] {
            var d: [String: Any] = ["pro": pro, "error": error]
            if !code.isEmpty { d["code"] = code; d["words"] = words }
            return d
        }
    }

    func buy(_ id: String) async -> Answer {
        if purchasing != nil { return Answer(pro: await isPro(), error: "busy") }
        let task = Task { await self.purchase(id) }
        purchasing = task
        let answer = await task.value
        purchasing = nil
        return answer
    }

    private func purchase(_ id: String) async -> Answer {
        guard let p = await load().first(where: { $0.id == id }) else {
            return Answer(pro: await isPro(), error: "not available", code: "no_product")
        }
        let failure: String
        var why = (code: "", words: "")
        do {
            switch try await p.purchase() {
            case .success(.verified(let t)):
                await t.finish()
                /* A verified transaction for one of these subscriptions is the entitlement, so this
                   purchase answers pro from it. currentEntitlements can trail a purchase that just
                   finished, and a read straight after could still say no. */
                if Self.productIDs.contains(t.productID) && t.revocationDate == nil { return Answer(pro: true, error: "") }
                failure = ""
            case .success(.unverified): failure = "unverified"
            case .userCancelled: failure = "cancelled"
            case .pending: failure = "pending"
            @unknown default: failure = "unknown"
            }
        } catch StoreKitError.userCancelled {
            failure = "cancelled"
        } catch {
            failure = "failed"
            why = StoreFailure.describe(error)
        }
        return Answer(pro: await isPro(), error: failure, code: why.code, words: why.words)
    }

    /* pro, and error '' when the App Store sync ran, 'cancelled' when the Apple ID prompt was
       dismissed, 'failed' for anything else. pro is read either way: a subscription this phone
       already knows about still counts when the sync did not run. */
    func restore() async -> Answer {
        var failure = ""
        var why = (code: "", words: "")
        do {
            try await AppStore.sync()
        } catch StoreKitError.userCancelled {
            failure = "cancelled"
        } catch {
            failure = "failed"
            why = StoreFailure.describe(error)
        }
        return Answer(pro: await isPro(), error: failure, code: why.code, words: why.words)
    }

    /* 1.2: Apple's own sheet for an offer code. Apple takes the code, shows the terms and sells the plan; Addify
       never sees the code. A redeemed one comes back through Transaction.updates (start) like any purchase. */
    func redeem(over view: UIView?) async -> Answer {
        guard let scene = view?.window?.windowScene else { return Answer(pro: await isPro(), error: "failed", code: "no_window") }
        var failure = ""
        var why = (code: "", words: "")
        do {
            try await AppStore.presentOfferCodeRedeemSheet(in: scene)
        } catch StoreKitError.userCancelled {
            failure = "cancelled"
        } catch {
            failure = "failed"
            why = StoreFailure.describe(error)
        }
        return Answer(pro: await isPro(), error: failure, code: why.code, words: why.words)
    }

    static func modeName(_ m: Product.SubscriptionOffer.PaymentMode) -> String {
        if m == .freeTrial { return "free" }
        if m == .payUpFront { return "up_front" }
        if m == .payAsYouGo { return "each_period" }
        return "other"
    }

    static func unitName(_ u: Product.SubscriptionPeriod.Unit) -> String {
        switch u {
        case .day: return "day"
        case .week: return "week"
        case .month: return "month"
        case .year: return "year"
        @unknown default: return ""
        }
    }

    static func periodName(_ p: Product.SubscriptionPeriod) -> String {
        let unit = unitName(p.unit)
        return p.value == 1 ? unit : "\(p.value) \(unit)s"
    }
}

final class StoreKitHandler: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "addifyStore"

    @MainActor
    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) async -> (Any?, String?) {
        /* Only the engine's own page may start a purchase: a page on any compiled-in engine
           address, whichever one the launch picked, and nothing else. */
        guard message.frameInfo.isTrustedEngineFrame else {
            return (nil, "not the engine page")
        }
        guard let body = message.body as? [String: Any], let op = body["op"] as? String else {
            return (nil, "bad message")
        }
        let store = AddifyStore.shared
        switch op {
        case "status":
            return (["pro": await store.isPro()], nil)
        case "products":
            var list: [[String: Any]] = []
            /* 1.2: the App Store's country ("USA"), so the page can match a price list per country. Not sent on. */
            let country = await Storefront.current?.countryCode ?? ""
            for p in await store.load() {
                /* "amount" is StoreKit's own price as a number, so the page can work out the yearly
                   saving (kfix-9 paywall) without reading a formatted string. */
                var row: [String: Any] = ["id": p.id, "name": p.displayName, "price": p.displayPrice,
                    "amount": NSDecimalNumber(decimal: p.price).doubleValue,
                    "period": p.subscription.map { AddifyStore.periodName($0.subscriptionPeriod) } ?? ""]
                /* Konnor's paywall rules: a 3-day free trial on yearly. Shown only when App Store
                   Connect has the offer AND this Apple ID is still eligible for it. */
                if let sub = p.subscription, let intro = sub.introductoryOffer, await sub.isEligibleForIntroOffer {
                    if intro.paymentMode == .freeTrial {
                        row["trial"] = AddifyStore.periodName(intro.period) + " free"
                        row["trialValue"] = intro.period.value
                        row["trialUnit"] = AddifyStore.unitName(intro.period.unit)
                    }
                    /* 1.2: any first-period price this Apple ID can still get, a paid one too (say the first year
                       for less), in the App Store's own words, so the page never shows another price than Apple's. */
                    row["intro"] = ["mode": AddifyStore.modeName(intro.paymentMode), "price": intro.displayPrice,
                                    "amount": NSDecimalNumber(decimal: intro.price).doubleValue,
                                    "period": AddifyStore.periodName(intro.period), "count": intro.periodCount] as [String: Any]
                }
                row["currency"] = p.priceFormatStyle.currencyCode
                if !country.isEmpty { row["country"] = country }
                list.append(row)
            }
            return (list, nil)
        case "buy":
            return (await store.buy(body["id"] as? String ?? "").body, nil)
        case "restore":
            return (await store.restore().body, nil)
        case "redeem":
            return (await store.redeem(over: message.webView).body, nil)
        case "scans":
            /* REINSTALL KEEPS THE COUNT (2026-12-05). The page's free-scan count lives in localStorage, which a
               delete-and-reinstall wipes (Konnor: 5 new free scans every reinstall). The Keychain survives that.
               {op:"scans"} reads, {op:"scans", set:n} writes; the page keeps the higher of the two. */
            if let n = body["set"] as? Int {
                ScanCountKeychain.write(max(0, n))
            }
            return (["used": ScanCountKeychain.read()], nil)
        default:
            return (nil, "bad op")
        }
    }
}

/* EXPORT FINDS (2026-10-31). The page's download link goes nowhere inside WKWebView (it has no
   download handler), so the page hands the list over instead:
       window.webkit.messageHandlers.exportFinds.postMessage({filename, mimeType, text})
   The app writes the text to a temporary file with that name and opens the iOS share sheet on it
   (Save to Files, AirDrop, Mail, Messages). The promise resolves with {ok:true} once the sheet is
   up; the file is deleted when the sheet closes. */
final class ExportFindsHandler: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "exportFinds"
    static let maxBytes = 5 * 1024 * 1024
    private weak var bridge: EngineBridge?

    init(bridge: EngineBridge) { self.bridge = bridge }

    @MainActor
    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) async -> (Any?, String?) {
        guard message.frameInfo.isTrustedEngineFrame else { return (nil, "not the engine page") }
        guard let body = message.body as? [String: Any], let text = body["text"] as? String else {
            return (nil, "bad message")
        }
        let data = Data(text.utf8)
        guard data.count <= Self.maxBytes else { return (nil, "too large") }
        guard let wv = bridge?.webView else { return (nil, "no view") }
        let name = Self.fileName(body["filename"] as? String, mimeType: body["mimeType"] as? String)
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("export-\(UUID().uuidString)", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let file = dir.appendingPathComponent(name, isDirectory: false)
            try data.write(to: file, options: .atomic)
            let ac = UIActivityViewController(activityItems: [file], applicationActivities: nil)
            ac.completionWithItemsHandler = { _, _, _, _ in try? FileManager.default.removeItem(at: dir) }
            /* iPad (and an iPhone app running on iPad) presents this as a popover; without an
               anchor that is a crash, not a no-op. */
            if let pop = ac.popoverPresentationController {
                pop.sourceView = wv
                pop.sourceRect = CGRect(x: wv.bounds.midX, y: wv.bounds.midY, width: 0, height: 0)
                pop.permittedArrowDirections = []
            }
            guard presentOnTop(ac, over: wv) else {
                try? FileManager.default.removeItem(at: dir)
                return (nil, "cannot present")
            }
            return (["ok": true], nil)
        } catch {
            try? FileManager.default.removeItem(at: dir)
            return (nil, "write failed")
        }
    }

    /* The page's file name, made safe for a file system: no path separators, no leading dots, at
       most 80 characters before the extension. With no extension, one comes from the MIME type. */
    static func fileName(_ raw: String?, mimeType: String?) -> String {
        let cleaned = (raw ?? "")
            .components(separatedBy: CharacterSet(charactersIn: "/\\:\u{0}").union(.newlines).union(.controlCharacters))
            .joined(separator: "-")
            .trimmingCharacters(in: .whitespaces)
        var base = (cleaned as NSString).deletingPathExtension
        var ext = (cleaned as NSString).pathExtension
        while base.hasPrefix(".") { base.removeFirst() }
        if base.count > 80 { base = String(base.prefix(80)) }
        if base.isEmpty { base = "addify-finds" }
        if ext.isEmpty || ext.count > 10 {
            ext = mimeType.flatMap { UTType(mimeType: $0)?.preferredFilenameExtension } ?? "txt"
        }
        return base + "." + ext
    }
}

/* OPEN SETTINGS (2026-11-12). Once the microphone has been turned off for Addify, iOS never asks
   again, so listen mode needs a way to the switch. The page shows its Open Settings button only
   when this handler exists, and calls
       window.webkit.messageHandlers.openSettings.postMessage({})
   which opens Addify's own page in the Settings app. The promise resolves with {ok:true} once iOS
   has taken the request. It holds no references, so it cannot keep the web view alive. */
final class OpenSettingsHandler: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "openSettings"

    @MainActor
    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) async -> (Any?, String?) {
        guard message.frameInfo.isTrustedEngineFrame else { return (nil, "not the engine page") }
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return (nil, "cannot open") }
        let opened = await UIApplication.shared.open(url)
        return opened ? (["ok": true], nil) : (nil, "cannot open")
    }
}

extension WKFrameInfo {
    /* The bridges' origin test: this frame's security origin is one of the compiled-in engine
       addresses (EngineConfig.isTrusted). An embedded player (YouTube, SoundCloud) never is. */
    var isTrustedEngineFrame: Bool {
        let o = securityOrigin
        return EngineConfig.isTrusted(scheme: o.protocol, host: o.host, port: o.port)
    }
}

/* The view controller that owns `view`. */
func baseController(of view: UIView) -> UIViewController? {
    var responder: UIResponder? = view
    while let r = responder {
        if let vc = r as? UIViewController { return vc }
        responder = r.next
    }
    return nil
}

/* The view controller that owns `view`, or whatever it is already presenting (and not closing). */
func topController(over view: UIView) -> UIViewController? {
    guard var vc = baseController(of: view) else { return nil }
    while let p = vc.presentedViewController, !p.isBeingDismissed { vc = p }
    return vc
}

/* Presents from the view controller that owns `view`, or from whatever it is already presenting,
   so a second sheet never silently fails to appear. */
@discardableResult
func presentOnTop(_ controller: UIViewController, over view: UIView) -> Bool {
    guard let vc = topController(over: view) else { return false }
    /* NATIVE-R6-06 (build 31): the app follows the page's light theme for the status bar
       (ContentView); what it presents keeps the dark look it has always had. */
    controller.overrideUserInterfaceStyle = .dark
    vc.present(controller, animated: true)
    return true
}

/* The lifetime free-scan count, kept in this phone's Keychain so it outlives a delete and reinstall.
   ThisDeviceOnly: it never syncs to iCloud or moves to another phone, and nothing here leaves the device. */
enum ScanCountKeychain {
    private static let service = "com.addify.scans"
    private static let account = "lifetime"

    static func read() -> Int {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrService as String: service,
                                kSecAttrAccount as String: account,
                                kSecReturnData as String: true,
                                kSecMatchLimit as String: kSecMatchLimitOne]
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess,
              let d = out as? Data, let s = String(data: d, encoding: .utf8), let n = Int(s) else { return 0 }
        return n
    }

    static func write(_ n: Int) {
        let data = Data(String(n).utf8)
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrService as String: service,
                                kSecAttrAccount as String: account]
        let upd: [String: Any] = [kSecValueData as String: data]
        if SecItemUpdate(q as CFDictionary, upd as CFDictionary) == errSecItemNotFound {
            var add = q
            add[kSecValueData as String] = data
            add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            SecItemAdd(add as CFDictionary, nil)
        }
    }
}
