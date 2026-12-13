import Foundation
import WebKit

/* ---------- Phone fetch: the phone reads the public Instagram reel ----------
   The engine names the song from the reel's audio, and to get it the engine used to read the
   reel's public embed page from its own server address. Instagram slows that one address down
   in bursts ("Instagram did not answer"). So this build reads the same public page itself, on
   the phone's own connection, and the page hands the engine what it found: the reel's video
   link on Instagram's CDN, the music credit and the caption. The engine checks it, downloads the
   video itself, and reads the reel on its own if the phone does not answer within a few seconds.
   Server side: engine/phone_fetch.py.

   Flow: crate.html calls window.webkit.messageHandlers.addifyIG.postMessage(
   {type:'fetch', code:<shortcode>, v:1, doc:<GraphQL doc id>}). We GET the logged-out embed page
   (https://www.instagram.com/reel/<code>/embed/captioned/). If it carries the video, done. If it
   withholds it (Instagram does that on reels with licensed music), we ask the same logged-out
   GraphQL query instagram.com's own public post page asks. The reply is ONE JSON string:
     {"v":1,"ok":true,"code":..,"via":"embed"|"graphql","sm":{..},"pi":{..},"ms":..,"embed_st":..}
     {"v":1,"ok":false,"code":..,"why":"login"|"http 429"|"none"|"gated"|"fail"|..,"ms":..}
   `sm` and `pi` are Instagram's own objects cut down to the fields the engine reads.

   NO LOGIN. No account, no stored cookies: every read runs in a fresh ephemeral URLSession
   whose in-memory cookie jar (the anonymous visitor cookies the embed page sets) is thrown
   away with it. It never sees the web view's cookies. Only public reels can be read this way.

   NOTHING IS DOWNLOADED. The phone reads two small text answers and never the video. */
enum InstagramFetch {
    /* What window.ADDIFY_NATIVE.igfetch advertises. Bump only if the message shape changes. */
    static let protocolVersion = 1

    static let appID = "936619743392459"
    static let defaultDoc = "27130156389949648"
    static let friendlyName = "PolarisLoggedOutDesktopWWWPostRootContentQuery"
    static let timeout: TimeInterval = 3.5
    private static let alphabet = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")

    /* A public reel's shortcode: 1-28 of Instagram's base64 characters. A private share link
       (shortcode + 28) is never readable logged out, so it is refused here. */
    static func validCode(_ code: String) -> Bool {
        return !code.isEmpty && code.count <= 28 && code.allSatisfy { alphabet.contains($0) }
    }

    static func validDoc(_ doc: String) -> Bool {
        return (5...25).contains(doc.count) && doc.allSatisfy { $0.isASCII && $0.isNumber }
    }

    /* The media id a shortcode stands for (base64 digits). nil if it does not fit 64 bits. */
    static func mediaID(_ code: String) -> String? {
        var v: UInt64 = 0
        for ch in code {
            guard let i = alphabet.firstIndex(of: ch) else { return nil }
            let (m, o1) = v.multipliedReportingOverflow(by: 64)
            let (a, o2) = m.addingReportingOverflow(UInt64(i))
            if o1 || o2 { return nil }
            v = a
        }
        return String(v)
    }

    /* A normal Safari-on-iPhone user agent for this phone's iOS version. */
    static var userAgent: String {
        let v = ProcessInfo.processInfo.operatingSystemVersion
        let os = v.patchVersion > 0 ? "\(v.majorVersion)_\(v.minorVersion)_\(v.patchVersion)"
                                     : "\(v.majorVersion)_\(v.minorVersion)"
        return "Mozilla/5.0 (iPhone; CPU iPhone OS \(os) like Mac OS X) AppleWebKit/605.1.15 "
            + "(KHTML, like Gecko) Version/\(v.majorVersion).\(v.minorVersion) Mobile/15E148 Safari/604.1"
    }

