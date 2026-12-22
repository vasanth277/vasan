package com.novajarvis.app

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import com.k2fsa.sherpa.onnx.SpeakerEmbeddingExtractor
import com.k2fsa.sherpa.onnx.SpeakerEmbeddingExtractorConfig
import com.k2fsa.sherpa.onnx.SpeakerEmbeddingManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import kotlin.math.sqrt

object SpeakerMath {
    fun cosineSimilarity(a: FloatArray, b: FloatArray): Float {
        if (a.isEmpty() || a.size != b.size) return 0f
        var dot = 0.0
        var normA = 0.0
        var normB = 0.0
        for (i in a.indices) {
            val va = a[i].toDouble()
            val vb = b[i].toDouble()
            dot += va * vb
            normA += va * va
            normB += vb * vb
        }
        val denom = sqrt(normA) * sqrt(normB)
        return if (denom > 1e-9) (dot / denom).toFloat() else 0f
    }

    fun averageEmbeddings(embeddings: List<FloatArray>): FloatArray {
        if (embeddings.isEmpty()) return FloatArray(0)
        val dim = embeddings[0].size
        val sum = FloatArray(dim)
        for (emb in embeddings) {
            if (emb.size != dim) continue
            for (i in 0 until dim) sum[i] += emb[i]
        }
        var norm = 0.0
        for (i in 0 until dim) {
            sum[i] /= embeddings.size.toFloat()
            norm += sum[i] * sum[i]
        }
        val mag = sqrt(norm).toFloat()
        if (mag > 1e-6f) {
            for (i in 0 until dim) sum[i] /= mag
        }
        return sum
    }
}

data class VoiceVerifyResult(
    val accepted: Boolean,
    val similarity: Float,
    val message: String,
)

class VoicePrintVerifier(private val context: Context) {

    private val mainHandler = Handler(Looper.getMainLooper())
    private val prefs = context.getSharedPreferences("vasan_voiceprint", Context.MODE_PRIVATE)
    private var extractor: SpeakerEmbeddingExtractor? = null
    private var manager: SpeakerEmbeddingManager? = null
    private var enrolledCentroid: FloatArray? = null

    @Volatile
    private var activeRecorder: AudioRecord? = null

    @Volatile
    private var cancelled = false

    val threshold: Float = 0.44f

    init {
        loadSavedVoiceprint()
    }

    fun isEnrolled(): Boolean = enrolledCentroid != null && (enrolledCentroid?.isNotEmpty() == true)

    fun isVoiceLockEnabled(): Boolean = isEnrolled() && prefs.getBoolean("voice_lock_enabled", true)

    fun setVoiceLockEnabled(enabled: Boolean) {
        prefs.edit().putBoolean("voice_lock_enabled", enabled).apply()
    }

    fun clearVoiceprint() {
        enrolledCentroid = null
        manager?.remove("owner")
        prefs.edit().remove("owner_embedding").putBoolean("voice_lock_enabled", false).apply()
    }

    suspend fun warmup() = withContext(Dispatchers.IO) {
        try {
            ensureExtractor()
        } catch (_: Exception) {
        }
    }

    private fun ensureExtractor(): SpeakerEmbeddingExtractor {
        extractor?.let { return it }
        val cfg = SpeakerEmbeddingExtractorConfig(
            model = "speaker_model.onnx",
            numThreads = 2,
            debug = false,
            provider = "cpu",
        )
        val created = SpeakerEmbeddingExtractor(context.assets, cfg)
        extractor = created
        val mgr = SpeakerEmbeddingManager(created.dim())
        enrolledCentroid?.let { emb ->
            if (emb.size == created.dim()) {
                mgr.add("owner", emb)
            }
        }
        manager = mgr
        return created
    }

    private fun loadSavedVoiceprint() {
        val raw = prefs.getString("owner_embedding", null) ?: return
        try {
            val arr = JSONArray(raw)
            val floats = FloatArray(arr.length()) { i -> arr.getDouble(i).toFloat() }
            if (floats.isNotEmpty()) {
                enrolledCentroid = floats
            }
        } catch (_: Exception) {
        }
    }

    private fun saveVoiceprint(centroid: FloatArray) {
        val arr = JSONArray()
        centroid.forEach { arr.put(it.toDouble()) }
        enrolledCentroid = centroid
        prefs.edit()
            .putString("owner_embedding", arr.toString())
            .putBoolean("voice_lock_enabled", true)
            .apply()
        manager?.let { mgr ->
            mgr.remove("owner")
            if (centroid.size == mgr.dim) {
                mgr.add("owner", centroid)
            }
        }
    }

    fun cancelCapture() {
        cancelled = true
        try {
            activeRecorder?.stop()
        } catch (_: Exception) {
        }
    }

