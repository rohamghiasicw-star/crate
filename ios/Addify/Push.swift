import Foundation
import UIKit
import UserNotifications
import WebKit

/* ---------- Push: "we'll notify you when the exact edit is found" ----------
   Roham + Konnor, Sun 13 Dec 2026. A long exact-edit hunt keeps running on the engine when the user
   leaves. This build lets the page offer "Go back to scrolling" under the hunt tracker; when the user
   taps it, and only then, we ask for notification permission (never at launch), register for APNs,
   and send the device token to the engine tied to that one hunt (POST /push/arm). The engine sends
   one notification when the hunt ends ("Found the exact edit: <title>") and forgets the token.
   Leaving the app mid-hunt arms it too, but only when notifications are already allowed (no prompt
   while the app is going away). Server side: engine/push.py.

   Page -> addifyPush (WKScriptMessageHandlerWithReply, engine frames only):
     {type:'arm', pn:'n'+32 hex, url:<clip link>, ask:Bool, leave:Bool}
         -> {"ok":true} or {"ok":false,"why":"denied"|"not asked"|"no token"|"net"|"http 409"...}
         leave: after arming, open the clip's own link so iOS hands it to TikTok or Instagram.
     {type:'status'} -> "authorized" | "denied" | "notDetermined" | "provisional" | "ephemeral"
     {type:'pending'} -> the notification tap that opened the app, once: {"pn":..,"url":..} or null
   Tap -> window.addifyPushOpen({pn,url}) on a page that is up, or `pending` for one still loading.

   The page never sees the token. Nothing is stored on the phone besides one pending tap in memory. */
enum PushCenterInfo {
    /* What window.ADDIFY_NATIVE.push advertises. Bump only if the message shape changes. */
    static let protocolVersion = 1
}

@MainActor
final class PushCenter {
    static let shared = PushCenter()

    weak var webView: WKWebView?
    private var tokenWaiters: [CheckedContinuation<String?, Never>] = []
    private var pending: (pn: String, url: String, at: Date)?

    /* Debug builds talk to the APNs sandbox; TestFlight and App Store builds to production. */
    nonisolated static var apnsEnv: String {
        #if DEBUG
        return "sandbox"
        #else
        return "production"
        #endif
    }

    nonisolated static func validPN(_ s: String) -> Bool {
        return s.count == 33 && s.first == "n" && s.dropFirst().allSatisfy { ("0"..."9").contains($0) || ("a"..."f").contains($0) }
    }

    /* A TikTok or Instagram clip link the app may open for "Go back to scrolling". */
    nonisolated static func clipURL(_ s: String) -> URL? {
        guard let u = URL(string: s), u.scheme?.lowercased() == "https", u.user == nil,
              let h = u.host?.lowercased() else { return nil }
        let ok = ["tiktok.com", "instagram.com"].contains { h == $0 || h.hasSuffix("." + $0) }
        return ok ? u : nil
    }

    func status() async -> String {
        let s = await UNUserNotificationCenter.current().notificationSettings()
        switch s.authorizationStatus {
        case .authorized: return "authorized"
        case .denied: return "denied"
        case .provisional: return "provisional"
        case .ephemeral: return "ephemeral"
        case .notDetermined: return "notDetermined"
        @unknown default: return "unknown"
        }
    }

    /* Permission (asked only when `ask`), the APNs token, then POST /push/arm on `engine`. */
    func arm(pn: String, ask: Bool, engine: URL) async -> [String: Any] {
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()
        switch settings.authorizationStatus {
        case .authorized, .provisional, .ephemeral:
            break
        case .denied:
            return ["ok": false, "why": "denied"]
        case .notDetermined:
            guard ask else { return ["ok": false, "why": "not asked"] }
            let granted = (try? await center.requestAuthorization(options: [.alert, .sound])) ?? false
            if !granted { return ["ok": false, "why": "denied"] }
        @unknown default:
            return ["ok": false, "why": "denied"]
        }
        guard let token = await deviceToken() else { return ["ok": false, "why": "no token"] }
        return await post(engine: engine, body: ["pn": pn, "token": token, "platform": "ios", "env": Self.apnsEnv])
    }

