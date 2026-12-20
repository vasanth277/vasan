package com.novajarvis.app

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Environment
import android.os.StatFs
import android.os.SystemClock
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.Settings
import android.view.KeyEvent
import androidx.core.content.ContextCompat
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume

sealed class LocalPhoneCommand {
    data class ToggleFlashlight(val enable: Boolean) : LocalPhoneCommand()
    data class OpenAndroidApp(val appQuery: String) : LocalPhoneCommand()
    data class SetAlarm(val hour: Int, val minute: Int, val label: String) : LocalPhoneCommand()
    data class SetTimer(val seconds: Int, val label: String) : LocalPhoneCommand()
    data class PreparePhoneCall(val target: String) : LocalPhoneCommand()
    data class PrepareSms(val target: String, val body: String = "") : LocalPhoneCommand()
    data class OpenSettings(val section: String) : LocalPhoneCommand()
    data class MediaControl(val action: String) : LocalPhoneCommand()
    data class VolumeControl(val action: String) : LocalPhoneCommand()
    data class OpenWebsite(val url: String) : LocalPhoneCommand()
    data class NavigateMaps(val destination: String) : LocalPhoneCommand()
    data class SearchYouTube(val query: String) : LocalPhoneCommand()
    data class SearchGoogle(val query: String) : LocalPhoneCommand()
    data object PhoneBattery : LocalPhoneCommand()
    data object PhoneStorage : LocalPhoneCommand()
    data object CaptureCameraQuestion : LocalPhoneCommand()
}

object PhoneCommandParser {
    private val alarmRegex = Regex(
        """\bset (?:an )?alarm (?:for |at )?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b""",
        RegexOption.IGNORE_CASE,
    )
    private val timerRegex = Regex(
        """\bset (?:a )?timer for (\d+)\s*(second|seconds|sec|minute|minutes|min|hour|hours|hr)\b""",
        RegexOption.IGNORE_CASE,
    )
    private val knownSites = mapOf(
        "google" to "https://www.google.com",
        "youtube" to "https://www.youtube.com",
        "gmail" to "https://mail.google.com",
        "github" to "https://github.com",
        "wikipedia" to "https://www.wikipedia.org",
        "instagram" to "https://www.instagram.com",
    )

    private val fillerPrefixRegex = Regex(
        """^(?:please|can you|could you|would you|will you|kindly)\s+""",
        RegexOption.IGNORE_CASE,
    )
    private val appWordSuffixRegex = Regex("""\s+(?:app|application)$""", RegexOption.IGNORE_CASE)