    @SuppressLint("MissingPermission")
    suspend fun captureSpeechBurst(
        onLevel: (Float) -> Unit,
        waitTimeoutMs: Long = 12000L,
        speechDurationMs: Long = 6000L,
        silenceStopMs: Long = 680L,
        minSpeechMs: Long = 450L,
    ): FloatArray? = withContext(Dispatchers.IO) {
        cancelled = false
        val sampleRate = 16000
        val minBuf = AudioRecord.getMinBufferSize(
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        ).coerceAtLeast(3200)

        var recorder = AudioRecord(
            MediaRecorder.AudioSource.VOICE_RECOGNITION,
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
            minBuf * 2,
        )
        if (recorder.state != AudioRecord.STATE_INITIALIZED) {
            recorder.release()
            recorder = AudioRecord(
                MediaRecorder.AudioSource.MIC,
                sampleRate,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                minBuf * 2,
            )
        }
        if (recorder.state != AudioRecord.STATE_INITIALIZED) {
            recorder.release()
            return@withContext null
        }

        activeRecorder = recorder
        val chunk = ShortArray(640) // 40ms frames
        val collected = ArrayList<Float>(sampleRate * 2)
        val preRoll = ArrayDeque<FloatArray>(8)

        var speechStarted = false
        var speechStartMs = 0L
        var lastVoiceMs = 0L
        val startWaitMs = System.currentTimeMillis()
        val energyThreshold = 0.0065f

        try {
            recorder.startRecording()
            while (!cancelled) {
                val read = recorder.read(chunk, 0, chunk.size)
                if (read <= 0) continue

                var sumSq = 0.0
                val floats = FloatArray(read) { idx ->
                    val v = chunk[idx] / 32768.0f
                    sumSq += v * v
                    v
                }
                val rms = sqrt(sumSq / read).toFloat()
                val scaled = (rms * 18f).coerceIn(0f, 1f)
                mainHandler.post { onLevel(scaled) }

                val now = System.currentTimeMillis()
                if (!speechStarted) {
                    preRoll.addLast(floats)
                    if (preRoll.size > 6) preRoll.removeFirst()
                    if (rms >= energyThreshold) {
                        speechStarted = true
                        speechStartMs = now
                        lastVoiceMs = now
                        preRoll.forEach { buf -> buf.forEach { collected.add(it) } }
                        preRoll.clear()
                    } else if ((now - startWaitMs) >= waitTimeoutMs) {
                        return@withContext null
                    }
                } else {
                    floats.forEach { collected.add(it) }
                    if (rms >= energyThreshold * 0.8f) {
                        lastVoiceMs = now
                    }
                    val elapsed = now - speechStartMs
                    val quietFor = now - lastVoiceMs
                    if (elapsed >= speechDurationMs || (elapsed >= minSpeechMs && quietFor >= silenceStopMs)) {
                        break
                    }
                }
            }
        } catch (_: Exception) {
            return@withContext null
        } finally {
            mainHandler.post { onLevel(0f) }
            activeRecorder = null
            try {
                recorder.stop()
            } catch (_: Exception) {
            }
            recorder.release()
        }

        if (cancelled || collected.size < sampleRate / 3) return@withContext null
        collected.toFloatArray()
    }

    suspend fun computeEmbedding(samples: FloatArray): FloatArray = withContext(Dispatchers.Default) {
        val ext = ensureExtractor()
        val stream = ext.createStream()
        return@withContext try {
            stream.acceptWaveform(samples, 16000)
            stream.inputFinished()
            if (ext.isReady(stream)) {
                ext.compute(stream)
            } else {
                FloatArray(0)
            }
        } finally {
            stream.release()
        }
    }

    suspend fun enrollSample(samples: FloatArray, existingSamples: MutableList<FloatArray>): Boolean {
        val emb = computeEmbedding(samples)
        if (emb.isEmpty()) return false
        existingSamples.add(emb)
        if (existingSamples.size >= 3) {
            val centroid = SpeakerMath.averageEmbeddings(existingSamples)
            saveVoiceprint(centroid)
        }
        return true
    }

    suspend fun verifySamples(samples: FloatArray): VoiceVerifyResult {
        val saved = enrolledCentroid ?: return VoiceVerifyResult(
            accepted = true,
            similarity = 1f,
            message = "No voiceprint enrolled yet.",
        )
        val candidate = computeEmbedding(samples)
        if (candidate.isEmpty()) {
            return VoiceVerifyResult(false, 0f, "Could not extract voiceprint. Speak a bit louder.")
        }
        val sim = SpeakerMath.cosineSimilarity(saved, candidate)
        val mgr = manager
        val verified = if (mgr != null && mgr.contains("owner")) {
            mgr.verify("owner", candidate, threshold) || sim >= threshold
        } else {
            sim >= threshold
        }
        val pct = (sim * 100f).toInt().coerceIn(0, 100)
        return if (verified) {
            VoiceVerifyResult(true, sim, "Voice verified ($pct% match).")
        } else {
            VoiceVerifyResult(false, sim, "Voice rejected ($pct% match — only owner's voice allowed).")
        }
    }

    fun release() {
        cancelCapture()
        manager?.release()
        manager = null
        extractor?.release()
        extractor = null
    }
}
