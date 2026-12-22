# VASAN – Standalone Mobile & Personal AI Assistant

A privacy-first, ultra-fast personal AI assistant inspired by Iron Man's JARVIS, featuring a **100% standalone Android app (`VASAN`)** for Motorola Edge 70 Fusion (zero laptop server required) alongside the full Windows AI Brain & Desktop modules.

---

## Standalone Mobile App: `VASAN` (`android/NOVAAndroid/`)

Runs **100% locally on your Android phone** with **zero server needed** and an advanced **Purple / Lavender holographic HUD**:

- **Ultra-Fast On-Device AI Brain** (`LocalVasanBrain.kt` + `VasanMemoryDb.kt`):
  - Instant (`<50ms`) responses for time/date, arithmetic/percentage math, saved facts/preferences, tasks & reminders (on-device SQLite `vasan_mobile_memory.db`), and free DuckDuckGo/Wikipedia instant answers when online.
  - Bilingual **English** and **Tamil (தமிழ்)** understanding and speech output.
- **100% On-Device Speech Recognition & Single-Pass Voice Lock** (`OfflineAsrRecognizer.kt` + `VoicePrintVerifier.kt` + `sherpa-onnx`):
  - Bundled **Moonshine Tiny EN** (`encoder_model.ort` + `decoder_model_merged.ort` + `tokens.txt`) recognizes English commands completely offline on-device without relying on Google/Motorola background `SpeechRecognizer`.
  - Bundled NeMo SpeakerNet (`speaker_model.onnx`) verifies your enrolled voiceprint and transcribes your spoken command **in a single pass** (`threshold = 0.44f`).
  - Tamil (`தமிழ்`) uses Android `SpeechRecognizer` (`ta-IN`) with automatic system voice prompt fallback.
- **Fast Wake-Up & Reliable Speech Output** (`VoiceManager.kt`):
  - **`HEY VASAN`** wake mode listens locally on-device (`"Hey Vasan, open WhatsApp"` executes immediately in one utterance, or say `"Hey Vasan"` then your command).
  - Pre-warmed `TextToSpeech` (`1.06f` rate) routed explicitly over `USAGE_MEDIA` / `STREAM_MUSIC`, releasing `AudioRecord` / `SpeechRecognizer` cleanly before speaking, with Google TTS engine & locale fallbacks plus an in-app **Test Voice Out** check.
- **Full Mobile Controls** (`DeviceActions.kt`):
  - Open any installed Android app (`WhatsApp`, `YouTube`, `Chrome`, `Instagram`, `Maps`, etc.)
  - Flashlight toggle, alarms & timers, phone battery & storage stats
  - Volume control (`up`, `down`, `mute`, `max`), media controls (`play/pause`, `next`, `previous`), Wi-Fi / Bluetooth / Settings shortcuts
  - Contacts lookup + Phone calls & SMS composer with **explicit confirmation**
  - Google Maps navigation, YouTube search, Google search, and **on-device Camera OCR** (Google ML Kit `text-recognition`)
- **Advanced Purple / Lavender Holographic HUD** (`JarvisHud.kt`):
  - Deep cosmic violet backdrop (`#05020E` → `#140933` → `#241056`) with lavender neon (`#C084FC`, `#E9D5FF`, `#E879F9`)
  - 7-layer animated arc-reactor core with 60-tick telemetry dial, 64-bar radial spectrum, interlocking rotating hexagon + triangle lattice, dual-mirrored neon equalizer, live latency badge, and Tasks/History drawers.

---

## Build & Install `VASAN` APK on Android

```powershell
$env:JAVA_HOME = "D:\Android\jdk\jdk-17.0.21.1+2"
$env:ANDROID_HOME = "D:\Android\Sdk"
$env:GRADLE_USER_HOME = "D:\Android\gradle-cache"
cd android\NOVAAndroid
& "D:\Android\gradle\gradle-8.10.2\bin\gradle.bat" testDebugUnitTest assembleDebug --no-daemon
```

Install via USB (`adb`):
```powershell
& "D:\Android\Sdk\platform-tools\adb.exe" install -r "android\NOVAAndroid\app\build\outputs\apk\debug\app-debug.apk"
```

---

## Optional Windows Desktop Modules (`brain/`, `desktop/`, `shared/`)

- FastAPI + SQLite + Ollama (`qwen3:4b-instruct` & `qwen3:4b`) backend + PySide6 JARVIS HUD + Windows automation (`24/24` pytest passing):
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