    fun parse(input: String): LocalPhoneCommand? {
        var text = input.trim()
        while (true) {
            val next = fillerPrefixRegex.replaceFirst(text, "").trim()
            if (next == text) break
            text = next
        }
        val low = text.lowercase().trimEnd('.', '?', '!')

        if ("flashlight" in low || "torch" in low || "flash light" in low) {
            val enable = "off" !in low && "disable" !in low && "stop" !in low
            return LocalPhoneCommand.ToggleFlashlight(enable)
        }

        if ("battery" in low) {
            return LocalPhoneCommand.PhoneBattery
        }

        if ("storage" in low || "free space" in low || "disk space" in low) {
            return LocalPhoneCommand.PhoneStorage
        }

        if ("wifi" in low || "wi-fi" in low) {
            if ("open" in low || "settings" in low || "turn" in low || "connect" in low) {
                return LocalPhoneCommand.OpenSettings("wifi")
            }
        }
        if ("bluetooth" in low && ("open" in low || "settings" in low || "turn" in low)) {
            return LocalPhoneCommand.OpenSettings("bluetooth")
        }
        if ("display settings" in low || "brightness" in low) {
            return LocalPhoneCommand.OpenSettings("display")
        }
        if ("sound settings" in low) {
            return LocalPhoneCommand.OpenSettings("sound")
        }
        if ("settings" in low && ("open" in low || "phone" in low || low == "settings")) {
            return LocalPhoneCommand.OpenSettings("main")
        }

        when (low) {
            "volume up", "increase volume", "turn up volume", "louder" -> return LocalPhoneCommand.VolumeControl("up")
            "volume down", "decrease volume", "turn down volume", "quieter" -> return LocalPhoneCommand.VolumeControl("down")
            "mute", "mute phone", "mute volume", "silent" -> return LocalPhoneCommand.VolumeControl("mute")
            "unmute", "unmute volume" -> return LocalPhoneCommand.VolumeControl("unmute")
            "max volume", "full volume" -> return LocalPhoneCommand.VolumeControl("max")
            "pause music", "play music", "resume music", "pause song", "play song", "stop music" ->
                return LocalPhoneCommand.MediaControl("play_pause")
            "next song", "next track", "skip song", "skip track" ->
                return LocalPhoneCommand.MediaControl("next")
            "previous song", "previous track", "last song" ->
                return LocalPhoneCommand.MediaControl("previous")
        }

        if (("camera" in low && ("what" in low || "look" in low || "see" in low || "scan" in low || "read" in low)) ||
            low.startsWith("read this") || low.startsWith("scan this") || low == "scan text" || low == "camera scan"
        ) {
            return LocalPhoneCommand.CaptureCameraQuestion
        }

        val alarmMatch = alarmRegex.find(text)
        if (alarmMatch != null) {
            var hour = alarmMatch.groupValues[1].toIntOrNull() ?: return null
            val minute = alarmMatch.groupValues[2].toIntOrNull() ?: 0
            val ampm = alarmMatch.groupValues[3].lowercase()
            if (ampm == "pm" && hour in 1..11) hour += 12
            if (ampm == "am" && hour == 12) hour = 0
            if (hour in 0..23 && minute in 0..59) {
                return LocalPhoneCommand.SetAlarm(hour, minute, "VASAN Alarm")
            }
        }

        val timerMatch = timerRegex.find(text)
        if (timerMatch != null) {
            val amount = timerMatch.groupValues[1].toIntOrNull() ?: return null
            val unit = timerMatch.groupValues[2].lowercase()
            val seconds = when {
                unit.startsWith("hr") || unit.startsWith("hour") -> amount * 3600
                unit.startsWith("min") -> amount * 60
                else -> amount
            }
            if (seconds > 0) {
                return LocalPhoneCommand.SetTimer(seconds, "VASAN Timer")
            }
        }

        if (low.startsWith("call ")) {
            val target = text.substring(5).trim()
            if (target.isNotEmpty()) {
                return LocalPhoneCommand.PreparePhoneCall(target)
            }
        }

        if (low.startsWith("send message to ") || low.startsWith("message ") || low.startsWith("text ")) {
            val target = when {
                low.startsWith("send message to ") -> text.substring(16).trim()
                low.startsWith("message ") -> text.substring(8).trim()
                else -> text.substring(5).trim()
            }
            if (target.isNotEmpty()) {
                return LocalPhoneCommand.PrepareSms(target)
            }
        }

        for (prefix in listOf("navigate to ", "directions to ", "route to ", "find on map ")) {
            if (low.startsWith(prefix)) {
                val dest = text.substring(prefix.length).trim()
                if (dest.isNotEmpty()) return LocalPhoneCommand.NavigateMaps(dest)
            }
        }

        if (low.startsWith("play ") && ("on youtube" in low || "youtube" in low)) {
            val q = text.substring(5).replace(Regex("""\bon youtube\b""", RegexOption.IGNORE_CASE), "").trim()
            if (q.isNotEmpty()) return LocalPhoneCommand.SearchYouTube(q)
        }

        for (prefix in listOf("google ", "search google for ", "search web for ", "search online for ", "search for ")) {
            if (low.startsWith(prefix)) {
                val q = text.substring(prefix.length).trim()
                if (q.isNotEmpty()) return LocalPhoneCommand.SearchGoogle(q)
            }
        }

        for (prefix in listOf("open phone app ", "launch app ", "open app ", "open ", "launch ", "start ", "go to ")) {
            if (low.startsWith(prefix)) {
                var target = text.substring(prefix.length).trim().trimEnd('.', '!', '?')
                if (target.lowercase().startsWith("the ")) target = target.substring(4).trim()
                target = appWordSuffixRegex.replace(target, "").trim()
                if (target.isEmpty()) continue

                val key = target.lowercase().replace(" ", "")
                val mapped = knownSites[key]
                if (mapped != null && key !in setOf("youtube", "instagram", "gmail")) {
                    return LocalPhoneCommand.OpenWebsite(mapped)
                }
                if ("." in target && " " !in target) {
                    val url = if (target.startsWith("http")) target else "https://$target"
                    return LocalPhoneCommand.OpenWebsite(url)
                }
                return LocalPhoneCommand.OpenAndroidApp(target)
            }
        }

        return null
    }
}

