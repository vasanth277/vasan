package com.novajarvis.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CommandRouterTest {
    @Test
    fun parsesAllMobileCommandsDirectly() {
        assertEquals(LocalPhoneCommand.ToggleFlashlight(true), PhoneCommandParser.parse("Turn on flashlight"))
        assertEquals(LocalPhoneCommand.ToggleFlashlight(false), PhoneCommandParser.parse("Turn off torch"))

        val alarm = PhoneCommandParser.parse("Set an alarm for 6:30 am")
        assertTrue(alarm is LocalPhoneCommand.SetAlarm)
        alarm as LocalPhoneCommand.SetAlarm
        assertEquals(6, alarm.hour)
        assertEquals(30, alarm.minute)

        val timer = PhoneCommandParser.parse("Set a timer for 5 minutes")
        assertEquals(LocalPhoneCommand.SetTimer(300, "VASAN Timer"), timer)

        assertEquals(LocalPhoneCommand.PreparePhoneCall("Mom"), PhoneCommandParser.parse("Call Mom"))
        assertEquals(LocalPhoneCommand.OpenAndroidApp("WhatsApp"), PhoneCommandParser.parse("Open WhatsApp"))
        assertEquals(LocalPhoneCommand.OpenAndroidApp("WhatsApp"), PhoneCommandParser.parse("Can you please open the WhatsApp app"))
        assertEquals(LocalPhoneCommand.OpenAndroidApp("Camera"), PhoneCommandParser.parse("Launch Camera"))
        assertEquals(LocalPhoneCommand.CaptureCameraQuestion, PhoneCommandParser.parse("Scan text"))
        assertEquals(LocalPhoneCommand.PhoneBattery, PhoneCommandParser.parse("Phone battery"))
        assertEquals(LocalPhoneCommand.VolumeControl("up"), PhoneCommandParser.parse("Volume up"))
        assertEquals(LocalPhoneCommand.NavigateMaps("Chennai"), PhoneCommandParser.parse("Navigate to Chennai"))
    }

    @Test
    fun detectsWakeWordAndMathLocally() {
        assertTrue(WakeWordParser.isWakePhrase("Hey Vasan, what time is it?"))
        assertTrue(WakeWordParser.isWakePhrase("Hey Vason, open WhatsApp"))
        assertEquals("what time is it?", WakeWordParser.stripWakePrefix("Hey Vasan, what time is it?"))
        assertEquals("open WhatsApp", WakeWordParser.stripWakePrefix("Hey Vason, open WhatsApp"))
        assertFalse(WakeWordParser.isWakePhrase("Good morning"))

        assertEquals("1200", MathEvaluator.tryEvaluate("What is 25 * 48"))
        assertEquals("360", MathEvaluator.tryEvaluate("15% of 2400"))
        assertNull(PhoneCommandParser.parse("Who is Alan Turing?"))

        val a = floatArrayOf(1f, 0f, 0f)
        val b = floatArrayOf(1f, 0f, 0f)
        val c = floatArrayOf(0f, 1f, 0f)
        assertTrue(SpeakerMath.cosineSimilarity(a, b) > 0.99f)
        assertTrue(SpeakerMath.cosineSimilarity(a, c) < 0.01f)
    }
}
