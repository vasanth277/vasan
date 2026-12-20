"""Desktop voice-first orchestrator connecting microphone, Whisper STT, Brain API, TTS, and JARVIS HUD."""

from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from desktop.interface import JarvisHudWindow
from desktop.voice import (
    LocalWhisperSTT,
    MicStatus,
    VoiceRecorder,
    VoiceSynthesizer,
    check_microphone_access,
)
from desktop.wakeword import WakeWordDetector

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_auth_token() -> str:
    env_token = os.getenv("NOVA_AUTH_TOKEN", "").strip()
    if env_token:
        return env_token
    token_file = PROJECT_ROOT / "data" / ".nova_auth_token"
    if token_file.exists():
        return token_file.read_text(encoding="utf-8").strip()
    return ""


class BrainClient:
    """HTTP client communicating securely with the local NOVA JARVIS Brain."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        token: Optional[str] = None,
        timeout: float = 360.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token if token is not None else load_auth_token()
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        return {"X-NOVA-Token": self.token} if self.token else {}

    def health(self) -> Dict[str, Any]:
        resp = httpx.get(f"{self.base_url}/health", timeout=5.0)
        resp.raise_for_status()
        return resp.json()

    def chat(
        self,
        message: str,
        *,
        session_id: str = "desktop-voice",
        language: str = "auto",
    ) -> Dict[str, Any]:
        resp = httpx.post(
            f"{self.base_url}/chat",
            headers=self._headers(),
            json={
                "message": message,
                "session_id": session_id,
                "language": language,
                "source": "desktop-voice",
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def resolve_pending(self, pending_action_id: str, confirmed: bool) -> Dict[str, Any]:
        resp = httpx.post(
            f"{self.base_url}/execute",
            headers=self._headers(),
            json={"pending_action_id": pending_action_id, "confirmed": confirmed},
            timeout=30.0,
        )
        resp.raise_for_status()
        return resp.json()


class DesktopSignals(QObject):
    state_changed = Signal(str, str)
    audio_level = Signal(float)
    mic_updated = Signal(bool, str)
    conn_updated = Signal(bool, str)
    transcript_updated = Signal(str, str)
    confirmation_toggled = Signal(bool)


class DesktopAssistantController:
    """Coordinates voice capture, STT, Brain requests, TTS output, and HUD updates."""

    def __init__(self, window: JarvisHudWindow, brain: BrainClient) -> None:
        self.window = window
        self.brain = brain
        self.signals = DesktopSignals()

        self.recorder = VoiceRecorder()
        self.stt = LocalWhisperSTT()
        self.tts = VoiceSynthesizer()
        self.wake_detector = WakeWordDetector(self.stt)

        self.language = "auto"
        self.session_id = "desktop-voice"
        self.loop_enabled = False
        self.wake_enabled = False
        self.pending_action_id: Optional[str] = None
        self._busy_lock = threading.Lock()
        self._shutdown = threading.Event()
        self._mic_ok = False

        self._wire_signals()

    def _wire_signals(self) -> None:
        self.signals.state_changed.connect(self.window.set_assistant_state)
        self.signals.audio_level.connect(self.window.set_audio_level)
        self.signals.mic_updated.connect(self.window.set_mic_status)
        self.signals.conn_updated.connect(self.window.set_connection_status)
        self.signals.transcript_updated.connect(self.window.set_transcript)
        self.signals.confirmation_toggled.connect(self.window.show_confirmation)

        self.window.listen_requested.connect(self.trigger_single_turn)
        self.window.stop_speech_requested.connect(self.stop_speaking)
        self.window.voice_loop_toggled.connect(self.set_voice_loop)
        self.window.wake_word_toggled.connect(self.set_wake_word)
        self.window.language_changed.connect(self.set_language)
        self.window.voice_changed.connect(self.set_voice_backend)
        self.window.approval_decided.connect(self.handle_approval)

    def startup_checks(self) -> None:
        def _check() -> None:
            mic: MicStatus = check_microphone_access()
            self._mic_ok = mic.available
            if mic.available:
                short_name = mic.device_name[:22]
                self.signals.mic_updated.emit(True, short_name)
            else:
                self.signals.mic_updated.emit(False, "BLOCKED / NONE")
                self.signals.transcript_updated.emit("—", mic.error or "Microphone unavailable.")

            try:
                health = self.brain.health()
                ok = health.get("status") == "healthy"
                label = f"ONLINE ({health.get('model', 'qwen3:4b-instruct')})" if ok else "DEGRADED"
                self.signals.conn_updated.emit(ok, label)
            except Exception as exc:  # noqa: BLE001
                self.signals.conn_updated.emit(False, "OFFLINE")
                self.signals.transcript_updated.emit("—", f"Cannot reach Brain server: {exc}")

            # Pre-warm Whisper ONNX in background so first wake/voice turn has zero cold-load lag.
            try:
                self.stt._ensure_model()
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=_check, daemon=True).start()

    def set_language(self, lang: str) -> None:
        self.language = lang

    def set_voice_backend(self, backend: str) -> None:
        self.tts.backend = backend

    def stop_speaking(self) -> None:
        self.tts.stop()
        self.recorder.cancel()
        self.signals.audio_level.emit(0.0)
        self.signals.state_changed.emit("idle", "STANDBY")

    def set_voice_loop(self, enabled: bool) -> None:
        self.loop_enabled = enabled
        if enabled:
            self.trigger_voice_loop()
        else:
            self.recorder.cancel()

    def set_wake_word(self, enabled: bool) -> None:
        self.wake_enabled = enabled
        if enabled:
            if not self._mic_ok:
                self.signals.state_changed.emit("error", "MIC UNAVAILABLE")
                return
            self.signals.state_changed.emit("idle", 'WAKE WORD "HEY NOVA" ARMED')
            self.wake_detector.start(
                on_wake=self._on_wake_triggered,
                on_level=lambda lvl: self.signals.audio_level.emit(lvl),
                on_error=lambda err: self.signals.transcript_updated.emit("—", f"Wake word error: {err}"),
            )
        else:
            self.wake_detector.stop()
            self.signals.state_changed.emit("idle", "STANDBY")

    def _on_wake_triggered(self, inline_command: str = "") -> None:
        try:
            import winsound

            winsound.Beep(880, 100)
        except Exception:  # noqa: BLE001
            pass

        def _run_and_rearm() -> None:
            if inline_command and len(inline_command.split()) >= 2:
                self._process_text_turn(inline_command, detected_lang=self.language)
            else:
                self._run_voice_turn()
            if self.wake_enabled and not self._shutdown.is_set():
                self.wake_detector.resume()
                self.signals.state_changed.emit("idle", 'WAKE WORD "HEY NOVA" ARMED')

        threading.Thread(target=_run_and_rearm, daemon=True).start()

    def trigger_single_turn(self) -> None:
        threading.Thread(target=self._run_voice_turn, daemon=True).start()

    def trigger_voice_loop(self) -> None:
        def _loop() -> None:
            while self.loop_enabled and not self._shutdown.is_set():
                self._run_voice_turn()

        threading.Thread(target=_loop, daemon=True).start()

    def _process_text_turn(self, text: str, detected_lang: str = "auto") -> None:
        if not self._busy_lock.acquire(blocking=False):
            return
        try:
            self.signals.transcript_updated.emit(text, "Thinking...")
            self.signals.state_changed.emit("thinking", "THINKING...")
            req_lang = detected_lang if self.language == "auto" else self.language
            response = self.brain.chat(text, session_id=self.session_id, language=req_lang)
            reply = str(response.get("reply", "")).strip()
            reply_lang = str(response.get("language", req_lang if req_lang != "auto" else "en"))
            needs_confirm = bool(response.get("requires_confirmation", False))
            self.pending_action_id = response.get("pending_action_id")

            self.signals.transcript_updated.emit(text, reply)
            self.signals.confirmation_toggled.emit(needs_confirm)
            self.signals.state_changed.emit(
                "approval" if needs_confirm else "speaking",
                "AWAITING APPROVAL" if needs_confirm else "SPEAKING...",
            )
            self.tts.speak(reply, language=reply_lang, on_level=lambda lvl: self.signals.audio_level.emit(lvl))
            self.signals.audio_level.emit(0.0)
            if not needs_confirm:
                self.signals.state_changed.emit("idle", "STANDBY")
        except Exception as exc:  # noqa: BLE001
            self.signals.state_changed.emit("error", "ERROR")
            self.signals.transcript_updated.emit("—", f"Error: {exc}")
        finally:
            self._busy_lock.release()

    def _run_voice_turn(self) -> None:
        if not self._busy_lock.acquire(blocking=False):
            return
        try:
            if not self._mic_ok:
                mic = check_microphone_access()
                self._mic_ok = mic.available
                if not mic.available:
                    self.signals.mic_updated.emit(False, "UNAVAILABLE")
                    self.signals.state_changed.emit("error", "MIC UNAVAILABLE")
                    self.signals.transcript_updated.emit("—", mic.error or "No microphone available.")
                    return

            self.signals.state_changed.emit("listening", "LISTENING...")
            audio = self.recorder.record_utterance(
                on_level=lambda lvl: self.signals.audio_level.emit(lvl),
            )
            self.signals.audio_level.emit(0.0)
            if audio is None:
                self.signals.state_changed.emit("idle", "STANDBY")
                return

            self.signals.state_changed.emit("thinking", "TRANSCRIBING...")
            transcript = self.stt.transcribe(audio, language=self.language)
            if not transcript.text:
                self.signals.state_changed.emit("idle", "STANDBY")
                return

            self.signals.transcript_updated.emit(transcript.text, "Thinking...")
            self.signals.state_changed.emit("thinking", "THINKING...")

            req_lang = transcript.language if self.language == "auto" else self.language
            response = self.brain.chat(
                transcript.text,
                session_id=self.session_id,
                language=req_lang,
            )

            reply = str(response.get("reply", "")).strip()
            reply_lang = str(response.get("language", req_lang))
            needs_confirm = bool(response.get("requires_confirmation", False))
            self.pending_action_id = response.get("pending_action_id")

            self.signals.transcript_updated.emit(transcript.text, reply)
            self.signals.confirmation_toggled.emit(needs_confirm)

            if needs_confirm:
                self.signals.state_changed.emit("approval", "AWAITING APPROVAL")
            else:
                self.signals.state_changed.emit("speaking", "SPEAKING...")

            self.tts.speak(
                reply,
                language=reply_lang,
                on_level=lambda lvl: self.signals.audio_level.emit(lvl),
            )
            self.signals.audio_level.emit(0.0)

            if not needs_confirm:
                self.signals.state_changed.emit("idle", "STANDBY")
        except Exception as exc:  # noqa: BLE001
            self.signals.state_changed.emit("error", "ERROR")
            self.signals.transcript_updated.emit("—", f"Error: {exc}")
        finally:
            self._busy_lock.release()

    def handle_approval(self, confirmed: bool) -> None:
        action_id = self.pending_action_id
        self.pending_action_id = None
        self.signals.confirmation_toggled.emit(False)
        if not action_id:
            return

        def _resolve() -> None:
            try:
                self.signals.state_changed.emit("thinking", "EXECUTING...")
                res = self.brain.resolve_pending(action_id, confirmed)
                msg = str(res.get("message", "Done."))
                self.signals.transcript_updated.emit("Approval decision", msg)
                self.signals.state_changed.emit("speaking", "SPEAKING...")
                self.tts.speak(msg, language="en", on_level=lambda lvl: self.signals.audio_level.emit(lvl))
                self.signals.state_changed.emit("idle", "STANDBY")
            except Exception as exc:  # noqa: BLE001
                self.signals.state_changed.emit("error", "ERROR")
                self.signals.transcript_updated.emit("Approval decision", f"Failed: {exc}")

        threading.Thread(target=_resolve, daemon=True).start()

    def shutdown(self) -> None:
        self._shutdown.set()
        self.loop_enabled = False
        self.wake_enabled = False
        self.wake_detector.stop()
        self.recorder.cancel()
        self.tts.stop()


def run_diagnostics() -> int:
    """Verify microphone, TTS voices, and Brain connectivity in non-GUI check mode."""
    mic = check_microphone_access()
    voices = VoiceSynthesizer.list_offline_voices()
    brain = BrainClient()
    print(f"MIC_AVAILABLE={mic.available} DEVICE={mic.device_name} INPUTS={len(mic.input_devices)}")
    if mic.error:
        print(f"MIC_ERROR={mic.error}")
    print(f"OFFLINE_VOICES={len(voices)} NAMES={[v['name'] for v in voices]}")
    try:
        health = brain.health()
        print(f"BRAIN_HEALTH={health}")
    except Exception as exc:  # noqa: BLE001
        print(f"BRAIN_ERROR={exc}")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="NOVA JARVIS Desktop Voice Assistant")
    parser.add_argument("--check", action="store_true", help="Run voice/mic/brain diagnostics and exit")
    args = parser.parse_args()

    if args.check:
        return run_diagnostics()

    app = QApplication(sys.argv)
    window = JarvisHudWindow()
    controller = DesktopAssistantController(window, BrainClient())
    app.aboutToQuit.connect(controller.shutdown)

    window.show()
    controller.startup_checks()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
