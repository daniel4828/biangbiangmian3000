import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val appVersionCode = (project.findProperty("versionCode") as String?)?.toInt() ?: 1

android {
    namespace = "eu.danielschreiber.biang"
    compileSdk = 36

    defaultConfig {
        applicationId = "eu.danielschreiber.biang"
        minSdk = 29
        targetSdk = 36
        versionCode = appVersionCode
        versionName = "1.$appVersionCode"
    }

    buildFeatures {
        buildConfig = true
    }

    // The release key is not in the repo; without BIANG_KEYSTORE the APK stays unsigned.
    signingConfigs {
        System.getenv("BIANG_KEYSTORE")?.takeIf { it.isNotEmpty() }?.let { path ->
            create("release") {
                storeFile = file(path)
                storePassword = System.getenv("BIANG_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("BIANG_KEY_ALIAS")
                keyPassword = System.getenv("BIANG_KEYSTORE_PASSWORD")
            }
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
        }
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    lint {
        abortOnError = true
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

dependencies {
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.1.0")
    testImplementation("junit:junit:4.13.2")
}
