package com.novajarvis.app

import android.content.Context
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.OfflineModelConfig
import com.k2fsa.sherpa.onnx.OfflineMoonshineModelConfig
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * 100% on-device offline speech-to-text using Moonshine Tiny EN via sherpa-onnx.
 * Zero dependency on Google Search app or background SpeechRecognizer binding.
 */
class OfflineAsrRecognizer(private val context: Context) {

    @Volatile
    private var recognizer: OfflineRecognizer? = null

    @Synchronized
    private fun ensureRecognizer(): OfflineRecognizer {
        recognizer?.let { return it }
        val moonshine = OfflineMoonshineModelConfig().apply {
            encoder = "moonshine/encoder_model.ort"
            mergedDecoder = "moonshine/decoder_model_merged.ort"
        }
        val modelConfig = OfflineModelConfig().apply {
            this.moonshine = moonshine
            tokens = "moonshine/tokens.txt"
            numThreads = 2
            provider = "cpu"
            debug = false
        }
        val config = OfflineRecognizerConfig().apply {
            featConfig = FeatureConfig(sampleRate = 16000, featureDim = 80, dither = 0f)
            this.modelConfig = modelConfig
            decodingMethod = "greedy_search"
        }
        val created = OfflineRecognizer(context.assets, config)
        recognizer = created
        return created
    }

    suspend fun warmup() = withContext(Dispatchers.IO) {
        try {
            ensureRecognizer()
        } catch (_: Exception) {
        }
    }

    suspend fun transcribe(samples: FloatArray, sampleRate: Int = 16000): String = withContext(Dispatchers.Default) {
        if (samples.isEmpty()) return@withContext ""
        val rec = ensureRecognizer()
        val stream = rec.createStream()
        return@withContext try {
            stream.acceptWaveform(samples, sampleRate)
            rec.decode(stream)
            rec.getResult(stream).text.trim()
        } finally {
            stream.release()
        }
    }

    fun release() {
        try {
            recognizer?.release()
        } catch (_: Exception) {
        }
        recognizer = null
    }
}
