# Addify for Android

One Activity with a full-screen WebView on https://addify.app, the same page the iPhone app loads
(ios/Addify/EngineConfig.swift). Package `com.addify.app`, minSdk 24, targetSdk 36 (Play has refused
anything lower for new apps since 31 Aug 2026), versionCode 4, versionName 1.2 (28 Dec 2026: the new icon; versionCode 3 was 1.1, the Monday 14 Dec 2026 bundle: phone fetch, push, Meta SDK; versionCode 2 was 1.1.0, versionCode 1 the 1.0 build of Thu 10 Dec 2026).

## What the app gives the page

- `window.ADDIFY_NATIVE = {platform:'android', version, share:true, store:1}` at document start
  (`NativeShim.kt`, WebViewCompat.addDocumentStartJavaScript, engine origin only). No `shazamkit` key:
  ShazamKit is Apple's, so the engine answers its own probes.
- `window.webkit.messageHandlers.{addify, addifyStore, exportFinds, openSettings}`: the same names and
  message shapes the iOS shell registers, over WebViewCompat.addWebMessageListener (origin-locked).
  The ones that answer on iOS return a Promise here too.
- User agent ends `Addify-Android/<versionName>` (crate.html checks `/Addify(-iOS|-Android)?\//`).

## Store (`AddifyStore.kt`, Play Billing 8.3.0)

Same ops and answers as StoreKitHandler on iOS: `status`, `products`, `buy`, `restore`, `scans`.
Subscriptions `com.addify.app.unlimited.monthly` and `com.addify.app.unlimited.yearly`, prices from Play.
Every purchase is acknowledged (on the purchase, and again on every status check for one that finished
while the app was closed). Without Play billing on the device (BILLING_UNAVAILABLE) status answers not Plus
and products is empty, so the page shows "Couldn't load prices right now."; a passing failure rejects and
the page asks again. The lifetime free-scan count is in SharedPreferences `addify_scans`, the only thing
Auto Backup carries (res/xml backup rules), so a reinstall with backup on keeps it.

## Share

ACTION_SEND text/plain (Instagram, TikTok). `ShareLinks.kt` picks the clip link out of the text.
Cold start loads `/share?url=<link>`; with the page up it calls `run(link)` exactly as EngineBridge.swift does
(busy: the share page; not a clip: `addifyNotAClip`). Back: the page first (paywall, player, a scan, a result
or another tab go back to Home), then WebView history, then out.

## Build

```
export JAVA_HOME=/opt/homebrew/opt/openjdk@17
echo "sdk.dir=$HOME/Library/Android/sdk" > local.properties
./gradlew assembleDebug        # app/build/outputs/apk/debug/app-debug.apk
./gradlew bundleRelease        # app/build/outputs/bundle/release/app-release.aab, signed with the upload key
```

The upload key and its passwords stay in `~/.addify-keys/` (keystore.properties is read by Gradle from
there and never copied into this repo). `store/play-icon-512.png` is the Play listing icon.

## Meta SDK (`MetaEvents.kt`, facebook-core 19.0.1)

Install and purchase measurement for Meta App Promotion ads, no ads in the app. Keys come from
`~/.addify-keys/meta.properties` (`appId`, `clientToken`); `ADDIFY_META_PROPERTIES` points a test build at
another file. No keys: `BuildConfig.META_ENABLED` is false, R8 drops the SDK code (release APK 1,360,563 bytes
against 1,508,019 with test keys), and nothing starts. The SDK's `FacebookInitProvider` and the AD_ID /
ACCESS_ADSERVICES_* permissions are removed in the manifest; AdvertiserIDCollectionEnabled is false.