class DeviceActions(private val context: Context) {

    private val commonPackages = mapOf(
        "whatsapp" to listOf("com.whatsapp", "com.whatsapp.w4b"),
        "youtube" to listOf("com.google.android.youtube"),
        "chrome" to listOf("com.android.chrome"),
        "instagram" to listOf("com.instagram.android"),
        "gmail" to listOf("com.google.android.gm"),
        "maps" to listOf("com.google.android.apps.maps"),
        "googlemaps" to listOf("com.google.android.apps.maps"),
        "spotify" to listOf("com.spotify.music"),
        "telegram" to listOf("org.telegram.messenger"),
        "snapchat" to listOf("com.snapchat.android"),
        "facebook" to listOf("com.facebook.katana"),
        "phone" to listOf("com.google.android.dialer", "com.android.dialer"),
        "dialer" to listOf("com.google.android.dialer", "com.android.dialer"),
        "messages" to listOf("com.google.android.apps.messaging", "com.android.messaging"),
        "clock" to listOf("com.google.android.deskclock", "com.android.deskclock"),
        "calculator" to listOf("com.google.android.calculator", "com.android.calculator2"),
        "calendar" to listOf("com.google.android.calendar"),
        "contacts" to listOf("com.google.android.contacts", "com.android.contacts"),
        "photos" to listOf("com.google.android.apps.photos"),
        "gallery" to listOf("com.google.android.apps.photos", "com.motorola.gallery"),
        "playstore" to listOf("com.android.vending"),
        "settings" to listOf("com.android.settings"),
        "files" to listOf("com.google.android.apps.nbu.files", "com.android.documentsui"),
        "camera" to listOf("com.motorola.camera3", "com.motorola.camera2", "com.android.camera2", "com.google.android.GoogleCamera"),
    )

    private fun compactNorm(s: String): String = s.lowercase().replace(Regex("[^a-z0-9]"), "")

    fun setFlashlight(enable: Boolean): Pair<Boolean, String> {
        return try {
            val camManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val torchCameraId = camManager.cameraIdList.firstOrNull { id ->
                camManager.getCameraCharacteristics(id)
                    .get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            } ?: return false to "No flashlight hardware found on this phone."

            camManager.setTorchMode(torchCameraId, enable)
            true to if (enable) "Flashlight is on." else "Flashlight is off."
        } catch (e: Exception) {
            false to "Flashlight control failed: ${e.message}"
        }
    }

    fun openInstalledApp(appQuery: String): Pair<Boolean, String> {
        return try {
            val pm = context.packageManager
            val rawNeedle = appQuery.trim().lowercase()
            val compactNeedle = compactNorm(rawNeedle)
            if (compactNeedle.isEmpty()) return false to "Please name the app to open."

            // 1. Check launcher activities on device
            val launchIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            val activities = pm.queryIntentActivities(launchIntent, 0)
            val match = activities.firstOrNull { compactNorm(it.loadLabel(pm).toString()) == compactNeedle }
                ?: activities.firstOrNull { it.loadLabel(pm).toString().lowercase().startsWith(rawNeedle) }
                ?: activities.firstOrNull { compactNorm(it.loadLabel(pm).toString()).startsWith(compactNeedle) }
                ?: activities.firstOrNull { it.loadLabel(pm).toString().lowercase().contains(rawNeedle) }
                ?: activities.firstOrNull { compactNorm(it.loadLabel(pm).toString()).contains(compactNeedle) }

            if (match != null) {
                val pkg = match.activityInfo.packageName
                val intent = pm.getLaunchIntentForPackage(pkg)?.apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                } ?: Intent(Intent.ACTION_MAIN).apply {
                    addCategory(Intent.CATEGORY_LAUNCHER)
                    setClassName(pkg, match.activityInfo.name)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(intent)
                return true to "Opening ${match.loadLabel(pm)}."
            }

            // 2. Fallback to well-known Android / Motorola package names
            val candidatePkgs = commonPackages[compactNeedle].orEmpty()
            for (pkg in candidatePkgs) {
                val intent = pm.getLaunchIntentForPackage(pkg)?.apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                if (intent != null) {
                    context.startActivity(intent)
                    return true to "Opening $appQuery."
                }
            }

            // 3. Dedicated Camera intent fallback
            if (compactNeedle == "camera") {
                val camIntent = Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(camIntent)
                return true to "Opening Camera."
            }

            false to "I couldn't find an app named '$appQuery' on your phone."
        } catch (e: Exception) {
            false to "Failed to open '$appQuery': ${e.message}"
        }
    }

