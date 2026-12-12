# Addify for Android

One Activity with a full-screen WebView on https://addify.app, the same page the iPhone app loads
(ios/Addify/EngineConfig.swift). Package `com.addify.app`, minSdk 24, targetSdk 36 (Play has refused
anything lower for new apps since 31 Aug 2026), versionCode 2, versionName 1.1.0 (an upgrade of the 1.0 build from Thu 10 Dec 2026, branch android-1210, versionCode 1).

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
