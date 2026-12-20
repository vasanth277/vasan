"""Phase 3 tests for desktop voice engine, BrainClient, and JARVIS HUD widgets."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np

from desktop.voice import LocalWhisperSTT, TranscriptResult, VoiceRecorder, VoiceSynthesizer


def test_voice_synthesizer_lists_sapi5_voices_and_handles_empty():
    voices = VoiceSynthesizer.list_offline_voices()
    assert isinstance(voices, list)

    tts = VoiceSynthesizer(backend="offline")
    ok, mode = tts.speak("   ", language="en")
    assert ok is True
    assert mode == "empty"


def test_voice_recorder_cancellation():
    rec = VoiceRecorder()
    rec.cancel()
    assert rec._stop_event.is_set()


def test_whisper_stt_empty_audio():
    stt = LocalWhisperSTT(model_size="whisper-base")
    res = stt.transcribe(np.array([], dtype=np.float32))
    assert res == TranscriptResult(text="", language="en", confidence=0.0)


def test_jarvis_hud_instantiation_and_states():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from desktop.interface import JarvisHudWindow

    win = JarvisHudWindow()
    win.set_assistant_state("listening", "LISTENING...")
    win.set_audio_level(0.75)
    win.set_mic_status(True, "Realtek Mic")
    win.set_connection_status(True, "ONLINE (qwen3:4b)")
    win.set_transcript("Hello NOVA", "Good evening, sir.")
    win.show_confirmation(True)
    assert win.state_label.text() == "LISTENING..."
    assert win.confirm_container.isVisibleTo(win) is True
    win.show_confirmation(False)
    assert win.confirm_container.isVisibleTo(win) is False
    win.close()


def test_desktop_controller_turn_with_mocked_voice_and_brain():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from desktop.interface import JarvisHudWindow
    from desktop.main import DesktopAssistantController

    win = JarvisHudWindow()
    mock_brain = MagicMock()
    mock_brain.chat.return_value = {
        "reply": "Current local time is 6 PM.",
        "language": "en",
        "requires_confirmation": False,
        "pending_action_id": None,
    }
    ctrl = DesktopAssistantController(win, mock_brain)
    ctrl._mic_ok = True

    fake_audio = np.ones(1600, dtype=np.float32) * 0.1
    with (
        patch.object(ctrl.recorder, "record_utterance", return_value=fake_audio),
        patch.object(ctrl.stt, "transcribe", return_value=TranscriptResult("What time is it?", "en", 0.99)),
        patch.object(ctrl.tts, "speak", return_value=(True, "sapi5")) as mock_speak,
    ):
        ctrl._run_voice_turn()

    mock_brain.chat.assert_called_once()
    mock_speak.assert_called_once()
    win.close()