    fun setAlarm(hour: Int, minute: Int, label: String): Pair<Boolean, String> {
        return try {
            val intent = Intent(AlarmClock.ACTION_SET_ALARM).apply {
                putExtra(AlarmClock.EXTRA_HOUR, hour)
                putExtra(AlarmClock.EXTRA_MINUTES, minute)
                putExtra(AlarmClock.EXTRA_MESSAGE, label)
                putExtra(AlarmClock.EXTRA_SKIP_UI, false)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            val formatted = "%02d:%02d".format(hour, minute)
            true to "Alarm set for $formatted."
        } catch (e: Exception) {
            false to "Could not set alarm: ${e.message}"
        }
    }

    fun setTimer(seconds: Int, label: String): Pair<Boolean, String> {
        return try {
            val intent = Intent(AlarmClock.ACTION_SET_TIMER).apply {
                putExtra(AlarmClock.EXTRA_LENGTH, seconds)
                putExtra(AlarmClock.EXTRA_MESSAGE, label)
                putExtra(AlarmClock.EXTRA_SKIP_UI, false)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            val labelText = if (seconds >= 60) "${seconds / 60} minute(s)" else "$seconds second(s)"
            true to "Timer set for $labelText."
        } catch (e: Exception) {
            false to "Could not set timer: ${e.message}"
        }
    }

    fun resolveContactNumber(query: String): Pair<String?, String?> {
        val digits = query.filter { it.isDigit() || it == '+' }
        if (digits.length >= 3 && query.all { it.isDigit() || it in setOf('+', '-', ' ', '(', ')') }) {
            return digits to null
        }
        val granted = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.READ_CONTACTS,
        ) == PackageManager.PERMISSION_GRANTED
        if (!granted) return null to null

        context.contentResolver.query(
            ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
            arrayOf(
                ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
                ContactsContract.CommonDataKinds.Phone.NUMBER,
            ),
            "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} LIKE ?",
            arrayOf("%${query.trim()}%"),
            null,
        )?.use { cur ->
            if (cur.moveToFirst()) {
                val name = cur.getString(0)
                val num = cur.getString(1)
                return num to name
            }
        }
        return null to null
    }

    fun openDialerWithConfirmation(target: String): Pair<Boolean, String> {
        return try {
            val (resolvedNum, contactName) = resolveContactNumber(target)
            val digits = (resolvedNum ?: target).filter { it.isDigit() || it == '+' }
            if (digits.isEmpty()) {
                return false to "No phone number found for '$target'. Try saying the number or granting Contacts permission."
            }
            val intent = Intent(Intent.ACTION_DIAL, Uri.parse("tel:$digits")).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            val label = contactName ?: digits
            true to "Opening dialer for $label."
        } catch (e: Exception) {
            false to "Failed to open dialer: ${e.message}"
        }
    }

    fun openSmsComposerWithConfirmation(target: String, body: String = ""): Pair<Boolean, String> {
        return try {
            val (resolvedNum, contactName) = resolveContactNumber(target)
            val dest = resolvedNum ?: target
            val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:${Uri.encode(dest)}")).apply {
                if (body.isNotBlank()) putExtra("sms_body", body)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            true to "Opening messages for ${contactName ?: dest}."
        } catch (e: Exception) {
            false to "Could not open messaging app: ${e.message}"
        }
    }

    fun getPhoneBattery(): Pair<Boolean, String> {
        val bm = context.getSystemService(Context.BATTERY_SERVICE) as BatteryManager
        val pct = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        val charging = bm.isCharging
        val state = if (charging) "and charging right now" else "and running on battery"
        return true to "Your phone is at $pct percent $state."
    }

    fun getPhoneStorage(): Pair<Boolean, String> {
        val stat = StatFs(Environment.getDataDirectory().path)
        val totalGb = (stat.totalBytes / (1024.0 * 1024.0 * 1024.0))
        val freeGb = (stat.availableBytes / (1024.0 * 1024.0 * 1024.0))
        return true to "You have %.1f GB free out of %.1f GB on your phone.".format(freeGb, totalGb)
    }

    fun openDeviceSettings(section: String): Pair<Boolean, String> {
        val action = when (section) {
            "wifi" -> Settings.ACTION_WIFI_SETTINGS
            "bluetooth" -> Settings.ACTION_BLUETOOTH_SETTINGS
            "display" -> Settings.ACTION_DISPLAY_SETTINGS
            "sound" -> Settings.ACTION_SOUND_SETTINGS
            else -> Settings.ACTION_SETTINGS
        }
        return try {
            val intent = Intent(action).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
            context.startActivity(intent)
            true to "Opened $section settings."
        } catch (e: Exception) {
            false to "Could not open settings: ${e.message}"
        }
    }

    fun volumeControl(action: String): Pair<Boolean, String> {
        return try {
            val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
            when (action) {
                "up" -> am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_RAISE, AudioManager.FLAG_SHOW_UI)
                "down" -> am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_LOWER, AudioManager.FLAG_SHOW_UI)
                "mute" -> am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_MUTE, AudioManager.FLAG_SHOW_UI)
                "unmute" -> am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_UNMUTE, AudioManager.FLAG_SHOW_UI)
                "max" -> {
                    val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
                    am.setStreamVolume(AudioManager.STREAM_MUSIC, max, AudioManager.FLAG_SHOW_UI)
                }
            }
            true to "Volume $action adjusted."
        } catch (e: Exception) {
            false to "Volume adjustment failed: ${e.message}"
        }
    }

    fun controlMedia(action: String): Pair<Boolean, String> {
        return try {
            val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
            val code = when (action) {
                "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
                "previous" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
                else -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
            }
            val now = SystemClock.uptimeMillis()
            am.dispatchMediaKeyEvent(KeyEvent(now, now, KeyEvent.ACTION_DOWN, code, 0))
            am.dispatchMediaKeyEvent(KeyEvent(now, now, KeyEvent.ACTION_UP, code, 0))
            true to "Media $action sent."
        } catch (e: Exception) {
            false to "Media control failed: ${e.message}"
        }
    }

    fun openUrl(url: String): Pair<Boolean, String> {
        return try {
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            true to "Opening in your browser."
        } catch (e: Exception) {
            false to "Could not open link: ${e.message}"
        }
    }

    fun navigateMaps(destination: String): Pair<Boolean, String> {
        return try {
            val uri = Uri.parse("geo:0,0?q=${Uri.encode(destination)}")
            val intent = Intent(Intent.ACTION_VIEW, uri).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            true to "Opening Maps for $destination."
        } catch (e: Exception) {
            false to "Could not open Maps: ${e.message}"
        }
    }

    fun searchYouTube(query: String): Pair<Boolean, String> {
        val url = "https://www.youtube.com/results?search_query=${Uri.encode(query)}"
        return openUrl(url).let { it.first to "Searching YouTube for $query." }
    }

    fun searchGoogle(query: String): Pair<Boolean, String> {
        val url = "https://www.google.com/search?q=${Uri.encode(query)}"
        return openUrl(url).let { it.first to "Searching Google for $query." }
    }

    suspend fun recognizeTextOnDevice(bitmap: Bitmap): String = suspendCancellableCoroutine { cont ->
        val recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
        val image = InputImage.fromBitmap(bitmap, 0)
        recognizer.process(image)
            .addOnSuccessListener { visionText ->
                recognizer.close()
                if (cont.isActive) cont.resume(visionText.text.trim())
            }
            .addOnFailureListener {
                recognizer.close()
                if (cont.isActive) cont.resume("")
            }
    }
}
