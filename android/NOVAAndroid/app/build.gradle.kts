import java.io.File
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.nio.file.Files
import java.nio.file.StandardCopyOption

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

fun ensureRemoteAsset(target: File, url: String) {
    if (target.exists() && target.length() > 1024L * 1024L) return
    target.parentFile.mkdirs()
    println("Downloading missing voice asset: ${target.name}")
    val client = HttpClient.newBuilder()
        .followRedirects(HttpClient.Redirect.ALWAYS)
        .build()
    val request = HttpRequest.newBuilder().uri(URI.create(url)).GET().build()
    val temp = File(target.parentFile, "${target.name}.tmp")
    val response = client.send(request, HttpResponse.BodyHandlers.ofFile(temp.toPath()))
    if (response.statusCode() in 200..299) {
        Files.move(temp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
    } else {
        temp.delete()
        throw GradleException("Failed to download $url (HTTP ${response.statusCode()})")
    }
}

val sherpaAarFile = file("libs/sherpa-onnx-static-link-onnxruntime-2.0.4.aar")
val speakerModelFile = file("src/main/assets/speaker_model.onnx")
val moonshineEncoderFile = file("src/main/assets/moonshine/encoder_model.ort")
val moonshineMergedFile = file("src/main/assets/moonshine/decoder_model_merged.ort")
val moonshineTokensFile = file("src/main/assets/moonshine/tokens.txt")

ensureRemoteAsset(
    sherpaAarFile,
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.4/sherpa-onnx-static-link-onnxruntime-2.0.4.aar"
)
ensureRemoteAsset(
    speakerModelFile,
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/nemo_en_speakerverification_speakernet.onnx"
)
if (!moonshineEncoderFile.exists() || !moonshineMergedFile.exists() || !moonshineTokensFile.exists()) {
    val tmpTar = file("${layout.buildDirectory.get().asFile}/tmp/moonshine.tar.bz2")
    val tmpOut = file("${layout.buildDirectory.get().asFile}/tmp/moonshine_extract")
    ensureRemoteAsset(
        tmpTar,
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-moonshine-tiny-en-quantized-2026-02-27.tar.bz2"
    )
    tmpOut.mkdirs()
    val rc = ProcessBuilder("tar", "-xjf", tmpTar.absolutePath, "-C", tmpOut.absolutePath)
        .inheritIO()
        .start()
        .waitFor()
    if (rc != 0) throw GradleException("Failed to extract Moonshine ASR archive (exit=$rc)")
    val unpacked = file("${tmpOut.absolutePath}/sherpa-onnx-moonshine-tiny-en-quantized-2026-02-27")
    moonshineEncoderFile.parentFile.mkdirs()
    Files.copy(File(unpacked, "encoder_model.ort").toPath(), moonshineEncoderFile.toPath(), StandardCopyOption.REPLACE_EXISTING)
    Files.copy(File(unpacked, "decoder_model_merged.ort").toPath(), moonshineMergedFile.toPath(), StandardCopyOption.REPLACE_EXISTING)
    Files.copy(File(unpacked, "tokens.txt").toPath(), moonshineTokensFile.toPath(), StandardCopyOption.REPLACE_EXISTING)
}

android {
    namespace = "com.novajarvis.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.novajarvis.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 2
        versionName = "2.0.0-vasan"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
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
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.6")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    implementation("com.google.mlkit:text-recognition:16.0.1")
    implementation(files(sherpaAarFile))

    testImplementation("junit:junit:4.13.2")
}
