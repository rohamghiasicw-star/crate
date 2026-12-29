import UIKit
import FBSDKCoreKit
import AppTrackingTransparency

/* META SDK (Monday 14 Dec 2026 update). Measures installs and Addify Plus purchases for Meta App
   Promotion ads. Addify shows no ads. So:
   - FacebookAdvertiserIDCollectionEnabled is false in Info.plist (and set again here): the SDK reads the IDFA
     only after the person allowed it (askTrackingIfNeeded). Without that iOS returns all zeros anyway
     (developer.apple.com/app-store/user-privacy-and-data-use).
   - isAdvertiserTrackingEnabled is left alone. Since SDK 17 its setter is ignored on iOS 17+ and the SDK
     reads the ATT status itself; its default is false.
   - Automatic app events (install, launch) and StoreKit 2 subscription logging stay on (the SDK logs
     auto-renewable subscriptions by itself, developers.facebook.com/docs/app-events/getting-started-app-events-ios).
   - No Facebook Login, no Share, no URL scheme.
   The App ID and Client Token are written into the built Info.plist by tools/meta_keys.sh from
   ~/.addify-keys/meta.properties. With no keys this file never touches the SDK, so it does nothing:
   no init, no network (the SDK has no +load or auto-init; its init only runs from the call below). */
enum MetaEvents {
    private static func plist(_ key: String) -> String {
        ((Bundle.main.object(forInfoDictionaryKey: key) as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static var isConfigured: Bool {
        let id = plist("FacebookAppID"), token = plist("FacebookClientToken")
        return !id.isEmpty && id.allSatisfy(\.isNumber) && !token.isEmpty
    }

    static func start(_ application: UIApplication,
                      _ launchOptions: [UIApplication.LaunchOptionsKey: Any]?) {
        guard isConfigured else { return }
        Settings.shared.isAdvertiserIDCollectionEnabled = false
        Settings.shared.isAutoLogAppEventsEnabled = true
        if #available(iOS 14, *), ATTrackingManager.trackingAuthorizationStatus == .authorized {
            Settings.shared.isAdvertiserIDCollectionEnabled = true
        }
        ApplicationDelegate.shared.application(application, didFinishLaunchingWithOptions: launchOptions)
    }

    /* ATT. The Meta SDK's own privacy manifest declares tracking, so the app asks iOS's question once, and the
       privacy label says "used for tracking" (build 37, Roham 15 Dec). Allow: the SDK may read the IDFA. Don't
       Allow: nothing changes, Meta still counts installs through Aggregated Event Measurement.
       1.2 (Roham 16 Dec): not 1 second into the very first open any more, over a screen nobody has read yet.
       The page posts {type:'onb_done'} on the 'addify' handler once the first run is closed and Home is free
       (no paywall, no sheet, no scan), and the question comes then. A phone that was past the first run
       already is asked the first time it is on Home. */
    static var wantsTracking: Bool {
        guard isConfigured else { return false }
        return ATTrackingManager.trackingAuthorizationStatus == .notDetermined
    }

    @MainActor private static var firstRunOver = false
    @MainActor private static var asked = false

    @MainActor static func firstRunClosed() {
        firstRunOver = true
        askTrackingIfNeeded()
    }

    /* Also called on every return to the front (AddifyApp): iOS drops a request made while the app is not
       active, so one that came at such a moment is made on the return. */
    @MainActor static func askTrackingIfNeeded() {
        guard firstRunOver, !asked, wantsTracking, UIApplication.shared.applicationState == .active else { return }
        asked = true
        ATTrackingManager.requestTrackingAuthorization { status in
            if status == .authorized {
                DispatchQueue.main.async { Settings.shared.isAdvertiserIDCollectionEnabled = true }
            }
        }
    }
}
