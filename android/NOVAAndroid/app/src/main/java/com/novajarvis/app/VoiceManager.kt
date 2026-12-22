package com.novajarvis.app

import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.util.Locale

class VoiceManager(
    private val context: Context,
    private val onRmsLevel: (Float) -> Unit,
    private val onPartialResult: (String) -> Unit,
    private val onResult: (String) -> Unit,
    private val onError: (String, Boolean) -> Unit,
    private val onNeedIntentFallback: (Intent) -> Unit,
    private val onSpeakingChanged: (Boolean) -> Unit,
    private val onTtsStatus: (Boolean, String) -> Unit = { _, _ -> },
) : TextToSpeech.OnInitListener {

    private val mainHandler = Handler(Looper.getMainLooper())
    private var tts: TextToSpeech? = TextToSpeech(context.applicationContext, this)
    private var triedGoogleEngineFallback = false
    private var ttsReady = false
    private var pendingSpeech: Pair<String, String>? = null
    private var recognizer: SpeechRecognizer? = null

    override fun onInit(status: Int) {
        if (status != TextToSpeech.SUCCESS) {
            if (!triedGoogleEngineFallback) {
                triedGoogleEngineFallback = true
                tts?.shutdown()
                tts = TextToSpeech(context.applicationContext, this, "com.google.android.tts")
                return
            }
            ttsReady = false
            mainHandler.post { onTtsStatus(false, "TTS engine unavailable (status=$status). Check Settings > Text-to-speech.") }
            return
        }

        ttsReady = true
        tts?.setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
        )
        tts?.setSpeechRate(1.06f)
        tts?.setPitch(1.0f)
        tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) {
                mainHandler.post { onSpeakingChanged(true) }
            }

            override fun onDone(utteranceId: String?) {
                mainHandler.post { onSpeakingChanged(false) }
            }

            @Deprecated("Deprecated in Java")
            override fun onError(utteranceId: String?) {
                mainHandler.post { onSpeakingChanged(false) }
            }

            override fun onError(utteranceId: String?, errorCode: Int) {
                mainHandler.post { onSpeakingChanged(false) }
            }
        })

        mainHandler.post {
            onTtsStatus(true, "TTS READY")
            pendingSpeech?.let { (txt, lang) ->
                pendingSpeech = null
                speak(txt, lang)
            }
        }
    }

    fun isRecognitionAvailable(): Boolean = SpeechRecognizer.isRecognitionAvailable(context)

    fun buildRecognizeIntent(languageCode: String, fastMode: Boolean): Intent {
        val localeTag = when (languageCode) {
            "ta" -> "ta-IN"
            "en" -> "en-IN"
            else -> Locale.getDefault().toLanguageTag().ifBlank { "en-US" }
        }
        return Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, localeTag)
            putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, context.packageName)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 5)
            putExtra(
                RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS,
                if (fastMode) 900L else 1400L,
            )
            putExtra(
                RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS,
                if (fastMode) 750L else 1100L,
            )
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS, 400L)
        }
    }

    private fun describeError(code: Int): Pair<String, Boolean> = when (code) {
        SpeechRecognizer.ERROR_NO_MATCH -> "Didn't catch any words. Try speaking a bit closer." to true
        SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "No speech heard before timeout." to true
        SpeechRecognizer.ERROR_AUDIO -> "Microphone audio error." to false
        SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT ->
            "Speech recognition needs internet or an offline voice pack in Google settings." to false
        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ->
            "Microphone permission denied." to false
        SpeechRecognizer.ERROR_RECOGNIZER_BUSY ->
            "Speech recognizer was busy; retrying..." to true
        SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED, SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE ->
            "Selected speech language isn't downloaded on phone." to false
        SpeechRecognizer.ERROR_CLIENT ->
            "Inline speech service unavailable — opening system voice prompt." to false
        else -> "Speech recognition error ($code)." to false
    }

    fun startListening(languageCode: String, fastMode: Boolean = false, allowIntentFallback: Boolean = true) {
        val intent = buildRecognizeIntent(languageCode, fastMode)
        if (!isRecognitionAvailable()) {
            if (allowIntentFallback) {
                mainHandler.post { onNeedIntentFallback(intent) }
            } else {
                mainHandler.post { onError("Android speech service not available.", false) }
            }
            return
        }

        mainHandler.post {
            stopListeningInternal()
            val sr = try {
                SpeechRecognizer.createSpeechRecognizer(context)
            } catch (_: Exception) {
                if (allowIntentFallback) onNeedIntentFallback(intent)
                else onError("Could not start speech recognizer.", false)
                return@post
            }
            recognizer = sr
            var dispatched = false
            var latestPartial = ""

            sr.setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {
                    val normalized = ((rmsdB + 2f) / 11f).coerceIn(0f, 1f)
                    onRmsLevel(normalized)
                }

                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {
                    onRmsLevel(0f)
                }

                override fun onError(error: Int) {
                    onRmsLevel(0f)
                    stopListeningInternal()
                    if (dispatched) return

                    // If Google STT captured partial words right before timeout/no-match, use them!
                    if ((error == SpeechRecognizer.ERROR_NO_MATCH || error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT) &&
                        latestPartial.isNotBlank()
                    ) {
                        dispatched = true
                        onResult(latestPartial)
                        return
                    }

                    // If inline SpeechRecognizer service fails, open the system voice prompt
                    if (allowIntentFallback && error != SpeechRecognizer.ERROR_NO_MATCH && error != SpeechRecognizer.ERROR_SPEECH_TIMEOUT) {
                        dispatched = true
                        onNeedIntentFallback(intent)
                        return
                    }

                    val (msg, transient) = describeError(error)
                    onError(msg, transient)
                }

                override fun onPartialResults(partialResults: Bundle?) {
                    val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        ?.firstOrNull()
                        .orEmpty()
                        .trim()
                    if (partial.isNotEmpty()) {
                        latestPartial = partial
                        onPartialResult(partial)
                    }
                }

                override fun onResults(results: Bundle?) {
                    onRmsLevel(0f)
                    stopListeningInternal()
                    if (dispatched) return
                    val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val best = matches?.firstOrNull().orEmpty().trim().ifEmpty { latestPartial }
                    if (best.isNotEmpty()) {
                        dispatched = true
                        onResult(best)
                    } else {
                        onError("Didn't catch any words.", true)
                    }
                }

                override fun onEvent(eventType: Int, params: Bundle?) {}
            })

            try {
                sr.startListening(intent)
            } catch (_: Exception) {
                stopListeningInternal()
                if (allowIntentFallback) onNeedIntentFallback(intent)
                else onError("Speech recognition could not start.", false)
            }
        }
    }

    private fun stopListeningInternal() {
        try {
            recognizer?.cancel()
            recognizer?.destroy()
        } catch (_: Exception) {
        }
        recognizer = null
        onRmsLevel(0f)
    }

    fun stopListening() {
        if (Looper.myLooper() == Looper.getMainLooper()) {
            stopListeningInternal()
        } else {
            mainHandler.post { stopListeningInternal() }
        }
    }

    private fun selectSupportedLocale(languageCode: String): Locale {
        val engine = tts ?: return Locale.US
        val candidates = when (languageCode) {
            "ta" -> listOf(Locale("ta", "IN"), Locale("en", "IN"), Locale.US, Locale.getDefault())
            else -> listOf(Locale("en", "IN"), Locale.US, Locale.UK, Locale.getDefault())
        }
        for (loc in candidates) {
            val avail = engine.isLanguageAvailable(loc)
            if (avail >= TextToSpeech.LANG_AVAILABLE) {
                return loc
            }
        }
        return Locale.getDefault()
    }

    fun isMediaVolumeZero(): Boolean {
        val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        return am.getStreamVolume(AudioManager.STREAM_MUSIC) == 0
    }

    fun speak(text: String, languageCode: String) {
        val clean = text.trim()
        if (clean.isEmpty()) {
            mainHandler.post { onSpeakingChanged(false) }
            return
        }
        stopListening()

        if (!ttsReady) {
            pendingSpeech = clean to languageCode
            mainHandler.post { onSpeakingChanged(false) }
            return
        }

        mainHandler.postDelayed({
            val engine = tts ?: return@postDelayed
            engine.language = selectSupportedLocale(languageCode)
            val params = Bundle().apply {
                putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, 1.0f)
                putInt(TextToSpeech.Engine.KEY_PARAM_STREAM, AudioManager.STREAM_MUSIC)
            }
            val rc = engine.speak(clean, TextToSpeech.QUEUE_FLUSH, params, "vasan_${System.currentTimeMillis()}")
            if (rc != TextToSpeech.SUCCESS) {
                onTtsStatus(false, "TTS speak failed (code=$rc)")
                onSpeakingChanged(false)
            }
        }, 120L)
    }

    fun stopSpeaking() {
        tts?.stop()
        mainHandler.post { onSpeakingChanged(false) }
    }

    fun release() {
        stopListening()
        tts?.stop()
        tts?.shutdown()
        tts = null
    }
}
