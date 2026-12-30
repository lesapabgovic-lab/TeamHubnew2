plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val configuredServer = (project.findProperty("teamHubUrl") as String?)?.trim()
    ?.takeIf { it.isNotEmpty() }
    ?: "http://127.0.0.1:5000"
val escapedServer = configuredServer.replace("\\", "\\\\").replace("\"", "\\\"")

android {
    namespace = "com.teamhub.mobile"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.teamhub.mobile"
        minSdk = 26
        targetSdk = 35
        versionCode = 17
        versionName = "0.17.0-alpha01"
        buildConfigField("String", "DEFAULT_SERVER_URL", "\"$escapedServer\"")
    }

    buildFeatures {
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
            isDebuggable = true
        }
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    packaging {
        resources {
            excludes += setOf("META-INF/AL2.0", "META-INF/LGPL2.1")
        }
    }
}

dependencies {
    implementation("androidx.activity:activity-ktx:1.10.1")
    implementation("androidx.core:core-ktx:1.15.0")
}
