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
    private val onError: (String) -> Unit,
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
            mainHandler.post { onTtsStatus(false, "TTS engine unavailable (status=$status)") }
            return
        }

        ttsReady = true
        tts?.setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
        )
        tts?.setSpeechRate(1.08f)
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

    fun startListening(languageCode: String) {
        if (!isRecognitionAvailable()) {
            mainHandler.post { onError("Android speech recognition is unavailable on this device.") }
            return
        }
        stopListening()
        val sr = SpeechRecognizer.createSpeechRecognizer(context)
        recognizer = sr
        var dispatched = false

        sr.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) {
                val normalized = ((rmsdB + 2f) / 11f).coerceIn(0f, 1f)
                mainHandler.post { onRmsLevel(normalized) }
            }

            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {
                mainHandler.post { onRmsLevel(0f) }
            }

            override fun onError(error: Int) {
                mainHandler.post {
                    onRmsLevel(0f)
                    stopListening()
                    if (!dispatched) {
                        onError("Speech recognition error ($error)")
                    }
                }
            }

            override fun onPartialResults(partialResults: Bundle?) {
                val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                    .orEmpty()
                    .trim()
                if (partial.isNotEmpty()) {
                    mainHandler.post { onPartialResult(partial) }
                }
            }

            override fun onResults(results: Bundle?) {
                mainHandler.post {
                    onRmsLevel(0f)
                    // Always release SpeechRecognizer before TTS speaks so Android audio routing frees up!
                    stopListening()
                    if (dispatched) return@post
                    val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val best = matches?.firstOrNull().orEmpty().trim()
                    if (best.isNotEmpty()) {
                        dispatched = true
                        onResult(best)
                    } else {
                        onError("Didn't catch that.")
                    }
                }
            }

            override fun onEvent(eventType: Int, params: Bundle?) {}
        })

        val localeTag = when (languageCode) {
            "ta" -> "ta-IN"
            "en" -> "en-IN"
            else -> Locale.getDefault().toLanguageTag()
        }
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, localeTag)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 550L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 450L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS, 250L)
        }
        sr.startListening(intent)
    }

    fun stopListening() {
        try {
            recognizer?.cancel()
            recognizer?.destroy()
        } catch (_: Exception) {
        }
        recognizer = null
        mainHandler.post { onRmsLevel(0f) }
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
        // Ensure mic/SpeechRecognizer is released before speaking
        stopListening()

        if (!ttsReady) {
            pendingSpeech = clean to languageCode
            mainHandler.post { onSpeakingChanged(false) }
            return
        }

        // Small delay after mic release so Motorola audio HAL switches back to media speaker cleanly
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