    static func read(code: String, doc: String) async -> String {
        let t0 = Date()
        var out: [String: Any] = ["v": protocolVersion, "code": code]
        func done(_ extra: [String: Any]) -> String {
            for (k, v) in extra { out[k] = v }
            out["ms"] = Int(Date().timeIntervalSince(t0) * 1000)
            guard let d = try? JSONSerialization.data(withJSONObject: out),
                  let s = String(data: d, encoding: .utf8) else {
                return "{\"v\":1,\"ok\":false,\"why\":\"unencodable\"}"
            }
            return s
        }

        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = timeout
        cfg.timeoutIntervalForResource = timeout * 2 + 1
        cfg.httpShouldSetCookies = true
        cfg.httpCookieAcceptPolicy = .always
        cfg.urlCache = nil
        cfg.requestCachePolicy = .reloadIgnoringLocalCacheData
        let session = URLSession(configuration: cfg)
        defer { session.invalidateAndCancel() }
        let ua = userAgent

        // 1. the embed page
        guard let embedURL = URL(string: "https://www.instagram.com/reel/\(code)/embed/captioned/") else {
            return done(["ok": false, "why": "bad code"])
        }
        var req = URLRequest(url: embedURL)
        req.setValue(ua, forHTTPHeaderField: "User-Agent")
        req.setValue("text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", forHTTPHeaderField: "Accept")
        req.setValue("en-US,en;q=0.9", forHTTPHeaderField: "Accept-Language")
        let data: Data
        let resp: URLResponse
        do {
            (data, resp) = try await session.data(for: req)
        } catch {
            return done(["ok": false, "why": "net"])
        }
        let st = (resp as? HTTPURLResponse)?.statusCode ?? 0
        out["embed_st"] = st
        if (resp.url?.absoluteString ?? "").contains("/accounts/login") {
            return done(["ok": false, "why": "login"])
        }
        if st != 200 {
            return done(["ok": false, "why": "http \(st)"])
        }
        let html = String(decoding: data, as: UTF8.self)
        let lsd = firstMatch(#"\["LSD",\[\],\{"token":"([^"]+)""#, in: html)
        var sm: [String: Any]? = nil
        if let raw = jsonStringField(data, key: "\"contextJSON\":\""),
           let inner = try? JSONSerialization.jsonObject(with: Data(("\"" + raw + "\"").utf8),
                                                         options: [.fragmentsAllowed]) as? String,
           let cj = try? JSONSerialization.jsonObject(with: Data(inner.utf8)) as? [String: Any],
           let media = (cj["gql_data"] as? [String: Any])?["shortcode_media"] as? [String: Any],
           !media.isEmpty {
            sm = trimEmbed(media)
        }
        if let sm = sm, let v = sm["video_url"] as? String, !v.isEmpty {
            return done(["ok": true, "via": "embed", "sm": sm])
        }

        // 2. the embed withheld the video: the logged-out GraphQL query, same visitor cookies
        guard let mid = mediaID(code), let gqlURL = URL(string: "https://www.instagram.com/api/graphql") else {
            return done(["ok": false, "why": "fail"])
        }
        var g = URLRequest(url: gqlURL)
        g.httpMethod = "POST"
        let hdr: [String: String] = [
            "User-Agent": ua, "X-IG-App-ID": appID, "X-ASBD-ID": "359341", "X-IG-WWW-Claim": "0",
            "Origin": "https://www.instagram.com", "Accept": "*/*",
            "X-FB-Friendly-Name": friendlyName, "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://www.instagram.com/reel/\(code)/"]
        for (k, v) in hdr { g.setValue(v, forHTTPHeaderField: k) }
        var form: [(String, String)] = [
            ("fb_api_caller_class", "RelayModern"), ("fb_api_req_friendly_name", friendlyName),
            ("server_timestamps", "true"), ("doc_id", validDoc(doc) ? doc : defaultDoc),
            ("variables", "{\"media_id\":\"\(mid)\"}")]
        if let lsd = lsd {
            g.setValue(lsd, forHTTPHeaderField: "X-FB-LSD")
            form.append(("lsd", lsd))
        }
        g.httpBody = Data(form.map { "\(enc($0.0))=\(enc($0.1))" }.joined(separator: "&").utf8)
        let gd: Data
        let gr: URLResponse
        do {
            (gd, gr) = try await session.data(for: g)
        } catch {
            return done(["ok": false, "why": "net"])
        }
        out["gql_st"] = (gr as? HTTPURLResponse)?.statusCode ?? 0
        if (gr.url?.absoluteString ?? "").contains("/accounts/login") {
            return done(["ok": false, "why": "login"])
        }
        guard let j = try? JSONSerialization.jsonObject(with: gd) as? [String: Any], j["data"] != nil else {
            return done(["ok": false, "why": "fail"])
        }
        guard let media = (j["data"] as? [String: Any])?["xig_polaris_media"] as? [String: Any] else {
            return done(["ok": false, "why": "none"])
        }
        guard let pi = media["if_not_gated_logged_out"] as? [String: Any] else {
            return done(["ok": false, "why": "gated"])
        }
        var extra: [String: Any] = ["ok": true, "via": "graphql", "pi": trimProduct(pi)]
        if let sm = sm { extra["sm"] = sm }       // the embed still carries the music credit
        return done(extra)
    }

    // ---------- cutting Instagram's objects down to what the engine reads ----------

    static func cut(_ s: Any?, _ n: Int) -> String? {
        guard let s = s as? String else { return nil }
        return s.count > n ? String(s.prefix(n)) : s
    }

    static func trimEmbed(_ m: [String: Any]) -> [String: Any] {
        var o: [String: Any] = [:]
        if let v = m["id"] { o["id"] = "\(v)" }
        for k in ["shortcode", "video_url", "display_url", "thumbnail_src", "product_type", "__typename"] {
            if let v = cut(m[k], 4096) { o[k] = v }
        }
        if let v = m["is_video"] as? Bool { o["is_video"] = v }
        if let u = (m["owner"] as? [String: Any])?["username"] as? String { o["owner"] = ["username": u] }
        if let mi = m["clips_music_attribution_info"] as? [String: Any] {
            var x: [String: Any] = [:]
            for k in ["artist_name", "song_name"] { if let v = cut(mi[k], 300) { x[k] = v } }
            if let v = mi["audio_id"] { x["audio_id"] = "\(v)" }
            for k in ["uses_original_audio", "should_mute_audio"] { if let v = mi[k] as? Bool { x[k] = v } }
            o["clips_music_attribution_info"] = x
        } else {
            o["clips_music_attribution_info"] = NSNull()    // withheld logged out: the engine reads it as unknown
        }
        if let edges = (m["edge_media_to_caption"] as? [String: Any])?["edges"] as? [[String: Any]],
           let t = cut((edges.first?["node"] as? [String: Any])?["text"], 300) {
            o["edge_media_to_caption"] = ["edges": [["node": ["text": t]]]]
        }
        if let v = cut(m["accessibility_caption"], 300) { o["accessibility_caption"] = v }
        return o
    }

    static func firstVideo(_ vv: Any?) -> [[String: Any]]? {
        guard let a = vv as? [[String: Any]], let u = a.first?["url"] as? String else { return nil }
        return [["url": u]]
    }

    static func trimProduct(_ p: [String: Any]) -> [String: Any] {
        var o: [String: Any] = [:]
        if let v = p["pk"] { o["pk"] = "\(v)" }
        if let v = p["id"] { o["id"] = "\(v)" }
        if let v = cut(p["code"], 64) { o["code"] = v }
        if let v = p["media_type"] as? Int { o["media_type"] = v }
        if let v = p["has_audio"] as? Bool { o["has_audio"] = v }
        if let v = firstVideo(p["video_versions"]) { o["video_versions"] = v }
        if let items = p["carousel_media"] as? [[String: Any]] {
            o["carousel_media"] = items.prefix(20).map { it -> [String: Any] in
                var c: [String: Any] = [:]
                if let v = it["has_audio"] as? Bool { c["has_audio"] = v }
                if let v = it["media_type"] as? Int { c["media_type"] = v }
                if let v = firstVideo(it["video_versions"]) { c["video_versions"] = v }
                return c
            }
        }
        if let u = (p["user"] as? [String: Any])?["username"] as? String { o["user"] = ["username": u] }
        if let c = ((p["image_versions2"] as? [String: Any])?["candidates"] as? [[String: Any]])?.first?["url"] as? String {
            o["image_versions2"] = ["candidates": [["url": c]]]
        }
        if let t = cut((p["caption"] as? [String: Any])?["text"], 300) { o["caption"] = ["text": t] }
        return o
    }

    // ---------- small parsers ----------

    /* The raw value of a JSON string field inside an HTML page, escapes kept (ig.py
       _extract_json_string): from just after `key` up to the first unescaped quote. */
    static func jsonStringField(_ data: Data, key: String) -> String? {
        guard let r = data.range(of: Data(key.utf8)) else { return nil }
        var out = [UInt8]()
        var i = r.upperBound
        while i < data.endIndex {
            let c = data[i]
            if c == 0x5C {                          // backslash: keep it and the next byte
                out.append(c)
                if data.index(after: i) < data.endIndex { out.append(data[data.index(after: i)]) }
                i = data.index(i, offsetBy: 2, limitedBy: data.endIndex) ?? data.endIndex
                continue
            }
            if c == 0x22 { return String(decoding: out, as: UTF8.self) }
            out.append(c)
            i = data.index(after: i)
        }
        return nil
    }

    static func firstMatch(_ pattern: String, in s: String) -> String? {
        guard let re = try? NSRegularExpression(pattern: pattern),
              let m = re.firstMatch(in: s, range: NSRange(s.startIndex..., in: s)), m.numberOfRanges > 1,
              let r = Range(m.range(at: 1), in: s) else { return nil }
        return String(s[r])
    }

    private static let formAllowed = CharacterSet(
        charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")

    static func enc(_ s: String) -> String {
        return s.addingPercentEncoding(withAllowedCharacters: formAllowed) ?? s
    }
}

/* The page's side: window.webkit.messageHandlers.addifyIG.postMessage({type:'fetch', code, v, doc})
   returns a Promise that resolves with the JSON string above. A separate handler on purpose: an
   older build has no 'addifyIG', which is how the page knows to leave the reel to the engine. */
final class InstagramFetchHandler: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "addifyIG"

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) async -> (Any?, String?) {
        /* Only the engine's own page may ask: a page on a compiled-in engine address. */
        guard message.frameInfo.isTrustedEngineFrame else {
            return (nil, "not the engine page")
        }
        guard let body = message.body as? [String: Any], (body["type"] as? String) == "fetch",
              let code = body["code"] as? String, InstagramFetch.validCode(code) else {
            return (nil, "bad message")
        }
        let doc = (body["doc"] as? String) ?? ""
        let reply = await Task.detached(priority: .userInitiated) {
            await InstagramFetch.read(code: code, doc: doc)
        }.value
        return (reply, nil)
    }
}
