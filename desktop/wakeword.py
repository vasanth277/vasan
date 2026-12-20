"""Local wake-word detector for 'HEY NOVA' using RMS gating and local Whisper ONNX."""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from typing import Callable, Deque, Optional

import numpy as np

from desktop.voice import LocalWhisperSTT

_WAKE_PATTERNS = (
    re.compile(r"\bhey[\s,.\-]*nova\b", re.IGNORECASE),
    re.compile(r"\bhay[\s,.\-]*nova\b", re.IGNORECASE),
    re.compile(r"\ba[\s,.\-]*nova\b", re.IGNORECASE),
    re.compile(r"\bhey[\s,.\-]*noah\b", re.IGNORECASE),
    re.compile(r"நோவா", re.IGNORECASE),
)


def is_wake_phrase(transcript: str) -> bool:
    """Return True if the transcribed text contains the 'HEY NOVA' wake word."""
    cleaned = transcript.strip()
    if not cleaned:
        return False
    return any(pattern.search(cleaned) for pattern in _WAKE_PATTERNS)


def extract_command_after_wake(transcript: str) -> str:
    """Return any inline spoken command immediately following the wake word, if present."""
    cleaned = transcript.strip()
    for pattern in _WAKE_PATTERNS:
        m = pattern.search(cleaned)
        if m:
            trailing = cleaned[m.end() :].strip(" ,.!?:;-")
            return trailing
    return ""


class WakeWordDetector:
    """Low-CPU local wake-word listener for 'HEY NOVA'."""

    def __init__(
        self,
        stt: LocalWhisperSTT,
        *,
        sample_rate: int = 16000,
        window_seconds: float = 1.4,
        energy_threshold: float = 0.012,
        cooldown_seconds: float = 2.0,
    ) -> None:
        self.stt = stt
        self.sample_rate = sample_rate
        self.window_seconds = window_seconds
        self.energy_threshold = energy_threshold
        self.cooldown_seconds = cooldown_seconds
        self._stop_event = threading.Event()
        self._paused = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def start(
        self,
        *,
        on_wake: Callable[[str], None],
        on_level: Optional[Callable[[float], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._stop_event.clear()
        self._paused.clear()
        self._thread = threading.Thread(
            target=self._listen_loop,
            kwargs={"on_wake": on_wake, "on_level": on_level, "on_error": on_error},
            daemon=True,
        )
        self._thread.start()

    def _listen_loop(
        self,
        *,
        on_wake: Callable[[str], None],
        on_level: Optional[Callable[[float], None]],
        on_error: Optional[Callable[[str], None]],
    ) -> None:
        import sounddevice as sd

        block_size = int(self.sample_rate * 0.1)  # 100ms blocks
        max_blocks = max(5, int(self.window_seconds / 0.1))
        ring: Deque[np.ndarray] = deque(maxlen=max_blocks)
        last_trigger = 0.0
        last_check = 0.0

        try:
            with sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                blocksize=block_size,
            ) as stream:
                while not self._stop_event.is_set():
                    data, _overflow = stream.read(block_size)
                    if self._paused.is_set():
                        ring.clear()
                        continue

                    mono = data[:, 0].copy()
                    ring.append(mono)
                    rms = float(np.sqrt(np.mean(np.square(mono))))
                    if on_level:
                        on_level(min(1.0, rms * 10.0))

                    now = time.monotonic()
                    if rms < self.energy_threshold:
                        continue
                    if (now - last_trigger) < self.cooldown_seconds:
                        continue
                    if (now - last_check) < 0.45 or len(ring) < 4:
                        continue

                    last_check = now
                    audio = np.concatenate(list(ring)).astype(np.float32)
                    res = self.stt.transcribe(audio, language="en")
                    if is_wake_phrase(res.text):
                        inline_cmd = extract_command_after_wake(res.text)
                        last_trigger = time.monotonic()
                        ring.clear()
                        self.pause()
                        on_wake(inline_cmd)
        except Exception as exc:  # noqa: BLE001
            if on_error:
                on_error(str(exc))
