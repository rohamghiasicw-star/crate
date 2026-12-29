import Foundation
import StoreKit

/* WHY A PURCHASE FAILED (1.2). Up to 1.1 every App Store error reached the page as the one word "failed", so
   nobody could say why a buy did not go through. This turns the error into
     code   short and fixed, letters a-z, digits and _ only, 17 characters at most, so "pw_why_" + code fits the
            engine's event rule (24 characters). It is all that ever leaves the phone.
     words  Apple's own sentence, for the page on this phone. Email addresses, links, file paths and long numbers
            are cut out first, so an Apple ID can never be in it.
   Foundation and StoreKit only: ios/validate.sh runs it on the Mac (tools/hosttests.swift). */
enum StoreFailure {
    static let maxCode = 17

    static func describe(_ error: Error) -> (code: String, words: String) {
        return (clip(code(error)), scrub(error.localizedDescription))
    }

    private static func code(_ error: Error) -> String {
        if let e = error as? Product.PurchaseError {
            switch e {
            case .invalidQuantity: return "bad_quantity"
            case .productUnavailable: return "unavailable"
            case .purchaseNotAllowed: return "not_allowed"          // Screen Time or a work profile blocks buying
            case .ineligibleForOffer: return "offer_not_for_you"
            case .invalidOfferIdentifier: return "offer_id"
            case .invalidOfferPrice: return "offer_price"
            case .invalidOfferSignature: return "offer_signature"
            case .missingOfferParameters: return "offer_missing"
            default: return "purchase_other"
            }
        }
        if let e = error as? StoreKitError {
            switch e {
            case .unknown: return "unknown"
            case .userCancelled: return "cancelled"
            case .networkError(let u): return "net\(abs(u.errorCode))"
            case .systemError(let s): return chain(s as NSError)
            case .notAvailableInStorefront: return "not_in_country"
            case .notEntitled: return "not_entitled"
            default: return "storekit_other"
            }
        }
        return chain(error as NSError)
    }

    /* The error and the one that caused it: ASDErrorDomain 500 around ASDServerErrorDomain 3532 is
       "asd500_srv3532". The inner one is the store's real reason; if both do not fit it is kept alone. */
    private static func chain(_ e: NSError) -> String {
        let outer = short(e)
        var last = e, depth = 0
        while depth < 5, let next = last.userInfo[NSUnderlyingErrorKey] as? NSError { last = next; depth += 1 }
        guard depth > 0 else { return outer }
        let inner = short(last)
        if inner == outer { return outer }
        let both = outer + "_" + inner
        return both.count <= maxCode ? both : inner
    }

    private static func short(_ e: NSError) -> String {
        let known = ["ASDErrorDomain": "asd", "ASDServerErrorDomain": "srv", "AMSErrorDomain": "ams",
                     "SKErrorDomain": "sk", "SKInternalErrorDomain": "ski", NSURLErrorDomain: "net"]
        let name: String
        if let k = known[e.domain] { name = k } else {
            let plain = e.domain.lowercased().filter { ("a"..."z").contains($0) }
                .replacingOccurrences(of: "errordomain", with: "").replacingOccurrences(of: "error", with: "")
            name = plain.isEmpty ? "other" : String(plain.prefix(7))
        }
        return name + String(e.code.magnitude)
    }

    private static func clip(_ s: String) -> String {
        let ok = s.lowercased().filter { ("a"..."z").contains($0) || ("0"..."9").contains($0) || $0 == "_" }
        return ok.isEmpty ? "unknown" : String(ok.prefix(maxCode))
    }

    static func scrub(_ s: String) -> String {
        var t = s
        for p in ["[^\\s\"“”'<>()]+@[^\\s\"“”'<>()]+",          // an email address (most Apple IDs)
                  "[A-Za-z][A-Za-z0-9+.-]*://\\S+",              // a link
                  "/(?:[^\\s/]+/)+\\S*",                         // a file path
                  "\\+?\\d[\\d\\s().-]{4,}\\d"] {                // a phone number or any long number
            t = t.replacingOccurrences(of: p, with: "[...]", options: .regularExpression)
        }
        t = t.components(separatedBy: .newlines).joined(separator: " ").trimmingCharacters(in: .whitespaces)
        return String(t.prefix(140))
    }
}
