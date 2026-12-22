package com.novajarvis.app

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Bundle
import android.speech.RecognizerIntent
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {

    private lateinit var memoryDb: VasanMemoryDb
    private lateinit var localBrain: LocalVasanBrain
    private lateinit var deviceActions: DeviceActions
    private lateinit var voiceManager: VoiceManager
    private lateinit var voiceVerifier: VoicePrintVerifier
    private lateinit var offlineAsr: OfflineAsrRecognizer

    private var uiState by mutableStateOf(AssistantUiState.IDLE)
    private var audioLevel by mutableFloatStateOf(0f)
    private var micGranted by mutableStateOf(false)
    private var voiceEnrolled by mutableStateOf(false)
    private var voiceLockEnabled by mutableStateOf(false)
    private var enrollmentStep by mutableIntStateOf(0)
    private var enrollmentStatus by mutableStateOf("")
    private var flashlightOn by mutableStateOf(false)
    private var wakeModeEnabled by mutableStateOf(false)
    private var selectedLanguage by mutableStateOf("auto")
    private var heardText by mutableStateOf("Tap Lock (top right) to enroll your voice, then say 'Hey Vasan'.")
    private var replyText by mutableStateOf("Hey! I'm Vasan, running 100% locally on your phone.")
    private var latencyMs by mutableStateOf<Long?>(null)
    private var pendingConfirmationText by mutableStateOf<String?>(null)
    private var pendingCallTarget: String? = null
    private var pendingSmsTarget: String? = null
    private var historyItems by mutableStateOf<List<HistoryItem>>(emptyList())
    private var tasks by mutableStateOf<List<VasanTask>>(emptyList())
    private var savedFacts by mutableStateOf<Map<String, String>>(emptyMap())

    private var wakeJob: Job? = null
    private var wakeRestartJob: Job? = null
    private var wakeAwaitingCommand = false
    private var pendingMicAfterPermission: (() -> Unit)? = null

    private val speechIntentLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            val matches = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
            val spoken = matches?.firstOrNull().orEmpty().trim()
            if (spoken.isNotEmpty()) {
                handleCommandTranscript(spoken)
                return@registerForActivityResult
            }
        }
        uiState = AssistantUiState.IDLE
        heardText = "No speech captured."
    }

    private val micPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        micGranted = granted
        if (granted) {
            pendingMicAfterPermission?.invoke()
            pendingMicAfterPermission = null
        } else {
            wakeModeEnabled = false
            uiState = AssistantUiState.ERROR
            replyText = "Microphone permission is required for voice commands."
        }
    }

    private val cameraLauncher = registerForActivityResult(
        ActivityResultContracts.TakePicturePreview(),
    ) { bitmap: Bitmap? ->
        if (bitmap == null) {
            uiState = AssistantUiState.IDLE
            return@registerForActivityResult
        }
        handleCameraBitmap(bitmap)
    }

    private val cameraPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        if (granted) {
            cameraLauncher.launch(null)
        } else {
            replyText = "Camera permission is required to scan text."
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        memoryDb = VasanMemoryDb(this)
        localBrain = LocalVasanBrain(memoryDb)
        deviceActions = DeviceActions(this)
        voiceVerifier = VoicePrintVerifier(this)
        offlineAsr = OfflineAsrRecognizer(this)
        refreshVoiceLockState()
        refreshDrawerData()

        lifecycleScope.launch {
            voiceVerifier.warmup()
            offlineAsr.warmup()
        }

        micGranted = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.RECORD_AUDIO,
        ) == PackageManager.PERMISSION_GRANTED

        voiceManager = VoiceManager(
            context = this,
            onRmsLevel = { lvl -> audioLevel = lvl },
            onPartialResult = { partial -> heardText = partial },
            onResult = { spoken -> handleCommandTranscript(spoken) },
            onError = { err, transient ->
                if (wakeModeEnabled && pendingConfirmationText == null) {
                    heardText = if (transient) "Listening for 'Hey Vasan'..." else err
                    wakeRestartJob?.cancel()
                    wakeRestartJob = lifecycleScope.launch {
                        delay(if (transient) 350L else 1200L)
                        if (wakeModeEnabled) startWakeGateLoop()
                    }
                } else {
                    uiState = if (transient) AssistantUiState.IDLE else AssistantUiState.ERROR
                    heardText = err
                    if (!transient) replyText = err
                }
            },
            onNeedIntentFallback = { intent ->
                try {
                    speechIntentLauncher.launch(intent)
                } catch (_: Exception) {
                    uiState = AssistantUiState.ERROR
                    replyText = "No Google speech recognizer app found on phone. Type a command or install Google app."
                }
            },
            onSpeakingChanged = { speaking ->
                if (speaking) {
                    uiState = AssistantUiState.SPEAKING
                    audioLevel = 0.48f
                } else {
                    audioLevel = 0f
                    if (pendingConfirmationText == null) {
                        uiState = AssistantUiState.IDLE
                        if (wakeModeEnabled) {
                            wakeRestartJob?.cancel()
                            wakeRestartJob = lifecycleScope.launch {
                                delay(250L)
                                if (wakeModeEnabled) startWakeGateLoop()
                            }
                        }
                    }
                }
            },
            onTtsStatus = { ok, msg ->
                if (!ok) {
                    replyText = msg
                }
            },
        )

        setContent {
            VasanHudScreen(
                uiState = uiState,
                audioLevel = audioLevel,
                micGranted = micGranted,
                voiceEnrolled = voiceEnrolled,
                voiceLockEnabled = voiceLockEnabled,
                enrollmentStep = enrollmentStep,
                enrollmentStatus = enrollmentStatus,
                flashlightOn = flashlightOn,
                wakeModeEnabled = wakeModeEnabled,
                selectedLanguage = selectedLanguage,
                heardText = heardText,
                replyText = replyText,
                latencyMs = latencyMs,
                pendingConfirmationText = pendingConfirmationText,
                historyItems = historyItems,
                tasks = tasks,
                savedFacts = savedFacts,
                onSpeakClick = {
                    ensureMicPermission {
                        if (selectedLanguage == "ta") {
                            if (voiceLockEnabled) {
                                verifyThenListen()
                            } else {
                                startCommandSpeechRecognizer()
                            }
                        } else {
                            captureAndRecognizeSinglePass()
                        }
                    }
                },
                onStopClick = {
                    stopAllAudio()
                },
                onToggleFlashlight = {
                    val (ok, msg) = deviceActions.setFlashlight(!flashlightOn)
                    if (ok) flashlightOn = !flashlightOn
                    speakReply(msg, selectedLanguage)
                },
                onToggleWakeMode = {
                    wakeModeEnabled = !wakeModeEnabled
                    if (wakeModeEnabled) {
                        ensureMicPermission { startWakeGateLoop() }
                    } else {
                        wakeAwaitingCommand = false
                        wakeJob?.cancel()
                        wakeRestartJob?.cancel()
                        voiceVerifier.cancelCapture()
                        voiceManager.stopListening()
                        uiState = AssistantUiState.IDLE
                    }
                },
                onToggleVoiceLock = {
                    if (voiceVerifier.isEnrolled()) {
                        voiceVerifier.setVoiceLockEnabled(!voiceLockEnabled)
                        refreshVoiceLockState()
                    }
                },
                onStartEnrollment = {
                    ensureMicPermission { runVoiceEnrollment() }
                },
                onTestVoiceMatch = {
                    ensureMicPermission { runVoiceMatchTest() }
                },
                onTestSpeakerTts = {
                    val msg = if (voiceManager.isMediaVolumeZero()) {
                        "Your media volume is zero! Turn up media volume."
                    } else {
                        "Hey! I'm Vasan, and my voice output is working loud and clear."
                    }
                    speakReply(msg, selectedLanguage)
                },
                onClearVoiceprint = {
                    voiceVerifier.clearVoiceprint()
                    refreshVoiceLockState()
                    enrollmentStatus = "Voiceprint cleared."
                },
                onCameraAsk = { launchCameraForVision() },
                onLanguageChange = { selectedLanguage = it },
                onRefreshDrawerData = { refreshDrawerData() },
                onClearHistory = {
                    memoryDb.clearHistory()
                    refreshDrawerData()
                },
                onCompleteTask = { id ->
                    memoryDb.completeTask(id)
                    refreshDrawerData()
                },
                onConfirmAction = { confirmed -> resolvePendingConfirmation(confirmed) },
                onSubmitTextCommand = { cmd -> handleCommandTranscript(cmd) },
            )
        }
    }

    private fun refreshVoiceLockState() {
        voiceEnrolled = voiceVerifier.isEnrolled()
        voiceLockEnabled = voiceVerifier.isVoiceLockEnabled()
    }

    private fun refreshDrawerData() {
        historyItems = memoryDb.getRecentMessages(40)
        tasks = memoryDb.listTasks(onlyPending = false)
        savedFacts = memoryDb.getAllFacts()
    }

    private fun ensureMicPermission(onReady: () -> Unit) {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            micGranted = true
            onReady()
        } else {
            pendingMicAfterPermission = onReady
            micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    private fun stopAllAudio() {
        wakeModeEnabled = false
        wakeAwaitingCommand = false
        wakeJob?.cancel()
        wakeRestartJob?.cancel()
        voiceVerifier.cancelCapture()
        voiceManager.stopListening()
        voiceManager.stopSpeaking()
        uiState = AssistantUiState.IDLE
    }

    private fun playReadyChime() {
        try {
            val tg = ToneGenerator(AudioManager.STREAM_MUSIC, 70)
            tg.startTone(ToneGenerator.TONE_PROP_BEEP, 110)
            lifecycleScope.launch {
                delay(150)
                tg.release()
            }
        } catch (_: Exception) {
        }
    }

    private fun runVoiceEnrollment() {
        stopAllAudio()
        lifecycleScope.launch {
            val samples = mutableListOf<FloatArray>()
            enrollmentStatus = "Get ready — say 'Hey Vasan' 3 times."
            for (step in 1..3) {
                enrollmentStep = step
                uiState = AssistantUiState.LISTENING
                enrollmentStatus = "Sample $step/3: Speak 'Hey Vasan' now..."
                val pcm = voiceVerifier.captureSpeechBurst(
                    onLevel = { lvl -> audioLevel = lvl },
                    waitTimeoutMs = 15000L,
                    speechDurationMs = 1700L,
                )
                if (pcm == null) {
                    enrollmentStep = 0
                    uiState = AssistantUiState.ERROR
                    enrollmentStatus = "Did not hear speech on sample $step. Try again."
                    return@launch
                }
                uiState = AssistantUiState.THINKING
                val ok = voiceVerifier.enrollSample(pcm, samples)
                if (!ok) {
                    enrollmentStep = 0
                    uiState = AssistantUiState.ERROR
                    enrollmentStatus = "Failed to extract voiceprint. Try again."
                    return@launch
                }
                if (step < 3) delay(350)
            }
            enrollmentStep = 0
            refreshVoiceLockState()
            uiState = AssistantUiState.IDLE
            enrollmentStatus = "Voiceprint enrolled! VASAN is now locked to your voice only."
            speakReply("Got it! I learned your voice. Now I will only respond to you.", selectedLanguage)
        }
    }

    private fun runVoiceMatchTest() {
        stopAllAudio()
        lifecycleScope.launch {
            uiState = AssistantUiState.LISTENING
            enrollmentStatus = "Speak a short sentence now to test your voice..."
            val pcm = voiceVerifier.captureSpeechBurst(
                onLevel = { lvl -> audioLevel = lvl },
                waitTimeoutMs = 10000L,
                speechDurationMs = 1650L,
            )
            if (pcm == null) {
                uiState = AssistantUiState.IDLE
                enrollmentStatus = "No speech detected."
                return@launch
            }
            uiState = AssistantUiState.THINKING
            val res = voiceVerifier.verifySamples(pcm)
            uiState = AssistantUiState.IDLE
            enrollmentStatus = res.message
            speakReply(res.message, selectedLanguage)
        }
    }

    private fun captureAndRecognizeSinglePass() {
        val prevWake = wakeJob
        prevWake?.cancel()
        wakeRestartJob?.cancel()
        wakeAwaitingCommand = false
        voiceVerifier.cancelCapture()
        voiceManager.stopListening()
        voiceManager.stopSpeaking()

        wakeJob = lifecycleScope.launch {
            prevWake?.join()
            uiState = AssistantUiState.LISTENING
            heardText = if (voiceLockEnabled) {
                "Listening (My Voice Only) — speak your command..."
            } else {
                "Listening — speak your command..."
            }
            val pcm = voiceVerifier.captureSpeechBurst(
                onLevel = { lvl -> audioLevel = lvl },
                waitTimeoutMs = 9500L,
                speechDurationMs = 6000L,
                silenceStopMs = 650L,
                minSpeechMs = 400L,
            )
            if (pcm == null) {
                uiState = AssistantUiState.IDLE
                heardText = "No speech detected — tap Mic and speak closer."
                return@launch
            }
            uiState = AssistantUiState.THINKING
            val tStart = System.currentTimeMillis()
            if (voiceLockEnabled) {
                val check = voiceVerifier.verifySamples(pcm)
                if (!check.accepted) {
                    uiState = AssistantUiState.ERROR
                    heardText = "Unauthorized voice"
                    replyText = check.message
                    return@launch
                }
            }
            val spoken = try {
                offlineAsr.transcribe(pcm)
            } catch (_: Exception) {
                ""
            }
            if (spoken.isBlank()) {
                uiState = AssistantUiState.IDLE
                heardText = "Didn't catch clear words — tap Mic and speak clearly."
                return@launch
            }
            heardText = spoken
            val cleaned = WakeWordParser.stripWakePrefix(spoken).ifEmpty { spoken.trim() }
            executeMobileCommandOrBrain(cleaned, tStart)
        }
    }

    private fun verifyThenListen() {
        val prevWake = wakeJob
        prevWake?.cancel()
        wakeRestartJob?.cancel()
        voiceVerifier.cancelCapture()
        voiceManager.stopListening()
        wakeJob = lifecycleScope.launch {
            prevWake?.join()
            uiState = AssistantUiState.LISTENING
            heardText = "Step 1: Speak 'Hey Vasan' to unlock..."
            val pcm = voiceVerifier.captureSpeechBurst(
                onLevel = { lvl -> audioLevel = lvl },
                waitTimeoutMs = 10000L,
                speechDurationMs = 1800L,
                silenceStopMs = 550L,
            )
            if (pcm == null) {
                uiState = AssistantUiState.IDLE
                heardText = "Didn't hear anyone. Speak closer to mic."
                return@launch
            }
            uiState = AssistantUiState.THINKING
            val check = voiceVerifier.verifySamples(pcm)
            if (!check.accepted) {
                uiState = AssistantUiState.ERROR
                heardText = "Unauthorized voice"
                replyText = check.message
                return@launch
            }
            playReadyChime()
            delay(180)
            heardText = "Unlocked (${(check.similarity * 100).toInt()}%)! Step 2: Say your command now..."
            startCommandSpeechRecognizer()
        }
    }

    private fun startWakeGateLoop() {
        val prevWake = wakeJob
        prevWake?.cancel()
        wakeRestartJob?.cancel()
        voiceVerifier.cancelCapture()
        wakeJob = lifecycleScope.launch {
            prevWake?.join()
            while (wakeModeEnabled) {
                if (selectedLanguage == "ta" && !voiceLockEnabled) {
                    startCommandSpeechRecognizer()
                    break
                }

                uiState = AssistantUiState.LISTENING
                heardText = when {
                    wakeAwaitingCommand -> "Listening for your command..."
                    voiceLockEnabled -> "Waiting for YOUR voice ('Hey Vasan')..."
                    else -> "Listening for 'Hey Vasan'..."
                }
                val pcm = voiceVerifier.captureSpeechBurst(
                    onLevel = { lvl -> audioLevel = lvl },
                    waitTimeoutMs = 30000L,
                    speechDurationMs = 5500L,
                    silenceStopMs = 620L,
                    minSpeechMs = 400L,
                )
                if (!wakeModeEnabled) break
                if (pcm == null) continue

                uiState = AssistantUiState.THINKING
                if (voiceLockEnabled) {
                    val check = voiceVerifier.verifySamples(pcm)
                    if (!check.accepted) {
                        heardText = "Ignored non-owner voice (${(check.similarity * 100).toInt()}%)"
                        delay(150)
                        continue
                    }
                }

                if (selectedLanguage == "ta") {
                    playReadyChime()
                    delay(180)
                    heardText = "Unlocked! Speak in Tamil..."
                    startCommandSpeechRecognizer()
                    break
                }

                val tStart = System.currentTimeMillis()
                val spoken = try {
                    offlineAsr.transcribe(pcm)
                } catch (_: Exception) {
                    ""
                }
                if (!wakeModeEnabled) break
                if (spoken.isBlank()) {
                    delay(120)
                    continue
                }
                heardText = spoken

                if (wakeAwaitingCommand) {
                    wakeAwaitingCommand = false
                    val cleaned = WakeWordParser.stripWakePrefix(spoken).ifEmpty { spoken.trim() }
                    executeMobileCommandOrBrain(cleaned, tStart)
                    break
                } else if (WakeWordParser.isWakePhrase(spoken)) {
                    val inlineCmd = WakeWordParser.stripWakePrefix(spoken)
                    if (inlineCmd.isNotEmpty()) {
                        playReadyChime()
                        executeMobileCommandOrBrain(inlineCmd, tStart)
                        break
                    } else {
                        wakeAwaitingCommand = true
                        playReadyChime()
                        speakReply("Yeah, I'm listening!", selectedLanguage)
                        break
                    }
                } else {
                    delay(120)
                }
            }
        }
    }

    private fun startCommandSpeechRecognizer() {
        uiState = AssistantUiState.LISTENING
        voiceManager.startListening(
            languageCode = selectedLanguage,
            fastMode = wakeModeEnabled && !voiceLockEnabled,
            allowIntentFallback = !wakeModeEnabled,
        )
    }

    private fun launchCameraForVision() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            cameraLauncher.launch(null)
        } else {
            cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    private fun handleCommandTranscript(rawSpoken: String) {
        val t0 = System.currentTimeMillis()
        heardText = rawSpoken

        if (wakeModeEnabled && !voiceLockEnabled) {
            if (!WakeWordParser.isWakePhrase(rawSpoken)) {
                startWakeGateLoop()
                return
            }
            val inlineCommand = WakeWordParser.stripWakePrefix(rawSpoken)
            if (inlineCommand.isEmpty()) {
                speakReply("Yeah, I'm listening!", selectedLanguage)
                return
            }
            executeMobileCommandOrBrain(inlineCommand, t0)
            return
        }

        val cleaned = WakeWordParser.stripWakePrefix(rawSpoken).ifEmpty { rawSpoken.trim() }
        executeMobileCommandOrBrain(cleaned, t0)
    }

    private fun executeMobileCommandOrBrain(spoken: String, startedAtMs: Long) {
        val low = spoken.lowercase().trimEnd('.', '!', '?')
        if (pendingConfirmationText != null && low in setOf("yes", "confirm", "ok", "okay", "do it", "proceed", "ஆம்", "சரி")) {
            resolvePendingConfirmation(true)
            return
        }
        if (pendingConfirmationText != null && low in setOf("no", "cancel", "stop", "abort", "வேண்டாம்")) {
            resolvePendingConfirmation(false)
            return
        }

        when (val cmd = PhoneCommandParser.parse(spoken)) {
            is LocalPhoneCommand.ToggleFlashlight -> {
                val (ok, msg) = deviceActions.setFlashlight(cmd.enable)
                if (ok) flashlightOn = cmd.enable
                finishImmediate(spoken, msg, startedAtMs)
                return
            }
            is LocalPhoneCommand.PhoneBattery -> {
                finishImmediate(spoken, deviceActions.getPhoneBattery().second, startedAtMs)
                return
            }
            is LocalPhoneCommand.PhoneStorage -> {
                finishImmediate(spoken, deviceActions.getPhoneStorage().second, startedAtMs)
                return
            }
            is LocalPhoneCommand.OpenSettings -> {
                finishImmediate(spoken, deviceActions.openDeviceSettings(cmd.section).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.VolumeControl -> {
                finishImmediate(spoken, deviceActions.volumeControl(cmd.action).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.MediaControl -> {
                finishImmediate(spoken, deviceActions.controlMedia(cmd.action).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.OpenAndroidApp -> {
                finishImmediate(spoken, deviceActions.openInstalledApp(cmd.appQuery).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.SetAlarm -> {
                finishImmediate(spoken, deviceActions.setAlarm(cmd.hour, cmd.minute, cmd.label).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.SetTimer -> {
                finishImmediate(spoken, deviceActions.setTimer(cmd.seconds, cmd.label).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.OpenWebsite -> {
                finishImmediate(spoken, deviceActions.openUrl(cmd.url).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.NavigateMaps -> {
                finishImmediate(spoken, deviceActions.navigateMaps(cmd.destination).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.SearchYouTube -> {
                finishImmediate(spoken, deviceActions.searchYouTube(cmd.query).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.SearchGoogle -> {
                finishImmediate(spoken, deviceActions.searchGoogle(cmd.query).second, startedAtMs)
                return
            }
            is LocalPhoneCommand.PreparePhoneCall -> {
                pendingCallTarget = cmd.target
                pendingSmsTarget = null
                pendingConfirmationText = "Confirm phone call to '${cmd.target}'?"
                uiState = AssistantUiState.APPROVAL
                latencyMs = System.currentTimeMillis() - startedAtMs
                speakReply("Should I call ${cmd.target}?", selectedLanguage)
                return
            }
            is LocalPhoneCommand.PrepareSms -> {
                pendingSmsTarget = cmd.target
                pendingCallTarget = null
                pendingConfirmationText = "Confirm opening message for '${cmd.target}'?"
                uiState = AssistantUiState.APPROVAL
                latencyMs = System.currentTimeMillis() - startedAtMs
                speakReply("Should I open a message to ${cmd.target}?", selectedLanguage)
                return
            }
            is LocalPhoneCommand.CaptureCameraQuestion -> {
                launchCameraForVision()
                return
            }
            null -> Unit
        }

        uiState = AssistantUiState.THINKING
        lifecycleScope.launch {
            val res = localBrain.respond(spoken, selectedLanguage)
            latencyMs = System.currentTimeMillis() - startedAtMs
            refreshDrawerData()
            speakReply(res.reply, res.language)
        }
    }

    private fun finishImmediate(userText: String, responseText: String, startedAtMs: Long) {
        memoryDb.addMessage("user", userText, selectedLanguage)
        memoryDb.addMessage("assistant", responseText, selectedLanguage)
        memoryDb.logAction("mobile_command", "ok", responseText)
        latencyMs = System.currentTimeMillis() - startedAtMs
        refreshDrawerData()
        speakReply(responseText, selectedLanguage)
    }

    private fun speakReply(text: String, lang: String) {
        if (voiceManager.isMediaVolumeZero()) {
            replyText = "$text (Note: phone media volume is at 0)"
        } else {
            replyText = text
        }
        voiceManager.speak(text, lang)
    }

    private fun resolvePendingConfirmation(confirmed: Boolean) {
        val callTarget = pendingCallTarget
        val smsTarget = pendingSmsTarget
        pendingConfirmationText = null
        pendingCallTarget = null
        pendingSmsTarget = null

        val msg = when {
            callTarget != null && confirmed -> deviceActions.openDialerWithConfirmation(callTarget).second
            callTarget != null -> "Okay, call cancelled."
            smsTarget != null && confirmed -> deviceActions.openSmsComposerWithConfirmation(smsTarget).second
            smsTarget != null -> "Okay, message cancelled."
            else -> "Done."
        }
        memoryDb.logAction("confirmation", if (confirmed) "approved" else "rejected", msg)
        uiState = AssistantUiState.IDLE
        speakReply(msg, selectedLanguage)
    }

    private fun handleCameraBitmap(bitmap: Bitmap) {
        val t0 = System.currentTimeMillis()
        uiState = AssistantUiState.THINKING
        heardText = "Camera scan"
        lifecycleScope.launch {
            val extracted = deviceActions.recognizeTextOnDevice(bitmap)
            latencyMs = System.currentTimeMillis() - t0
            val msg = if (extracted.isNotBlank()) {
                "Here's what I read: $extracted"
            } else {
                "I captured the photo, but I didn't detect any readable text in frame."
            }
            memoryDb.addMessage("user", "[Camera Scan]", selectedLanguage)
            memoryDb.addMessage("assistant", msg, selectedLanguage)
            refreshDrawerData()
            speakReply(msg, selectedLanguage)
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        wakeModeEnabled = false
        wakeJob?.cancel()
        wakeRestartJob?.cancel()
        offlineAsr.release()
        voiceVerifier.release()
        voiceManager.release()
    }
}
