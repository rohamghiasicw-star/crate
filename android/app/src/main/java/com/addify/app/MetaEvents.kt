package com.addify.app

import android.app.Application
import android.util.Log
import com.facebook.FacebookSdk

/* META SDK, the Android side of ios/Addify/MetaEvents.swift (Monday 14 Dec 2026 update). Measures installs and
   Addify Plus purchases for Meta App Promotion ads. No ads in the app, no Facebook Login, no advertising ID.
   - The SDK's own start-up provider is removed in the manifest, so nothing runs until start() below.
   - start() is a no-op unless the build read ~/.addify-keys/meta.properties (BuildConfig.META_ENABLED).
   - Once started, automatic app events (install, app open) and Play Billing purchase logging run by themselves
     (facebook-core 19.0.1 logs Billing 8 purchases and subscriptions; manifest AutoLogAppEventsEnabled true).
   - AdvertiserIDCollectionEnabled false in the manifest, and the AD_ID permission is stripped. */
object MetaEvents {
    @Volatile private var started = false

    fun start(app: Application) {
        if (started || !BuildConfig.META_ENABLED) return
        started = true
        try {
            FacebookSdk.setApplicationId(BuildConfig.META_APP_ID)
            FacebookSdk.setClientToken(BuildConfig.META_CLIENT_TOKEN)
            @Suppress("DEPRECATION")
            FacebookSdk.sdkInitialize(app)
        } catch (e: Exception) {
            // Measurement must never take the app down.
            Log.w("Addify", "Meta SDK did not start: ${e.javaClass.simpleName}")
        }
    }
}
