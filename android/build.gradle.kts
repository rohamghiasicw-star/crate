// AGP 9.x compiles Kotlin itself (built-in Kotlin), so there is no kotlin-android plugin here.
// https://developer.android.com/build/migrate-to-built-in-kotlin
plugins {
    id("com.android.application") version "9.5.3" apply false
}
