plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val abi = (findProperty("phoneAbi") ?: "arm64-v8a").toString()
val number = (findProperty("number") ?: "1").toString().toInt()

android {
    namespace = "com.fbmeylis.dziwnystudio"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.fbmeylis.dziwnystudio"
        minSdk = 29
        targetSdk = 34
        versionCode = number
        versionName = "1.$number"
        ndk { abiFilters += abi }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            // Left unsigned here on purpose: this repository is public, and the signing key is not in it.
        }
    }
    buildFeatures { buildConfig = true }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    sourceSets["main"].jniLibs.srcDir("../ffmpeg/out")
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("studio"))
    // FFmpeg is a program, and Android can only start programs that are unpacked on installation.
    packaging { jniLibs { useLegacyPackaging = true; keepDebugSymbols += "**/libffmpeg.so" } }
}

chaquopy {
    defaultConfig {
        version = "3.13"
        pip { install("flask>=3.0,<4"); install("requests>=2.31,<3"); install("pillow==11.0.0") }
    }
}

// The studio itself is the same code as on the Mac. It travels as one file and is unpacked on the first start.
val packStudio = tasks.register<Zip>("packStudio") {
    from("../../studio") { exclude("__pycache__", "requirements.txt") }
    archiveFileName = "studio.zip"
    destinationDirectory = layout.buildDirectory.dir("studio")
}
tasks.named("preBuild") { dependsOn(packStudio) }

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-ktx:1.9.3")
}
