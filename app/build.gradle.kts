import java.nio.file.Files
import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.chaquo)
}

android {
    namespace = "com.example.easymonitor"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.example.easymonitor"
        minSdk = 28
        targetSdk = 37
        versionCode = 1
        versionName = "1.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    sourceSets {
        getByName("main") {
            // Python source directory is 'src/main/python' by default.
            // If you need to change it, use:
            // (this as ExtensionAware).extensions.getByName<SourceDirectorySet>("python").srcDir("...")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    buildFeatures {
        compose = true
    }

    packaging {
        resources {
            excludes += "**/desktop.ini"
        }
    }

    androidResources {
        ignoreAssetsPattern = "!.svn:!.git:!.ds_store:!*.scc:.*:<dir>_*:!CVS:!thumbs.db:!picasa.ini:!*~:!desktop.ini:!*.ini"
    }
}

val pythonBuildPath = providers.gradleProperty("chaquopy.buildPython").orNull
    ?: providers.fileContents(rootProject.layout.projectDirectory.file("local.properties")).asText.orNull
        ?.let { contents ->
            Properties().apply { load(contents.reader()) }.getProperty("chaquopy.buildPython")
        }

extensions.configure<com.chaquo.python.ChaquopyExtension>("chaquopy") {
    defaultConfig {
        version = "3.12"
        pythonBuildPath?.let { buildPython(it) }
        pip {
            install("numpy<2.0.0")
        }
    }
}

dependencies {
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.material.icons.extended)
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.graphics)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.kotlinx.coroutines.android)
    testImplementation(libs.junit)
    androidTestImplementation(platform(libs.androidx.compose.bom))
    androidTestImplementation(libs.androidx.compose.ui.test.junit4)
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(libs.androidx.junit)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
    debugImplementation(libs.androidx.compose.ui.tooling)
}

tasks.register("deleteDesktopIni") {
    doLast {
        val root = projectDir
        if (root.exists()) {
            root.walkBottomUp().forEach { file ->
                if (file.isFile && file.name.equals("desktop.ini", ignoreCase = true)) {
                    try {
                        file.setWritable(true)
                        val path = file.toPath()
                        try { Files.setAttribute(path, "dos:readonly", false) } catch (_: Throwable) {}
                        try { Files.setAttribute(path, "dos:hidden", false) } catch (_: Throwable) {}
                        try { Files.setAttribute(path, "dos:system", false) } catch (_: Throwable) {}
                        Files.deleteIfExists(path)
                    } catch (_: Throwable) {
                        file.delete()
                    }
                }
            }
        }
    }
}

tasks.matching {
    it.name == "preBuild" ||
    it.name == "clean" ||
    (it.name.startsWith("merge") && it.name.endsWith("Resources")) ||
    (it.name.startsWith("package") && it.name.endsWith("Resources")) ||
    it.name.contains("Python", ignoreCase = true)
}.configureEach {
    dependsOn("deleteDesktopIni")
}

