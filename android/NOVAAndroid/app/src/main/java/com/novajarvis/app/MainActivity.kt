package com.novajarvis.app

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {

    private lateinit var memoryDb: VasanMemoryDb
    private lateinit var localBrain: LocalVasanBrain
    private lateinit var deviceActions: DeviceActions
    private lateinit var voiceManager: VoiceManager

    private var uiState by mutableStateOf(AssistantUiState.IDLE)
    private var audioLevel by mutableFloatStateOf(0f)
    private var micGranted by mutableStateOf(false)
    private var flashlightOn by mutableStateOf(false)
    private var wakeModeEnabled by mutableStateOf(false)
    private var selectedLanguage by mutableStateOf("auto")
    private var heardText by mutableStateOf("Tap the mic or enable HEY VASAN and speak.")
    private var replyText by mutableStateOf("Hey! I'm Vasan, running 100% locally on your phone.")
    private var latencyMs by mutableStateOf<Long?>(null)
    private var pendingConfirmationText by mutableStateOf<String?>(null)
    private var pendingCallTarget: String? = null
    private var pendingSmsTarget: String? = null
    private var historyItems by mutableStateOf<List<HistoryItem>>(emptyList())
    private var tasks by mutableStateOf<List<VasanTask>>(emptyList())
    private var savedFacts by mutableStateOf<Map<String, String>>(emptyMap())

    private var awaitingCommandAfterWake = false

    private val micPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        micGranted = granted
        if (granted) {
            startVoiceCapture()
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
            replyText = "Camera permission is required to scan text and objects."
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        memoryDb = VasanMemoryDb(this)
        localBrain = LocalVasanBrain(memoryDb)
        deviceActions = DeviceActions(this)
        refreshDrawerData()

        micGranted = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.RECORD_AUDIO,
        ) == PackageManager.PERMISSION_GRANTED

        voiceManager = VoiceManager(
            context = this,
            onRmsLevel = { lvl -> audioLevel = lvl },
            onPartialResult = { partial ->
                heardText = partial
                // Fast live wake feedback when user speaks "Hey Vasan"
                if (wakeModeEnabled && !awaitingCommandAfterWake && WakeWordParser.isWakePhrase(partial)) {
                    val after = WakeWordParser.stripWakePrefix(partial)
                    if (after.isEmpty()) {
                        uiState = AssistantUiState.LISTENING
                    }
                }
            },
            onResult = { spoken -> handleSpokenInput(spoken) },
            onError = { err ->
                if (wakeModeEnabled && pendingConfirmationText == null) {
                    lifecycleScope.launch {
                        delay(80)
                        if (wakeModeEnabled && pendingConfirmationText == null) {
                            startVoiceCapture()
                        }
                    }
                } else {
                    uiState = AssistantUiState.ERROR
                    replyText = err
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
                            lifecycleScope.launch {
                                delay(90)
                                if (wakeModeEnabled && pendingConfirmationText == null) {
                                    startVoiceCapture()
                                }
                            }
                        }
                    }
                }
            },
        )

        setContent {
            VasanHudScreen(
                uiState = uiState,
                audioLevel = audioLevel,
                micGranted = micGranted,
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
                    awaitingCommandAfterWake = true
                    requestVoiceInput()
                },
                onStopClick = {
                    wakeModeEnabled = false
                    awaitingCommandAfterWake = false
                    voiceManager.stopListening()
                    voiceManager.stopSpeaking()
                    uiState = AssistantUiState.IDLE
                },
                onToggleFlashlight = {
                    val (ok, msg) = deviceActions.setFlashlight(!flashlightOn)
                    if (ok) flashlightOn = !flashlightOn
                    replyText = msg
                    voiceManager.speak(msg, selectedLanguage)
                },
                onToggleWakeMode = {
                    wakeModeEnabled = !wakeModeEnabled
                    awaitingCommandAfterWake = false
                    if (wakeModeEnabled) {
                        requestVoiceInput()
                    } else {
                        voiceManager.stopListening()
                        uiState = AssistantUiState.IDLE
                    }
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
            )
        }
    }

    private fun refreshDrawerData() {
        historyItems = memoryDb.getRecentMessages(40)
        tasks = memoryDb.listTasks(onlyPending = false)
        savedFacts = memoryDb.getAllFacts()
    }

    private fun requestVoiceInput() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            micGranted = true
            startVoiceCapture()
        } else {
            micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    private fun startVoiceCapture() {
        uiState = AssistantUiState.LISTENING
        voiceManager.startListening(selectedLanguage)
    }

    private fun launchCameraForVision() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            cameraLauncher.launch(null)
        } else {
            cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    private fun handleSpokenInput(rawSpoken: String) {
        val t0 = System.currentTimeMillis()
        heardText = rawSpoken

        // In continuous HEY VASAN wake mode, check wake phrase unless user already woke VASAN
        if (wakeModeEnabled && !awaitingCommandAfterWake) {
            if (!WakeWordParser.isWakePhrase(rawSpoken)) {
                lifecycleScope.launch {
                    delay(80)
                    if (wakeModeEnabled) startVoiceCapture()
                }
                return
            }
            val inlineCommand = WakeWordParser.stripWakePrefix(rawSpoken)
            if (inlineCommand.isEmpty()) {
                awaitingCommandAfterWake = true
                replyText = "Yeah, I'm listening!"
                voiceManager.speak(replyText, selectedLanguage)
                return
            }
            executeMobileCommandOrBrain(inlineCommand, t0)
            return
        }

        awaitingCommandAfterWake = false
        val cleaned = WakeWordParser.stripWakePrefix(rawSpoken).ifEmpty { rawSpoken.trim() }
        executeMobileCommandOrBrain(cleaned, t0)
    }

    private fun executeMobileCommandOrBrain(spoken: String, startedAtMs: Long) {
        // Handle voice confirmation if a call/SMS is awaiting user approval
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
                replyText = "Should I call ${cmd.target}?"
                latencyMs = System.currentTimeMillis() - startedAtMs
                voiceManager.speak(replyText, selectedLanguage)
                return
            }
            is LocalPhoneCommand.PrepareSms -> {
                pendingSmsTarget = cmd.target
                pendingCallTarget = null
                pendingConfirmationText = "Confirm opening message for '${cmd.target}'?"
                uiState = AssistantUiState.APPROVAL
                replyText = "Should I open a message to ${cmd.target}?"
                latencyMs = System.currentTimeMillis() - startedAtMs
                voiceManager.speak(replyText, selectedLanguage)
                return
            }
            is LocalPhoneCommand.CaptureCameraQuestion -> {
                launchCameraForVision()
                return
            }
            null -> Unit
        }

        // Route to ultra-fast on-device LocalVasanBrain (SQLite memory + math + tasks + instant lookup)
        uiState = AssistantUiState.THINKING
        lifecycleScope.launch {
            val res = localBrain.respond(spoken, selectedLanguage)
            latencyMs = System.currentTimeMillis() - startedAtMs
            replyText = res.reply
            refreshDrawerData()
            uiState = AssistantUiState.SPEAKING
            voiceManager.speak(res.reply, res.language)
        }
    }

    private fun finishImmediate(userText: String, responseText: String, startedAtMs: Long) {
        memoryDb.addMessage("user", userText, selectedLanguage)
        memoryDb.addMessage("assistant", responseText, selectedLanguage)
        memoryDb.logAction("mobile_command", "ok", responseText)
        latencyMs = System.currentTimeMillis() - startedAtMs
        replyText = responseText
        refreshDrawerData()
        uiState = AssistantUiState.SPEAKING
        voiceManager.speak(responseText, selectedLanguage)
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
        replyText = msg
        uiState = AssistantUiState.IDLE
        voiceManager.speak(msg, selectedLanguage)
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
            replyText = msg
            refreshDrawerData()
            uiState = AssistantUiState.SPEAKING
            voiceManager.speak(msg, selectedLanguage)
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        wakeModeEnabled = false
        voiceManager.release()
    }
}
