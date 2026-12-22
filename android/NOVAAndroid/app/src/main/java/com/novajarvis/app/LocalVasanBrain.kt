package com.novajarvis.app

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.net.URLEncoder
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.concurrent.TimeUnit
import kotlin.math.roundToLong

data class LocalBrainReply(
    val reply: String,
    val language: String,
    val intent: String = "conversation",
)

object WakeWordParser {
    private val wakeRegex = Regex(
        """^(?:hey|hi|hay|ok|hello|a)?\s*(?:vasan|vasanth|vasam|vasant|vason|mason|bason|fason|வசன்|வாசன்)[\s,.:;-]*""",
        RegexOption.IGNORE_CASE,
    )
    private val wakeContainsRegex = Regex(
        """\b(?:hey|hi|hay|ok|a)?\s*(?:vasan|vasanth|vasam|vasant|vason)\b|\b(?:hey|hi|hay|ok)\s+(?:mason|bason|fason)\b|வசன்|வாசன்""",
        RegexOption.IGNORE_CASE,
    )

    fun isWakePhrase(text: String): Boolean = wakeContainsRegex.containsMatchIn(text.trim())

    fun stripWakePrefix(text: String): String {
        return wakeRegex.replaceFirst(text.trim(), "").trim()
    }
}

object MathEvaluator {
    private val pctRegex = Regex("""(\d+(?:\.\d+)?)\s*%\s*of\s*(\d+(?:\.\d+)?)""", RegexOption.IGNORE_CASE)
    private val exprRegex = Regex("""^[0-9+\-*/().\s]+$""")

    fun tryEvaluate(input: String): String? {
        val cleaned = input.lowercase()
            .replace("what is", "")
            .replace("calculate", "")
            .replace("plus", "+")
            .replace("minus", "-")
            .replace("times", "*")
            .replace("multiplied by", "*")
            .replace("divided by", "/")
            .replace("into", "*")
            .trim()
            .trimEnd('?', '.', ' ')

        val pctMatch = pctRegex.find(cleaned)
        if (pctMatch != null) {
            val p = pctMatch.groupValues[1].toDoubleOrNull() ?: return null
            val total = pctMatch.groupValues[2].toDoubleOrNull() ?: return null
            val res = (p / 100.0) * total
            return formatNumber(res)
        }

        if (!exprRegex.matches(cleaned) || cleaned.none { it in "+-*/" }) return null
        return try {
            val result = Parser(cleaned).parse()
            formatNumber(result)
        } catch (_: Exception) {
            null
        }
    }

    private fun formatNumber(value: Double): String {
        return if (value == value.roundToLong().toDouble()) {
            value.roundToLong().toString()
        } else {
            "%.4f".format(value).trimEnd('0').trimEnd('.')
        }
    }

    private class Parser(private val s: String) {
        private var pos = -1
        private var ch = 0

        private fun nextChar() {
            pos++
            ch = if (pos < s.length) s[pos].code else -1
        }

        private fun eat(charToEat: Int): Boolean {
            while (ch == ' '.code) nextChar()
            if (ch == charToEat) {
                nextChar()
                return true
            }
            return false
        }

        fun parse(): Double {
            nextChar()
            val x = parseExpression()
            if (pos < s.length) throw IllegalArgumentException("Unexpected char")
            return x
        }

        private fun parseExpression(): Double {
            var x = parseTerm()
            while (true) {
                when {
                    eat('+'.code) -> x += parseTerm()
                    eat('-'.code) -> x -= parseTerm()
                    else -> return x
                }
            }
        }

        private fun parseTerm(): Double {
            var x = parseFactor()
            while (true) {
                when {
                    eat('*'.code) -> x *= parseFactor()
                    eat('/'.code) -> x /= parseFactor()
                    else -> return x
                }
            }
        }

        private fun parseFactor(): Double {
            if (eat('+'.code)) return parseFactor()
            if (eat('-'.code)) return -parseFactor()
            var x: Double
            val startPos = pos
            if (eat('('.code)) {
                x = parseExpression()
                eat(')'.code)
            } else if ((ch in '0'.code..'9'.code) || ch == '.'.code) {
                while ((ch in '0'.code..'9'.code) || ch == '.'.code) nextChar()
                x = s.substring(startPos, pos).toDouble()
            } else {
                throw IllegalArgumentException("Unexpected factor")
            }
            return x
        }
    }
}

