import UIKit
import FBSDKCoreKit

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
        ApplicationDelegate.shared.application(application, didFinishLaunchingWithOptions: launchOptions)
    }
}