    /* registerForRemoteNotifications answers through the app delegate; wait up to 10 s. */
    private func deviceToken() async -> String? {
        return await withCheckedContinuation { (c: CheckedContinuation<String?, Never>) in
            tokenWaiters.append(c)
            if tokenWaiters.count == 1 {
                UIApplication.shared.registerForRemoteNotifications()
            }
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 10_000_000_000)
                self.gotToken(nil)
            }
        }
    }

    func gotToken(_ token: String?) {
        let w = tokenWaiters
        tokenWaiters = []
        for c in w { c.resume(returning: token) }
    }

    /* The POST survives the app going to the background (a leave, or the user swiping home). */
    private func post(engine: URL, body: [String: Any]) async -> [String: Any] {
        guard let url = URL(string: "/push/arm", relativeTo: engine)?.absoluteURL,
              let data = try? JSONSerialization.data(withJSONObject: body) else {
            return ["ok": false, "why": "bad engine"]
        }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = data
        var bg: UIBackgroundTaskIdentifier = .invalid
        bg = UIApplication.shared.beginBackgroundTask(withName: "addify.push.arm") {
            if bg != .invalid { UIApplication.shared.endBackgroundTask(bg); bg = .invalid }
        }
        defer { if bg != .invalid { UIApplication.shared.endBackgroundTask(bg); bg = .invalid } }
        let cfg = URLSessionConfiguration.ephemeral
        cfg.urlCache = nil
        let session = URLSession(configuration: cfg)
        defer { session.finishTasksAndInvalidate() }
        do {
            let (_, resp) = try await session.data(for: req)
            let st = (resp as? HTTPURLResponse)?.statusCode ?? 0
            return st == 200 ? ["ok": true] : ["ok": false, "why": "http \(st)"]
        } catch {
            return ["ok": false, "why": "net"]
        }
    }

    // ---------- a tapped notification ----------

    func opened(_ userInfo: [AnyHashable: Any]) {
        guard let a = userInfo["addify"] as? [String: Any],
              let pn = a["pn"] as? String, Self.validPN(pn),
              let url = a["url"] as? String, Self.clipURL(url) != nil else { return }
        pending = (pn, url, Date())
        deliver()
    }

    /* A page that is up gets it at once; one still loading asks with `pending` when it boots. */
    func deliver() {
        guard let p = pending, let wv = webView else { return }
        guard let d = try? JSONSerialization.data(withJSONObject: ["pn": p.pn, "url": p.url]),
              let js = String(data: d, encoding: .utf8) else { return }
        wv.evaluateJavaScript("window.addifyPushOpen ? window.addifyPushOpen(\(js)) === true : false") { [weak self] v, _ in
            if (v as? Bool) == true { Task { @MainActor in self?.pending = nil } }
        }
    }

    func takePending() -> String? {
        guard let p = pending else { return nil }
        pending = nil
        if Date().timeIntervalSince(p.at) > 600 { return nil }   // a tap from long ago is not this launch's
        guard let d = try? JSONSerialization.data(withJSONObject: ["pn": p.pn, "url": p.url]) else { return nil }
        return String(data: d, encoding: .utf8)
    }
}

final class PushHandler: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "addifyPush"

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) async -> (Any?, String?) {
        /* Only the engine's own page may ask: a page on a compiled-in engine address. */
        guard message.frameInfo.isTrustedEngineFrame else { return (nil, "not the engine page") }
        guard let body = message.body as? [String: Any], let type = body["type"] as? String else {
            return (nil, "bad message")
        }
        switch type {
        case "status":
            return (await PushCenter.shared.status(), nil)
        case "pending":
            return (PushCenter.shared.takePending() ?? NSNull(), nil)
        case "arm":
            guard let pn = body["pn"] as? String, PushCenter.validPN(pn) else { return (nil, "bad message") }
            let o = message.frameInfo.securityOrigin
            var c = URLComponents()
            c.scheme = o.protocol
            c.host = o.host
            if o.port != 0 { c.port = o.port }
            guard let engine = c.url else { return (nil, "bad message") }
            let ask = (body["ask"] as? Bool) ?? false
            let r = await PushCenter.shared.arm(pn: pn, ask: ask, engine: engine)
            if (r["ok"] as? Bool) == true, (body["leave"] as? Bool) == true,
               let clip = PushCenter.clipURL((body["url"] as? String) ?? "") {
                /* "Go back to scrolling": iOS hands the clip's link to TikTok or Instagram
                   (their universal links), or Safari when the app is not installed. */
                _ = await UIApplication.shared.open(clip)
            }
            guard let d = try? JSONSerialization.data(withJSONObject: r),
                  let s = String(data: d, encoding: .utf8) else { return ("{\"ok\":false}", nil) }
            return (s, nil)
        default:
            return (nil, "bad message")
        }
    }
}

/* The app delegate exists for push only: the APNs token arrives here, and so does a tapped
   notification (the delegate is set at launch so the tap that launched the app is not missed;
   setting it asks the user nothing). */
final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        /* Meta SDK: a no-op unless the build carries meta.properties keys (MetaEvents.swift). */
        MetaEvents.start(application, launchOptions)
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        let hex = deviceToken.map { String(format: "%02x", $0) }.joined()
        Task { @MainActor in PushCenter.shared.gotToken(hex) }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Task { @MainActor in PushCenter.shared.gotToken(nil) }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        let info = response.notification.request.content.userInfo
        Task { @MainActor in PushCenter.shared.opened(info) }
        completionHandler()
    }

    /* In front already: the page has the answer on screen or is fetching it, so no banner. */
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([])
    }
}
