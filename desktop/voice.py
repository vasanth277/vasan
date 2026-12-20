"""Voice system for NOVA JARVIS: mic capture with VAD, local Whisper STT (EN/TA), and configurable TTS."""

from __future__ import annotations

import asyncio
import io
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np


def default_whisper_cache_dir() -> Path:
    """Prefer D:\\NovaModels\\huggingface if D:\\ exists to preserve C:\\ disk space."""
    d_drive = Path("D:/")
    if d_drive.exists():
        path = d_drive / "NovaModels" / "huggingface"
    else:
        path = Path(__file__).resolve().parent.parent / "data" / "models" / "huggingface"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class MicStatus:
    available: bool
    device_name: str
    input_devices: List[str]
    error: Optional[str] = None


@dataclass
class TranscriptResult:
    text: str
    language: str
    confidence: float


def check_microphone_access(sample_rate: int = 16000) -> MicStatus:
    """Inspect Windows audio input devices and verify microphone stream permission."""
    try:
        import sounddevice as sd

        devices = sd.query_devices()
        input_names = [str(d["name"]) for d in devices if int(d.get("max_input_channels", 0)) > 0]
        if not input_names:
            return MicStatus(
                available=False,
                device_name="None",
                input_devices=[],
                error="No microphone input device detected on Windows.",
            )

        try:
            default_dev = sd.query_devices(kind="input")
            dev_name = str(default_dev["name"])
        except Exception:  # noqa: BLE001
            dev_name = input_names[0]

        # Probe opening a brief stream to surface Windows mic privacy denials immediately.
        with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32", blocksize=512):
            pass

        return MicStatus(available=True, device_name=dev_name, input_devices=input_names)
    except Exception as exc:  # noqa: BLE001
        return MicStatus(
            available=False,
            device_name="Unavailable",
            input_devices=[],
            error=(
                f"Microphone access unavailable: {exc}. "
                "Check Windows Settings > Privacy & security > Microphone."
            ),
        )


