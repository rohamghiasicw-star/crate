import UIKit
import FBSDKCoreKit
import AppTrackingTransparency

/* META SDK (Monday 14 Dec 2026 update). Measures installs and Addify Plus purchases for Meta App
   Promotion ads. Addify shows no ads and never asks for App Tracking Transparency, so:
   - FacebookAdvertiserIDCollectionEnabled is false in Info.plist (and set again here): the SDK never reads
     the IDFA. Without ATT, iOS returns all zeros anyway (developer.apple.com/app-store/user-privacy-and-data-use).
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

    /* ATT (build 37, Roham 15 Dec): the Meta SDK's own privacy manifest declares tracking, so the app asks
       once, on the first time it comes to the front, and the privacy label says "used for tracking".
       Asked only while the app is active (a request made earlier is dropped by iOS and App Review sees no
       prompt), after a short beat so the first screen is drawn. Allow: the SDK may read the IDFA. Don't
       Allow: nothing changes, Meta still counts installs through Aggregated Event Measurement. */
    private static var asked = false
    @MainActor static func askTrackingIfNeeded() {
        guard isConfigured, !asked else { return }
        guard #available(iOS 14, *), ATTrackingManager.trackingAuthorizationStatus == .notDetermined else { return }
        asked = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
            guard UIApplication.shared.applicationState == .active else { asked = false; return }
            ATTrackingManager.requestTrackingAuthorization { status in
                if status == .authorized {
                    DispatchQueue.main.async { Settings.shared.isAdvertiserIDCollectionEnabled = true }
                }
            }
        }
    }
}
