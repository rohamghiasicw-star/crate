import java.util.Properties

plugins {
    id("com.android.application")
}

// The upload key lives outside the repo (~/.addify-keys, chmod 600). Gradle reads the
// properties file from there; its values are never printed, logged or committed.
val keyProps = Properties().apply {
    val f = file(System.getProperty("user.home") + "/.addify-keys/keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
val hasUploadKey = keyProps.getProperty("storeFile") != null

// PUSH (Push.kt): the Firebase project's four public client values, from ~/.addify-keys/fcm.properties
// (appId, apiKey, projectId, senderId). No google-services.json and no Google Services plugin: the app
// starts Firebase itself. Missing file = PUSH_ENABLED false, and the page never offers the button.
val fcmProps = Properties().apply {
    val f = file(System.getProperty("user.home") + "/.addify-keys/fcm.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
fun fcm(k: String): String = (fcmProps.getProperty(k) ?: "").trim()
val hasFcm = listOf("appId", "apiKey", "projectId", "senderId").all { fcm(it).isNotEmpty() }

// META SDK (MetaEvents.kt): install + purchase measurement for Meta App Promotion ads. The Meta app's App ID and
// Client Token come from ~/.addify-keys/meta.properties (appId, clientToken), never from the repo. Missing or
// malformed = META_ENABLED false: the SDK is never initialised and makes no network request.
val metaProps = Properties().apply {
    // ADDIFY_META_PROPERTIES points a test build at another file (same override as ios/tools/meta_keys.sh).
    val f = file(System.getenv("ADDIFY_META_PROPERTIES") ?: (System.getProperty("user.home") + "/.addify-keys/meta.properties"))
    if (f.exists()) f.inputStream().use { load(it) }
}
val metaAppId = (metaProps.getProperty("appId") ?: "").trim().takeIf { it.isNotEmpty() && it.all(Char::isDigit) } ?: ""
val metaToken = (metaProps.getProperty("clientToken") ?: "").trim().takeIf { it.matches(Regex("[0-9a-fA-F]+")) } ?: ""
val hasMeta = metaAppId.isNotEmpty() && metaToken.isNotEmpty()

android {
    namespace = "com.addify.app"
    // The androidx libraries below need compileSdk 37 to compile against; targetSdk is what Play checks.
    compileSdk = 37

    defaultConfig {
        // Same id as the iOS bundle. A Play package name can never change after the first upload.
        applicationId = "com.addify.app"
        minSdk = 24
        // Play has required API 36 for new apps and updates since 31 Aug 2026
        // (developer.android.com/google/play/requirements/target-sdk). 35 would be refused at upload.
        targetSdk = 36
        versionCode = 3
        versionName = "1.1"

        // The one engine address, as ios/Addify/EngineConfig.swift (knownBaseURLs) has it.
        buildConfigField("String", "ENGINE_BASE", "\"https://addify.app\"")
        // The page opens its paywall only when ADDIFY_NATIVE.store is set (crate.html STORE).
        buildConfigField("boolean", "STORE_ENABLED", "true")
        buildConfigField("boolean", "PUSH_ENABLED", hasFcm.toString())
        buildConfigField("String", "FCM_APP_ID", "\"${fcm("appId")}\"")
        buildConfigField("String", "FCM_API_KEY", "\"${fcm("apiKey")}\"")
        buildConfigField("String", "FCM_PROJECT_ID", "\"${fcm("projectId")}\"")
        buildConfigField("String", "FCM_SENDER_ID", "\"${fcm("senderId")}\"")
        buildConfigField("boolean", "META_ENABLED", hasMeta.toString())
        buildConfigField("String", "META_APP_ID", "\"$metaAppId\"")
        buildConfigField("String", "META_CLIENT_TOKEN", "\"$metaToken\"")
    }

    buildFeatures {
        buildConfig = true
    }

    signingConfigs {
        create("upload") {
            if (hasUploadKey) {
                val sf = keyProps.getProperty("storeFile")
                storeFile = if (sf.startsWith("/")) file(sf) else file(System.getProperty("user.home") + "/.addify-keys/" + sf)
                storePassword = keyProps.getProperty("storePassword")
                keyAlias = keyProps.getProperty("keyAlias")
                keyPassword = keyProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            if (hasUploadKey) signingConfig = signingConfigs.getByName("upload")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.19.1")
    implementation("androidx.appcompat:appcompat:1.8.0")
    implementation("androidx.activity:activity-ktx:1.13.0")
    implementation("androidx.webkit:webkit:1.18.0")
    implementation("androidx.browser:browser:1.9.0")
    // Play Billing 7 stopped being accepted for new apps on 31 Aug 2026 (extension ended 1 Nov 2026);
    // 8.x is accepted until 31 Aug 2027 (developer.android.com/google/play/billing/deprecation-faq).
    implementation("com.android.billingclient:billing-ktx:8.3.0")
    // PUSH: FCM for "we'll notify you when the exact edit is found" (Push.kt). Started by hand, never auto-init.
    implementation("com.google.firebase:firebase-messaging:26.0.3")
    // META SDK: app events only (no Login, no Share). 19.0.1 is the first release that logs purchases made with
    // Play Billing 8 ("Fixed support for in-app purchase events with Google Play Billing Library 8", CHANGELOG).
    implementation("com.facebook.android:facebook-core:19.0.1")
}