class VoiceRecorder:
    """Captures microphone audio with real-time energy Voice Activity Detection (VAD)."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        energy_threshold: float = 0.012,
        silence_seconds: float = 0.85,
        min_speech_seconds: float = 0.25,
        max_record_seconds: float = 15.0,
    ) -> None:
        self.sample_rate = sample_rate
        self.energy_threshold = energy_threshold
        self.silence_seconds = silence_seconds
        self.min_speech_seconds = min_speech_seconds
        self.max_record_seconds = max_record_seconds
        self._stop_event = threading.Event()

    def cancel(self) -> None:
        self._stop_event.set()

    def record_utterance(
        self,
        *,
        on_level: Optional[Callable[[float], None]] = None,
        on_speech_start: Optional[Callable[[], None]] = None,
        wait_timeout_seconds: float = 20.0,
    ) -> Optional[np.ndarray]:
        """Listen until speech starts and ends (or timeout/cancel), returning float32 mono PCM."""
        import sounddevice as sd

        self._stop_event.clear()
        block_size = int(self.sample_rate * 0.03)  # 30ms frames
        frames: List[np.ndarray] = []
        pre_roll: List[np.ndarray] = []
        max_pre_roll = 10  # ~300ms pre-speech buffer

        speech_started = False
        speech_frames = 0
        silence_frames = 0
        min_speech_frames = max(1, int(self.min_speech_seconds / 0.03))
        max_silence_frames = max(1, int(self.silence_seconds / 0.03))

        start_time = time.monotonic()
        speech_start_time = 0.0

        with sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            blocksize=block_size,
        ) as stream:
            while not self._stop_event.is_set():
                now = time.monotonic()
                if not speech_started and (now - start_time) >= wait_timeout_seconds:
                    return None
                if speech_started and (now - speech_start_time) >= self.max_record_seconds:
                    break

                data, _overflow = stream.read(block_size)
                mono = data[:, 0].copy()
                rms = float(np.sqrt(np.mean(np.square(mono))))
                if on_level:
                    on_level(min(1.0, rms * 12.0))

                if not speech_started:
                    pre_roll.append(mono)
                    if len(pre_roll) > max_pre_roll:
                        pre_roll.pop(0)
                    if rms >= self.energy_threshold:
                        speech_started = True
                        speech_start_time = now
                        frames.extend(pre_roll)
                        speech_frames = 1
                        silence_frames = 0
                        if on_speech_start:
                            on_speech_start()
                else:
                    frames.append(mono)
                    if rms >= self.energy_threshold:
                        speech_frames += 1
                        silence_frames = 0
                    else:
                        silence_frames += 1
                        if silence_frames >= max_silence_frames and speech_frames >= min_speech_frames:
                            break

        if not frames or speech_frames < min_speech_frames:
            return None
        return np.concatenate(frames).astype(np.float32)


class LocalWhisperSTT:
    """Offline multilingual speech-to-text powered by onnx-asr (Whisper ONNX on onnxruntime)."""

    def __init__(
        self,
        model_size: Optional[str] = None,
        download_root: Optional[Path] = None,
    ) -> None:
        self.model_size = model_size or os.getenv("NOVA_WHISPER_MODEL", "whisper-base")
        self.download_root = download_root or default_whisper_cache_dir()
        self._model = None
        self._lock = threading.Lock()

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                os.environ.setdefault("HF_HOME", str(self.download_root))
                os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
                import onnx_asr

                self._model = onnx_asr.load_model(self.model_size)
        return self._model

    def transcribe(
        self,
        audio: np.ndarray,
        *,
        language: Optional[str] = None,
    ) -> TranscriptResult:
        """Transcribe float32 16kHz mono audio into text and detected language."""
        if audio.size == 0:
            return TranscriptResult(text="", language="en", confidence=0.0)

        model = self._ensure_model()
        lang_arg = None if (not language or language == "auto") else language
        kwargs = {"language": lang_arg} if lang_arg else {}
        raw = model.recognize(audio.astype(np.float32), sample_rate=16000, **kwargs)
        text = str(raw or "").strip()

        # Detect Tamil script if auto language was used
        detected = lang_arg or ("ta" if any("\u0B80" <= ch <= "\u0BFF" for ch in text) else "en")
        return TranscriptResult(text=text, language=detected, confidence=1.0 if text else 0.0)


class VoiceSynthesizer:
    """Configurable bilingual TTS supporting offline Windows SAPI5 and free Edge neural voices."""

    DEFAULT_NEURAL_VOICES = {
        "en": os.getenv("NOVA_TTS_VOICE_EN", "en-US-AndrewMultilingualNeural"),
        "ta": os.getenv("NOVA_TTS_VOICE_TA", "ta-IN-ValluvarNeural"),
    }

    def __init__(
        self,
        *,
        backend: Optional[str] = None,
        rate: int = 175,
        offline_voice_id: Optional[str] = None,
    ) -> None:
        self.backend = (backend or os.getenv("NOVA_TTS_BACKEND", "auto")).lower()
        self.rate = rate
        self.offline_voice_id = offline_voice_id or os.getenv("NOVA_TTS_OFFLINE_VOICE")
        self._stop_event = threading.Event()
        self._speak_lock = threading.Lock()

    def stop(self) -> None:
        self._stop_event.set()
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def list_offline_voices() -> List[Dict[str, str]]:
        """Return installed Windows SAPI5 voices."""
        try:
            import pyttsx3

            engine = pyttsx3.init()
            voices = engine.getProperty("voices") or []
            result = [
                {
                    "id": str(v.id),
                    "name": str(getattr(v, "name", "Unknown")),
                    "languages": ",".join(str(x) for x in getattr(v, "languages", [])),
                }
                for v in voices
            ]
            engine.stop()
            return result
        except Exception:  # noqa: BLE001
            return []

    def speak(
        self,
        text: str,
        *,
        language: str = "en",
        on_level: Optional[Callable[[float], None]] = None,
    ) -> Tuple[bool, str]:
        """Speak text aloud using the selected backend, falling back cleanly if offline."""
        import re

        clean = re.sub(r"[*_`#]|[\U00010000-\U0010ffff]", "", text).strip()
        if not clean:
            return True, "empty"

        self._stop_event.clear()
        with self._speak_lock:
            use_neural = self.backend == "neural" or (self.backend == "auto")
            if use_neural:
                try:
                    self._speak_edge_tts(clean, language=language, on_level=on_level)
                    return True, f"neural:{self._neural_voice_for(language)}"
                except Exception:  # noqa: BLE001
                    if self.backend == "neural":
                        # Still fall back to SAPI5 rather than failing silently.
                        pass

            ok = self._speak_sapi5(clean, on_level=on_level)
            return ok, "sapi5"

    def _neural_voice_for(self, language: str) -> str:
        return self.DEFAULT_NEURAL_VOICES.get(language, self.DEFAULT_NEURAL_VOICES["en"])

    def _speak_edge_tts(
        self,
        text: str,
        *,
        language: str,
        on_level: Optional[Callable[[float], None]] = None,
    ) -> None:
        import edge_tts
        import sounddevice as sd
        import soundfile as sf

        voice_name = self._neural_voice_for(language)

        async def _synthesize_bytes() -> bytes:
            communicate = edge_tts.Communicate(text, voice=voice_name, rate="+6%")
            buf = bytearray()
            async for chunk in communicate.stream():
                if self._stop_event.is_set():
                    break
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])
            return bytes(buf)

        audio_bytes = asyncio.run(_synthesize_bytes())
        if not audio_bytes or self._stop_event.is_set():
            return

        pcm, sample_rate = sf.read(io.BytesIO(audio_bytes), dtype="float32")
        if pcm.ndim > 1:
            pcm = pcm.mean(axis=1)
        if pcm.size == 0:
            return

        chunk_len = 1024
        with sd.OutputStream(samplerate=int(sample_rate), channels=1, dtype="float32") as out:
            for idx in range(0, len(pcm), chunk_len):
                if self._stop_event.is_set():
                    break
                block = pcm[idx : idx + chunk_len]
                out.write(block)
                if on_level:
                    rms = float(np.sqrt(np.mean(np.square(block))))
                    on_level(min(1.0, rms * 6.0))
        if on_level:
            on_level(0.0)

    def _speak_sapi5(
        self,
        text: str,
        *,
        on_level: Optional[Callable[[float], None]] = None,
    ) -> bool:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            engine.setProperty("rate", self.rate)
            if self.offline_voice_id:
                voices = engine.getProperty("voices") or []
                for v in voices:
                    if self.offline_voice_id.lower() in str(v.id).lower() or self.offline_voice_id.lower() in str(getattr(v, "name", "")).lower():
                        engine.setProperty("voice", v.id)
                        break

            if on_level:
                on_level(0.45)
            engine.say(text)
            engine.runAndWait()
            engine.stop()
            if on_level:
                on_level(0.0)
            return True
        except Exception:  # noqa: BLE001
            if on_level:
                on_level(0.0)
            return False
