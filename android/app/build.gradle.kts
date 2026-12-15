plugins {
    id("com.android.application")
}

val repoRoot = project.projectDir.parentFile.parentFile.absolutePath.replace("\\", "/")
val rexSdkDir = (findProperty("rexSdkDir") as String?) ?: "$repoRoot/rexglue-sdk"

android {
    namespace = "com.nacho.recomp"
    compileSdk = 35
    ndkVersion = "27.3.13750724"

    defaultConfig {
        applicationId = "com.nacho.recomp"
        minSdk = 29
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"

        ndk {
            abiFilters += "arm64-v8a"
        }

        externalNativeBuild {
            cmake {
                arguments += listOf(
                    // Cache-bust epoch: the CI cache (fixed key, never
                    // re-saved on exact hit) restores a stale
                    // android/app/.cxx whose metadata AGP would trust,
                    // skipping reconfigure and compiling cache-restored
                    // debris (run #49: template native-lib.cpp against
                    // another runner's sysroot, 'jni.h' not found).
                    // Changing any cmake argument makes AGP wipe .cxx
                    // and reconfigure from scratch. Bump this number
                    // whenever the restored cache smells poisoned again.
                    "-DNACHO_CACHE_EPOCH=2",
                    "-DANDROID_STL=c++_shared",
                    "-DCMAKE_BUILD_TYPE=Release",
                    "-DREX_PROJECT_ROOT=$repoRoot",
                    "-DREXSDK_DIR=$rexSdkDir",
                    "-DDCC_GENERATED_DIR=$repoRoot/generated",
                )
                cppFlags += "-std=c++23"
            }
        }
    }

    externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
            version = "3.30.5"
        }
    }

    buildTypes {
        debug {
            isDebuggable = true
            isJniDebuggable = true
        }
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    sourceSets {
        getByName("main").java.srcDir("$rexSdkDir/thirdparty/sdl3/android-project/app/src/main/java")
    }

    packaging {
        jniLibs {
            useLegacyPackaging = true
        }
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }

    buildFeatures {
        buildConfig = false
        prefab = false
    }

    lint {
        abortOnError = false
        checkReleaseBuilds = false
    }
}
