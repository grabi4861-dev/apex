import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.linuxsujith.apexremote"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.linuxsujith.apexremote"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    val keystorePropsFile = rootProject.file("keystore.properties")
    val envKeystorePath = System.getenv("APEX_KEYSTORE_PATH")
    signingConfigs {
        if (keystorePropsFile.isFile) {
            create("release") {
                val props = Properties().apply { keystorePropsFile.inputStream().use { load(it) } }
                storeFile = rootProject.file(props.getProperty("storeFile"))
                storePassword = props.getProperty("storePassword")
                keyAlias = props.getProperty("keyAlias")
                keyPassword = props.getProperty("keyPassword")
            }
        } else if (!envKeystorePath.isNullOrBlank() && file(envKeystorePath).isFile) {
            create("release") {
                storeFile = file(envKeystorePath)
                storePassword = System.getenv("APEX_KEYSTORE_PASSWORD") ?: ""
                keyAlias = System.getenv("APEX_KEY_ALIAS") ?: "apex_release"
                keyPassword = System.getenv("APEX_KEY_PASSWORD") ?: ""
            }
        }
    }

    buildTypes {
        debug {
            isMinifyEnabled = false
            applicationIdSuffix = ""
        }
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
            signingConfigs.findByName("release")?.let { signingConfig = it }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        viewBinding = true
        buildConfig = true
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.1")
    implementation("com.google.android.material:material:1.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")

    // Secure HTTPS + WSS transport with certificate pinning
    implementation("com.squareup.okhttp3:okhttp:4.12.0")

    // Battery-efficient background health alert sync
    implementation("androidx.work:work-runtime-ktx:2.9.1")

    // Native Android Biometric Authentication (fingerprint + device credential fallback)
    implementation("androidx.biometric:biometric:1.1.0")

    // QR Code Pairing Scanner & On-Device Document OCR (CameraX + ML Kit)
    implementation("androidx.camera:camera-core:1.4.1")
    implementation("androidx.camera:camera-camera2:1.4.1")
    implementation("androidx.camera:camera-lifecycle:1.4.1")
    implementation("androidx.camera:camera-view:1.4.1")
    implementation("com.google.mlkit:barcode-scanning:17.2.0")
    implementation("com.google.mlkit:text-recognition:16.0.1")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20180813")
}
