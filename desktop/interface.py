"""Redesigned holographic Iron Man JARVIS-inspired responsive desktop HUD using PySide6."""

from __future__ import annotations

import math
from typing import List

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


STATE_COLORS = {
    "idle": QColor("#00E5FF"),
    "listening": QColor("#00FFA3"),
    "thinking": QColor("#60A5FA"),
    "speaking": QColor("#38BDF8"),
    "approval": QColor("#F59E0B"),
    "error": QColor("#F43F5E"),
}


class JarvisCoreWidget(QWidget):
    """Multi-layered holographic JARVIS arc-reactor core with radial spectrum and HUD telemetry."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(280, 280)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._state = "idle"
        self._level = 0.0
        self._smooth_level = 0.0
        self._phase = 0.0
        self._radial_bars: List[float] = [0.15] * 48

    def set_state(self, state: str) -> None:
        self._state = state
        self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, level))

    def advance(self, dt: float = 0.033) -> None:
        speed = {
            "idle": 0.9,
            "listening": 2.6,
            "thinking": 4.8,
            "speaking": 3.2,
            "approval": 1.6,
            "error": 1.1,
        }.get(self._state, 1.0)
        self._phase = (self._phase + dt * speed) % (math.tau * 200)
        self._smooth_level += (self._level - self._smooth_level) * 0.32

        # Update 48 radial voice spectrum bars around the core perimeter
        n = len(self._radial_bars)
        for i in range(n):
            wave = 0.5 + 0.5 * math.sin(self._phase * 2.4 + i * 0.55)
            ripple = 0.5 + 0.5 * math.cos(self._phase * 1.5 - i * 0.3)
            if self._state in {"listening", "speaking"}:
                target = 0.18 + (0.28 + 0.72 * self._smooth_level) * (0.55 * wave + 0.45 * ripple)
            elif self._state == "thinking":
                target = 0.20 + 0.48 * wave
            else:
                target = 0.10 + 0.12 * wave
            self._radial_bars[i] += (target - self._radial_bars[i]) * 0.28
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, h / 2.0
        base_r = max(54.0, min(w, h) * 0.37)

        accent = STATE_COLORS.get(self._state, STATE_COLORS["idle"])
        secondary = QColor("#38BDF8") if self._state != "error" else QColor("#FB7185")
        pulse = 0.5 + 0.5 * math.sin(self._phase * 2.2)
        boost = self._smooth_level * 18.0

        # Subtle HUD radar crosshair & faint concentric grid rings
        grid_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 26), 1.0)
        painter.setPen(grid_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for mult in (0.72, 1.02, 1.28, 1.44):
            rr = base_r * mult
            painter.drawEllipse(QPointF(cx, cy), rr, rr)
        painter.drawLine(QPointF(cx - base_r * 1.48, cy), QPointF(cx + base_r * 1.48, cy))
        painter.drawLine(QPointF(cx, cy - base_r * 1.48), QPointF(cx, cy + base_r * 1.48))

        # Deep radial volumetric aura
        aura = QRadialGradient(QPointF(cx, cy), base_r * 1.55 + boost)
        c0 = QColor(accent)
        c0.setAlpha(105 if self._state == "idle" else 155)
        c1 = QColor(0, 110, 255, 45)
        c2 = QColor(accent.red(), accent.green(), accent.blue(), 0)
        aura.setColorAt(0.0, c0)
        aura.setColorAt(0.55, c1)
        aura.setColorAt(1.0, c2)
        painter.setBrush(aura)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(cx, cy), base_r * 1.55 + boost, base_r * 1.55 + boost)

        # Layer 1: Outer tactical degree-dial (60 precision ticks)
        tick_inner = base_r * 1.18
        for i in range(60):
            ang = math.radians(i * 6.0) + self._phase * 0.12
            is_major = (i % 5 == 0)
            tick_len = 10.0 if is_major else 5.0
            alpha = 180 if is_major else 75
            painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), alpha), 1.8 if is_major else 1.0))
            x1 = cx + math.cos(ang) * tick_inner
            y1 = cy + math.sin(ang) * tick_inner
            x2 = cx + math.cos(ang) * (tick_inner + tick_len)
            y2 = cy + math.sin(ang) * (tick_inner + tick_len)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        # Layer 2: Radial audio spectrum bars radiating around the core
        spec_inner = base_r * 0.94 + boost * 0.25
        for idx, amp in enumerate(self._radial_bars):
            ang = (idx / len(self._radial_bars)) * math.tau + self._phase * 0.25
            bar_len = 4.0 + amp * (base_r * 0.22)
            col = QColor(accent)
            col.setAlpha(115 + int(130 * min(1.0, amp)))
            painter.setPen(QPen(col, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            x1 = cx + math.cos(ang) * spec_inner
            y1 = cy + math.sin(ang) * spec_inner
            x2 = cx + math.cos(ang) * (spec_inner + bar_len)
            y2 = cy + math.sin(ang) * (spec_inner + bar_len)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        # Layer 3: Counter-rotating segmented Stark-tech arcs
        outer_r = base_r * 0.88 + boost * 0.15
        outer_rect = QRectF(cx - outer_r, cy - outer_r, outer_r * 2, outer_r * 2)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 220), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        deg1 = math.degrees(self._phase * 1.0)
        for i in range(4):
            painter.drawArc(outer_rect, int((deg1 + i * 90) * 16), 56 * 16)

        mid_r = base_r * 0.74 + boost * 0.12
        mid_rect = QRectF(cx - mid_r, cy - mid_r, mid_r * 2, mid_r * 2)
        painter.setPen(QPen(QColor(secondary.red(), secondary.green(), secondary.blue(), 210), 2.2, Qt.PenStyle.DashLine))
        deg2 = -math.degrees(self._phase * 1.6)
        for i in range(3):
            painter.drawArc(mid_rect, int((deg2 + i * 120) * 16), 78 * 16)

        # Layer 4: Rotating geometric hexagon energy frame
        hex_r = base_r * 0.58 + boost * 0.1
        hex_pts = []
        for i in range(6):
            a = self._phase * 0.6 + i * (math.tau / 6.0)
            hex_pts.append(QPointF(cx + math.cos(a) * hex_r, cy + math.sin(a) * hex_r))
        painter.setPen(QPen(QColor(186, 230, 253, 150), 1.6))
        painter.drawPolygon(QPolygonF(hex_pts))

        # Layer 5: Orbiting scanner nodes (brighter in thinking/listening)
        node_r = base_r * 1.08
        for i in range(3):
            a = self._phase * 1.9 + i * (math.tau / 3.0)
            nx = cx + math.cos(a) * node_r
            ny = cy + math.sin(a) * node_r
            painter.setBrush(QColor("#E0F7FF"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(nx, ny), 3.6 if self._state == "thinking" else 2.6, 3.6 if self._state == "thinking" else 2.6)

        # Layer 6: Glowing plasma reactor core sphere
        core_r = base_r * (0.40 + 0.035 * pulse) + boost * 0.35
        core_grad = QRadialGradient(QPointF(cx, cy), core_r)
        core_grad.setColorAt(0.0, QColor(245, 253, 255, 255))
        core_grad.setColorAt(0.32, accent)
        core_grad.setColorAt(0.78, QColor(0, 95, 210, 210))
        core_grad.setColorAt(1.0, QColor(2, 20, 58, 120))
        painter.setBrush(core_grad)
        painter.setPen(QPen(QColor(224, 247, 255, 220), 1.8))
        painter.drawEllipse(QPointF(cx, cy), core_r, core_r)


class WaveformWidget(QWidget):
    """Dual-layer holographic audio waveform with neon bars and smooth energy curve."""

    def __init__(self, parent: QWidget | None = None, bars: int = 44) -> None:
        super().__init__(parent)
        self.setMinimumHeight(76)
        self.setMaximumHeight(96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._bars = bars
        self._state = "idle"
        self._level = 0.0
        self._phase = 0.0
        self._history: List[float] = [0.14] * bars

    def set_state(self, state: str) -> None:
        self._state = state

    def push_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, level))

    def advance(self, dt: float = 0.033) -> None:
        self._phase += dt * 5.2
        if self._state in {"listening", "speaking"}:
            target = max(0.18, self._level)
        elif self._state == "thinking":
            target = 0.34 + 0.24 * abs(math.sin(self._phase * 1.5))
        else:
            target = 0.12 + 0.08 * abs(math.sin(self._phase * 0.7))

        self._history.pop(0)
        self._history.append(target)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        mid_y = h / 2.0

        accent = STATE_COLORS.get(self._state, STATE_COLORS["idle"])
        painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 45), 1.0))
        painter.drawLine(QPointF(0, mid_y), QPointF(w, mid_y))

        step = w / max(1, self._bars)
        bar_w = max(3.0, step * 0.46)
        top_points: List[QPointF] = []

        for idx, amp in enumerate(self._history):
            # Symmetric center weighting so edges taper cleanly like a Stark equalizer
            center_dist = abs((idx / max(1, self._bars - 1)) - 0.5) * 2.0
            taper = 1.0 - 0.45 * (center_dist**1.6)
            wave_mod = 0.65 + 0.35 * math.sin(self._phase + idx * 0.38)
            bar_h = max(6.0, (h * 0.82) * amp * wave_mod * taper)
            x = idx * step + (step - bar_w) / 2.0
            y = mid_y - bar_h / 2.0

            grad = QLinearGradient(x, y, x, y + bar_h)
            c_top = QColor("#E0F7FF")
            c_top.setAlpha(210)
            c_mid = QColor(accent)
            c_mid.setAlpha(185)
            grad.setColorAt(0.0, c_top)
            grad.setColorAt(0.5, c_mid)
            grad.setColorAt(1.0, c_top)

            painter.setBrush(grad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(x, y, bar_w, bar_h), bar_w / 2.0, bar_w / 2.0)
            top_points.append(QPointF(x + bar_w / 2.0, y))

        if len(top_points) > 2:
            path = QPainterPath(top_points[0])
            for pt in top_points[1:]:
                path.lineTo(pt)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 130), 1.4))
            painter.drawPath(path)


class JarvisHudWindow(QMainWindow):
    """Redesigned futuristic Iron Man JARVIS HUD window."""

    listen_requested = Signal()
    stop_speech_requested = Signal()
    voice_loop_toggled = Signal(bool)
    wake_word_toggled = Signal(bool)
    language_changed = Signal(str)
    voice_changed = Signal(str)
    approval_decided = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("NOVA JARVIS – Personal AI Companion")
        self.resize(960, 740)
        self.setMinimumSize(700, 560)

        self._build_ui()

        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._on_tick)
        self._anim_timer.start(33)

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("RootCanvas")
        self.setCentralWidget(root)

        self.setStyleSheet(
            """
            #RootCanvas {
                background: qradialgradient(cx:0.5, cy:0.38, radius:0.9,
                    stop:0 #0E2447, stop:0.48 #061124, stop:1 #02050D);
                color: #E2F1FF;
                font-family: "Segoe UI", sans-serif;
            }
            QFrame#HudPanel {
                background-color: rgba(8, 22, 44, 190);
                border: 1px solid rgba(0, 229, 255, 115);
                border-radius: 14px;
            }
            QFrame#SideTelemetry {
                background-color: rgba(7, 19, 38, 150);
                border: 1px solid rgba(56, 189, 248, 70);
                border-radius: 12px;
            }
            QLabel#BadgeOk {
                background-color: rgba(0, 255, 163, 30);
                border: 1px solid rgba(0, 255, 163, 175);
                border-radius: 10px;
                padding: 5px 12px;
                color: #6EE7B7;
                font-weight: 700;
                font-size: 11px;
                letter-spacing: 1px;
            }
            QLabel#BadgeWarn {
                background-color: rgba(245, 158, 11, 35);
                border: 1px solid rgba(245, 158, 11, 175);
                border-radius: 10px;
                padding: 5px 12px;
                color: #FCD34D;
                font-weight: 700;
                font-size: 11px;
                letter-spacing: 1px;
            }
            QPushButton#PrimaryMicBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #00E5FF, stop:1 #0284C7);
                border: 2px solid #BAE6FD;
                border-radius: 22px;
                padding: 10px 24px;
                color: #02131D;
                font-size: 13px;
                font-weight: 800;
                letter-spacing: 1px;
            }
            QPushButton#PrimaryMicBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #67E8F9, stop:1 #38BDF8);
            }
            QPushButton {
                background-color: rgba(12, 34, 66, 190);
                border: 1px solid rgba(0, 229, 255, 125);
                border-radius: 12px;
                padding: 8px 15px;
                color: #BAE6FD;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: rgba(0, 229, 255, 55);
                border-color: #00E5FF;
                color: #FFFFFF;
            }
            QPushButton:checked {
                background-color: rgba(0, 255, 163, 75);
                border: 1px solid #00FFA3;
                color: #ECFDF5;
            }
            QComboBox {
                background-color: rgba(7, 19, 38, 230);
                border: 1px solid rgba(0, 229, 255, 130);
                border-radius: 10px;
                padding: 6px 10px;
                color: #E0F7FF;
                font-weight: 600;
            }
            """
        )

        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(12)

        # Top holographic HUD bar
        top_bar = QHBoxLayout()
        brand_col = QVBoxLayout()
        brand_col.setSpacing(1)
        title = QLabel("N.O.V.A // J.A.R.V.I.S")
        title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        title.setStyleSheet("color: #00E5FF; letter-spacing: 4px;")
        subtitle = QLabel("NEURAL VOICE & CROSS-DEVICE CORE")
        subtitle.setStyleSheet("color: #64748B; font-size: 10px; font-weight: 700; letter-spacing: 2px;")
        brand_col.addWidget(title)
        brand_col.addWidget(subtitle)
        top_bar.addLayout(brand_col)
        top_bar.addStretch(1)

        self.mic_badge = QLabel("MIC: CHECKING")
        self.mic_badge.setObjectName("BadgeWarn")
        top_bar.addWidget(self.mic_badge)

        self.conn_badge = QLabel("BRAIN: CHECKING")
        self.conn_badge.setObjectName("BadgeWarn")
        top_bar.addWidget(self.conn_badge)
        layout.addLayout(top_bar)

        # Middle HUD section: Left telemetry + Center Core + Right telemetry
        center_row = QHBoxLayout()
        center_row.setSpacing(14)

        left_card = self._build_telemetry_card(
            "SYS TELEMETRY",
            [
                ("MODE", "VOICE-FIRST"),
                ("WAKE WORD", "HEY NOVA"),
                ("LANGS", "EN / TAMIL"),
                ("SECURITY", "TOKEN AUTH"),
            ],
        )
        center_row.addWidget(left_card, stretch=1)

        core_col = QVBoxLayout()
        self.core_widget = JarvisCoreWidget(self)
        core_col.addWidget(self.core_widget, stretch=1)

        self.state_label = QLabel("STANDBY")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_label.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        self.state_label.setStyleSheet("color: #00E5FF; letter-spacing: 5px;")
        core_col.addWidget(self.state_label)
        center_row.addLayout(core_col, stretch=3)

        right_card = self._build_telemetry_card(
            "DEVICE MESH",
            [
                ("HOST", "WINDOWS 11"),
                ("MODEL", "QWEN3 4B"),
                ("STT", "WHISPER ONNX"),
                ("PHONE", "MOTO EDGE 70"),
            ],
        )
        center_row.addWidget(right_card, stretch=1)
        layout.addLayout(center_row, stretch=3)

        # Animated holographic equalizer
        self.waveform = WaveformWidget(self)
        layout.addWidget(self.waveform)

        # Glassmorphic dialogue readout
        hud_panel = QFrame(self)
        hud_panel.setObjectName("HudPanel")
        panel_layout = QVBoxLayout(hud_panel)
        panel_layout.setContentsMargins(16, 12, 16, 12)
        panel_layout.setSpacing(6)

        self.heard_label = QLabel("YOU  ▸  Say \"Hey NOVA\" or tap Speak to start.")
        self.heard_label.setWordWrap(True)
        self.heard_label.setStyleSheet("color: #93C5FD; font-size: 13px; font-weight: 500;")
        panel_layout.addWidget(self.heard_label)

        self.reply_label = QLabel("NOVA ▸  All systems online. Ready whenever you are.")
        self.reply_label.setWordWrap(True)
        self.reply_label.setStyleSheet("color: #F0F9FF; font-size: 15px; font-weight: 600;")
        panel_layout.addWidget(self.reply_label)

        self.confirm_row = QHBoxLayout()
        self.btn_approve = QPushButton("Approve Action")
        self.btn_approve.setStyleSheet("background-color: rgba(16,185,129,95); border-color: #10B981; color: #ECFDF5;")
        self.btn_reject = QPushButton("Cancel Action")
        self.btn_reject.setStyleSheet("background-color: rgba(244,63,94,95); border-color: #F43F5E; color: #FFF1F2;")
        self.btn_approve.clicked.connect(lambda: self.approval_decided.emit(True))
        self.btn_reject.clicked.connect(lambda: self.approval_decided.emit(False))
        self.confirm_row.addWidget(self.btn_approve)
        self.confirm_row.addWidget(self.btn_reject)
        self.confirm_container = QWidget(self)
        self.confirm_container.setLayout(self.confirm_row)
        self.confirm_container.setVisible(False)
        panel_layout.addWidget(self.confirm_container)

        layout.addWidget(hud_panel)

        # Minimal futuristic bottom controls
        controls = QHBoxLayout()
        controls.setSpacing(10)

        self.btn_listen = QPushButton("●  SPEAK TO NOVA")
        self.btn_listen.setObjectName("PrimaryMicBtn")
        self.btn_listen.clicked.connect(self.listen_requested.emit)
        controls.addWidget(self.btn_listen)

        self.btn_loop = QPushButton("Hands-Free")
        self.btn_loop.setCheckable(True)
        self.btn_loop.toggled.connect(self.voice_loop_toggled.emit)
        controls.addWidget(self.btn_loop)

        self.btn_wake = QPushButton('Wake "HEY NOVA"')
        self.btn_wake.setCheckable(True)
        self.btn_wake.toggled.connect(self.wake_word_toggled.emit)
        controls.addWidget(self.btn_wake)

        self.btn_stop = QPushButton("Mute / Stop")
        self.btn_stop.clicked.connect(self.stop_speech_requested.emit)
        controls.addWidget(self.btn_stop)

        controls.addStretch(1)

        self.lang_combo = QComboBox()
        self.lang_combo.addItems(["auto", "en", "ta"])
        self.lang_combo.setToolTip("Speech language")
        self.lang_combo.currentTextChanged.connect(self.language_changed.emit)
        lang_lbl = QLabel("LANG")
        lang_lbl.setStyleSheet("color: #64748B; font-size: 11px; font-weight: 700;")
        controls.addWidget(lang_lbl)
        controls.addWidget(self.lang_combo)

        self.voice_combo = QComboBox()
        self.voice_combo.addItems(["auto", "offline", "neural"])
        self.voice_combo.setToolTip("TTS voice mode")
        self.voice_combo.currentTextChanged.connect(self.voice_changed.emit)
        voice_lbl = QLabel("VOICE")
        voice_lbl.setStyleSheet("color: #64748B; font-size: 11px; font-weight: 700;")
        controls.addWidget(voice_lbl)
        controls.addWidget(self.voice_combo)

        layout.addLayout(controls)

    def _build_telemetry_card(self, heading: str, rows: List[tuple[str, str]]) -> QFrame:
        card = QFrame(self)
        card.setObjectName("SideTelemetry")
        card.setMaximumWidth(185)
        col = QVBoxLayout(card)
        col.setContentsMargins(12, 12, 12, 12)
        col.setSpacing(8)

        hdr = QLabel(heading)
        hdr.setStyleSheet("color: #00E5FF; font-size: 11px; font-weight: 800; letter-spacing: 2px;")
        col.addWidget(hdr)

        for k, v in rows:
            item = QLabel(f"<span style='color:#64748B;'>{k}</span><br><b style='color:#E0F2FE;'>{v}</b>")
            item.setStyleSheet("font-size: 11px;")
            col.addWidget(item)
        col.addStretch(1)
        return card

    def _on_tick(self) -> None:
        self.core_widget.advance(0.033)
        self.waveform.advance(0.033)

    def set_assistant_state(self, state: str, label_text: str) -> None:
        self.core_widget.set_state(state)
        self.waveform.set_state(state)
        color = STATE_COLORS.get(state, STATE_COLORS["idle"]).name()
        self.state_label.setText(label_text.upper())
        self.state_label.setStyleSheet(f"color: {color}; letter-spacing: 5px;")

    def set_audio_level(self, level: float) -> None:
        self.core_widget.set_level(level)
        self.waveform.push_level(level)

    def set_mic_status(self, ok: bool, detail: str) -> None:
        self.mic_badge.setText(f"MIC: {detail}")
        self.mic_badge.setObjectName("BadgeOk" if ok else "BadgeWarn")
        self.mic_badge.style().unpolish(self.mic_badge)
        self.mic_badge.style().polish(self.mic_badge)

    def set_connection_status(self, ok: bool, detail: str) -> None:
        self.conn_badge.setText(f"BRAIN: {detail}")
        self.conn_badge.setObjectName("BadgeOk" if ok else "BadgeWarn")
        self.conn_badge.style().unpolish(self.conn_badge)
        self.conn_badge.style().polish(self.conn_badge)

    def set_transcript(self, user_text: str, nova_reply: str) -> None:
        self.heard_label.setText(f"YOU  ▸  {user_text}")
        self.reply_label.setText(f"NOVA ▸  {nova_reply}")

    def show_confirmation(self, visible: bool) -> None:
        self.confirm_container.setVisible(visible)
