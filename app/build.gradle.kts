plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

val bundledServerAssets = layout.buildDirectory.dir("generated/ethosAssets")
val packageEthosServer by tasks.registering(Zip::class) {
    from(rootProject.layout.projectDirectory.dir("server/ethos")) { into("ethos") }
    from(rootProject.layout.projectDirectory.dir("website/ethos")) { into("ethos") }
    exclude("**/__pycache__/**", "**/*.pyc")
    archiveFileName.set("ethos-server.zip")
    destinationDirectory.set(bundledServerAssets)
    isPreserveFileTimestamps = false
    isReproducibleFileOrder = true
    duplicatesStrategy = DuplicatesStrategy.FAIL
}

android {
    namespace = "ai.ethos.agent"
    compileSdk = 35
    sourceSets.getByName("main").assets.srcDir(bundledServerAssets)

    defaultConfig {
        applicationId = "ai.ethos.agent"
        minSdk = 29
        // Local runtime executes Ubuntu binaries from app data via PRoot.
        // Android 10+ blocks exec() from app data for targetSdk >= 29 (W^X),
        // so keep target 28 (same approach as Termux).
        targetSdk = 28
        versionCode = 31
        versionName = "0.5.8"
        ndk {
            abiFilters += "arm64-v8a"
        }
    }

    val ciKeystore = System.getenv("ETHOS_KEYSTORE_FILE")
    val useCiKeystore = !ciKeystore.isNullOrBlank() && file(ciKeystore).isFile

    signingConfigs {
        if (useCiKeystore) {
            create("ciDebug") {
                storeFile = file(ciKeystore!!)
                storePassword = System.getenv("ETHOS_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ETHOS_KEY_ALIAS")
                keyPassword = System.getenv("ETHOS_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        debug {
            if (useCiKeystore) {
                signingConfig = signingConfigs.getByName("ciDebug")
            }
        }
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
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
        compose = true
        buildConfig = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
        jniLibs {
            keepDebugSymbols += "**/libloader.so"
        }
    }
}

tasks.named("preBuild") {
    dependsOn(packageEthosServer)
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.navigation:navigation-compose:2.8.5")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("io.coil-kt:coil-svg:2.7.0")
    implementation("org.apache.commons:commons-compress:1.27.1")

    debugImplementation("androidx.compose.ui:ui-tooling")
    testImplementation("junit:junit:4.13.2")
}