class LocalVasanBrain(
    private val db: VasanMemoryDb,
    private val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(2, TimeUnit.SECONDS)
        .readTimeout(3, TimeUnit.SECONDS)
        .build(),
) {

    private fun detectLanguage(text: String, selected: String): String {
        if (selected == "en" || selected == "ta") return selected
        return if (text.any { it in '\u0B80'..'\u0BFF' }) "ta" else "en"
    }

    suspend fun respond(rawInput: String, selectedLanguage: String): LocalBrainReply {
        val text = rawInput.trim()
        val lang = detectLanguage(text, selectedLanguage)
        val low = text.lowercase().trimEnd('.', '?', '!')

        db.addMessage("user", text, lang)
        val reply = generateReply(text, low, lang)
        db.addMessage("assistant", reply.reply, reply.language)
        return reply
    }

    private suspend fun generateReply(text: String, low: String, lang: String): LocalBrainReply {
        // 1. Friendly Greetings & Identity
        if (low in setOf("hi", "hello", "hey", "hey vasan", "vasan", "good morning", "good evening", "good afternoon")) {
            val name = db.getFact("name") ?: db.getFact("user_name")
            val msg = if (lang == "ta") {
                if (name != null) "வணக்கம் $name! நான் வசன். என்ன உதவி வேணும்?" else "வணக்கம்! நான் வசன். சொல்லுங்க, என்ன செய்யலாம்?"
            } else {
                if (name != null) "Hey $name! I'm right here. What's on your mind?" else "Hey! I'm Vasan, your personal assistant. What can I do for you?"
            }
            return LocalBrainReply(msg, lang, "greeting")
        }

        if ("how are you" in low || "how r u" in low) {
            return LocalBrainReply("Doing awesome and running at full speed! How can I help you today?", lang, "conversation")
        }

        if ("your name" in low || "who are you" in low || "நீங்கள் யார்" in text) {
            val msg = if (lang == "ta") "நான் வசன், உங்க மொபைல் AI நண்பன்!" else "I'm Vasan, your fast on-device AI companion right inside your phone."
            return LocalBrainReply(msg, lang, "identity")
        }

        // 2. Instant Time & Date
        if (low in setOf("time", "what time is it", "what is the time", "current time", "tell me the time") || "மணி என்ன" in text) {
            val now = LocalDateTime.now()
            val formatted = now.format(DateTimeFormatter.ofPattern("hh:mm a, EEEE MMM d"))
            val msg = if (lang == "ta") "இப்போது நேரம் $formatted." else "It's $formatted."
            return LocalBrainReply(msg, lang, "time")
        }

        if (low in setOf("date", "what is today's date", "today date", "what day is it")) {
            val formatted = LocalDateTime.now().format(DateTimeFormatter.ofPattern("EEEE, MMMM d, yyyy"))
            return LocalBrainReply("Today is $formatted.", lang, "date")
        }

        // 3. Memory: Save & Recall Facts (SQLite)
        val remMatch = Regex("""^remember (?:that )?(?:my )?([a-zA-Z0-9 _]{2,30}) is (.+)$""", RegexOption.IGNORE_CASE).find(text)
        if (remMatch != null) {
            val key = remMatch.groupValues[1].trim()
            val value = remMatch.groupValues[2].trim()
            db.saveFact(key, value)
            db.logAction("save_fact", "ok", "$key=$value")
            return LocalBrainReply("Got it! I'll remember your $key is $value.", lang, "memory_save")
        }

        if (low.startsWith("remember ")) {
            val note = text.substring(9).trim()
            if (note.isNotEmpty()) {
                db.saveFact("note_${System.currentTimeMillis() % 10000}", note)
                return LocalBrainReply("Saved to my memory: $note.", lang, "memory_save")
            }
        }

        val recallMatch = Regex("""^what is my ([a-zA-Z0-9 _]{2,30})\??$""", RegexOption.IGNORE_CASE).find(low)
        if (recallMatch != null) {
            val key = recallMatch.groupValues[1].trim()
            val found = db.getFact(key)
            return if (found != null) {
                LocalBrainReply("Your $key is $found.", lang, "memory_recall")
            } else {
                LocalBrainReply("I don't have your $key saved yet. Just tell me 'Remember my $key is ...'.", lang, "memory_recall")
            }
        }

        if ("what do you remember" in low || "my facts" in low || "who am i" in low) {
            val facts = db.getAllFacts()
            if (facts.isEmpty()) {
                return LocalBrainReply("I haven't saved any personal facts yet. Tell me 'Remember my name is ...' anytime!", lang, "memory_recall")
            }
            val summary = facts.entries.joinToString(", ") { "${it.key} is ${it.value}" }
            return LocalBrainReply("Here's what I remember: $summary.", lang, "memory_recall")
        }

        // 4. Tasks & Reminders (SQLite)
        for (prefix in listOf("add task ", "add a task ", "remind me to ", "new task ")) {
            if (low.startsWith(prefix)) {
                val title = text.substring(prefix.length).trim()
                if (title.isNotEmpty()) {
                    val id = db.addTask(title)
                    db.logAction("add_task", "ok", title)
                    return LocalBrainReply("Added task #$id: $title.", lang, "task_add")
                }
            }
        }

        if (low in setOf("list tasks", "my tasks", "show tasks", "what are my tasks", "my reminders", "reminders")) {
            val tasks = db.listTasks(onlyPending = true)
            return if (tasks.isEmpty()) {
                LocalBrainReply("You have no pending tasks right now.", lang, "task_list")
            } else {
                val summary = tasks.take(5).joinToString("; ") { "#${it.id} ${it.title}" }
                LocalBrainReply("You have ${tasks.size} pending task(s): $summary.", lang, "task_list")
            }
        }

        val doneMatch = Regex("""\b(?:complete|finish|done) task #?(\d+)\b""", RegexOption.IGNORE_CASE).find(low)
        if (doneMatch != null) {
            val id = doneMatch.groupValues[1].toLongOrNull() ?: -1L
            val ok = db.completeTask(id)
            return LocalBrainReply(
                if (ok) "Nice! Marked task #$id as completed." else "I couldn't find task #$id.",
                lang,
                "task_complete",
            )
        }

        // 5. Instant On-Device Math
        MathEvaluator.tryEvaluate(text)?.let { result ->
            return LocalBrainReply("That's $result.", lang, "math")
        }

        // 6. General Knowledge Lookup (Free DuckDuckGo / Wikipedia API, no server needed)
        val onlineAnswer = lookupQuickKnowledge(text)
        if (!onlineAnswer.isNullOrBlank()) {
            return LocalBrainReply(onlineAnswer, lang, "knowledge")
        }

        // 7. Conversational Fallback
        val fallback = if (lang == "ta") {
            "புரிஞ்சது! 'Open WhatsApp', 'Turn on flashlight', 'Set alarm', அல்லது 'Remind me to...' போலவும் கேட்கலாம்."
        } else {
            "I hear you! Try asking me to open any app, set an alarm, call someone, check battery, calculate math, remember facts, or search Google."
        }
        return LocalBrainReply(fallback, lang, "conversation")
    }

    private suspend fun lookupQuickKnowledge(query: String): String? = withContext(Dispatchers.IO) {
        val clean = query.replace(Regex("""^(?:who is|what is|tell me about|explain|define)\s+""", RegexOption.IGNORE_CASE), "")
            .trim()
            .trimEnd('?')
        if (clean.length < 2) return@withContext null

        // Try DuckDuckGo Instant Answer JSON
        try {
            val encoded = URLEncoder.encode(query, "UTF-8")
            val req = Request.Builder()
                .url("https://api.duckduckgo.com/?q=$encoded&format=json&no_html=1&skip_disambig=1")
                .get()
                .build()
            http.newCall(req).execute().use { resp ->
                if (resp.isSuccessful) {
                    val obj = JSONObject(resp.body?.string().orEmpty())
                    val abs = obj.optString("AbstractText", "").trim()
                    if (abs.isNotEmpty()) {
                        return@withContext abs.split(". ").take(2).joinToString(". ")
                    }
                }
            }
        } catch (_: Exception) {
        }

        // Try Wikipedia REST summary
        try {
            val slug = URLEncoder.encode(clean.replace(" ", "_"), "UTF-8")
            val req = Request.Builder()
                .url("https://en.wikipedia.org/api/rest_v1/page/summary/$slug")
                .addHeader("User-Agent", "VASAN-Mobile/2.0")
                .get()
                .build()
            http.newCall(req).execute().use { resp ->
                if (resp.isSuccessful) {
                    val obj = JSONObject(resp.body?.string().orEmpty())
                    val extract = obj.optString("extract", "").trim()
                    if (extract.isNotEmpty()) {
                        return@withContext extract.split(". ").take(2).joinToString(". ")
                    }
                }
            }
        } catch (_: Exception) {
        }

        null
    }
}
