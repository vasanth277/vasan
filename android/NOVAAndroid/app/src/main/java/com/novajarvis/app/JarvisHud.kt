package com.novajarvis.app

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Checklist
import androidx.compose.material.icons.filled.FlashlightOn
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.LockOpen
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin

private val DeepVioletBg = Color(0xFF05020E)
private val MidVioletBg = Color(0xFF140933)
private val GlowVioletBg = Color(0xFF241056)
private val LavenderMain = Color(0xFFC084FC)
private val LavenderBright = Color(0xFFE9D5FF)
private val OrchidGlow = Color(0xFFE879F9)

enum class AssistantUiState(val label: String, val accent: Color) {
    IDLE("STANDBY • VASAN READY", Color(0xFFC084FC)),
    LISTENING("LISTENING...", Color(0xFFE879F9)),
    THINKING("PROCESSING...", Color(0xFFA78BFA)),
    SPEAKING("SPEAKING...", Color(0xFFD8B4FE)),
    APPROVAL("CONFIRMATION REQUIRED", Color(0xFFFBBF24)),
    ERROR("ATTENTION", Color(0xFFFB7185)),
}

@Composable
fun VasanCoreCanvas(
    uiState: AssistantUiState,
    audioLevel: Float,
    modifier: Modifier = Modifier,
) {
    val transition = rememberInfiniteTransition(label = "vasan_core")
    val angle by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = when (uiState) {
                    AssistantUiState.THINKING -> 1600
                    AssistantUiState.LISTENING, AssistantUiState.SPEAKING -> 2800
                    else -> 6400
                },
                easing = LinearEasing,
            ),
            repeatMode = RepeatMode.Restart,
        ),
        label = "ring_angle",
    )
    val pulse by transition.animateFloat(
        initialValue = 0.90f,
        targetValue = 1.08f,
        animationSpec = infiniteRepeatable(
            animation = tween(1100),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "pulse",
    )

    Canvas(modifier = modifier) {
        val cx = size.width / 2f
        val cy = size.height / 2f
        val baseR = size.minDimension * 0.36f
        val boost = audioLevel * 26f

        // Subtle holographic HUD grid & corner brackets
        val gridColor = LavenderMain.copy(alpha = 0.08f)
        val stepPx = 42f
        var gx = cx % stepPx
        while (gx < size.width) {
            drawLine(gridColor, Offset(gx, 0f), Offset(gx, size.height), strokeWidth = 1f)
            gx += stepPx
        }
        var gy = cy % stepPx
        while (gy < size.height) {
            drawLine(gridColor, Offset(0f, gy), Offset(size.width, gy), strokeWidth = 1f)
            gy += stepPx
        }

        // Radar concentric guide rings + crosshairs
        for (mult in listOf(0.74f, 1.06f, 1.34f, 1.48f)) {
            drawCircle(
                color = uiState.accent.copy(alpha = 0.14f),
                radius = baseR * mult,
                center = Offset(cx, cy),
                style = Stroke(width = 1.4f),
            )
        }
        drawLine(
            uiState.accent.copy(alpha = 0.12f),
            Offset(cx - baseR * 1.52f, cy),
            Offset(cx + baseR * 1.52f, cy),
            strokeWidth = 1.2f,
        )
        drawLine(
            uiState.accent.copy(alpha = 0.12f),
            Offset(cx, cy - baseR * 1.52f),
            Offset(cx, cy + baseR * 1.52f),
            strokeWidth = 1.2f,
        )

        // Volumetric lavender plasma nebula
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(
                    uiState.accent.copy(alpha = 0.48f),
                    Color(0xFF7C3AED).copy(alpha = 0.18f),
                    Color.Transparent,
                ),
                center = Offset(cx, cy),
                radius = baseR * 1.68f + boost,
            ),
            radius = baseR * 1.68f + boost,
            center = Offset(cx, cy),
        )

        // 60-tick precision telemetry dial + 64-bar radial spectrum
        val tickR = baseR * 1.22f
        val specR = baseR * 0.96f + boost * 0.25f
        for (i in 0 until 60) {
            val rad = ((i * 6f) + angle * 0.22f) * (PI / 180.0)
            val cosA = cos(rad).toFloat()
            val sinA = sin(rad).toFloat()
            val major = i % 5 == 0
            val tickLen = if (major) 15f else 7f
            drawLine(
                color = LavenderBright.copy(alpha = if (major) 0.78f else 0.30f),
                start = Offset(cx + cosA * tickR, cy + sinA * tickR),
                end = Offset(cx + cosA * (tickR + tickLen), cy + sinA * (tickR + tickLen)),
                strokeWidth = if (major) 3f else 1.5f,
                cap = StrokeCap.Round,
            )

            val wave = 0.5f + 0.5f * abs(sin((angle * 0.09f) + i * 0.42f))
            val amp = when (uiState) {
                AssistantUiState.LISTENING, AssistantUiState.SPEAKING -> 10f + (20f + 42f * audioLevel) * wave
                AssistantUiState.THINKING -> 14f + 26f * wave
                else -> 6f + 10f * wave
            }
            drawLine(
                color = uiState.accent.copy(alpha = 0.85f),
                start = Offset(cx + cosA * specR, cy + sinA * specR),
                end = Offset(cx + cosA * (specR + amp), cy + sinA * (specR + amp)),
                strokeWidth = 3.2f,
                cap = StrokeCap.Round,
            )
        }

        // Counter-rotating segmented lavender arcs
        val outerR = baseR * 0.88f + boost * 0.20f
        for (i in 0 until 4) {
            drawArc(
                color = uiState.accent.copy(alpha = 0.90f),
                startAngle = angle + i * 90f,
                sweepAngle = 58f,
                useCenter = false,
                topLeft = Offset(cx - outerR, cy - outerR),
                size = Size(outerR * 2, outerR * 2),
                style = Stroke(width = 6.5f, cap = StrokeCap.Round),
            )
        }

        val midR = baseR * 0.74f + boost * 0.14f
        for (i in 0 until 3) {
            drawArc(
                color = OrchidGlow.copy(alpha = 0.82f),
                startAngle = -angle * 1.5f + i * 120f,
                sweepAngle = 74f,
                useCenter = false,
                topLeft = Offset(cx - midR, cy - midR),
                size = Size(midR * 2, midR * 2),
                style = Stroke(width = 4.5f, cap = StrokeCap.Round),
            )
        }

        // Interlocking rotating hexagon + inverted triangle energy lattice
        val hexR = baseR * 0.59f
        val hexPath = Path()
        for (i in 0 until 6) {
            val rad = ((i * 60f) + angle * 0.55f) * (PI / 180.0)
            val px = cx + cos(rad).toFloat() * hexR
            val py = cy + sin(rad).toFloat() * hexR
            if (i == 0) hexPath.moveTo(px, py) else hexPath.lineTo(px, py)
        }
        hexPath.close()
        drawPath(hexPath, color = LavenderBright.copy(alpha = 0.65f), style = Stroke(width = 2.4f))

        val triR = baseR * 0.54f
        val triPath = Path()
        for (i in 0 until 3) {
            val rad = ((i * 120f) - angle * 0.85f) * (PI / 180.0)
            val px = cx + cos(rad).toFloat() * triR
            val py = cy + sin(rad).toFloat() * triR
            if (i == 0) triPath.moveTo(px, py) else triPath.lineTo(px, py)
        }
        triPath.close()
        drawPath(triPath, color = OrchidGlow.copy(alpha = 0.55f), style = Stroke(width = 2f))

        // Orbiting lavender plasma nodes
        val nodeR = baseR * 1.10f
        for (i in 0 until 3) {
            val rad = ((i * 120f) + angle * 1.8f) * (PI / 180.0)
            val nx = cx + cos(rad).toFloat() * nodeR
            val ny = cy + sin(rad).toFloat() * nodeR
            drawCircle(color = Color(0xFFFAF5FF), radius = 5f, center = Offset(nx, ny))
        }

        // Glowing iridescent lavender-white core sphere
        val coreR = baseR * 0.41f * pulse + boost * 0.36f
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(Color(0xFFFAF5FF), uiState.accent, Color(0xFF6D28D9)),
                center = Offset(cx, cy),
                radius = coreR,
            ),
            radius = coreR,
            center = Offset(cx, cy),
        )
        drawCircle(
            color = LavenderBright.copy(alpha = 0.90f),
            radius = coreR,
            center = Offset(cx, cy),
            style = Stroke(width = 2.5f),
        )
    }
}

@Composable
fun WaveformCanvas(
    uiState: AssistantUiState,
    audioLevel: Float,
    modifier: Modifier = Modifier,
) {
    val transition = rememberInfiniteTransition(label = "wave")
    val phase by transition.animateFloat(
        initialValue = 0f,
        targetValue = (2f * PI).toFloat(),
        animationSpec = infiniteRepeatable(tween(950, easing = LinearEasing), RepeatMode.Restart),
        label = "wave_phase",
    )

    Canvas(modifier = modifier) {
        val bars = 38
        val step = size.width / bars
        val barW = step * 0.46f
        val midY = size.height / 2f

        drawLine(
            color = uiState.accent.copy(alpha = 0.28f),
            start = Offset(0f, midY),
            end = Offset(size.width, midY),
            strokeWidth = 1.5f,
        )

        val topPath = Path()
        for (i in 0 until bars) {
            val centerDist = abs((i / (bars - 1f)) - 0.5f) * 2f
            val taper = 1f - 0.42f * centerDist
            val env = when (uiState) {
                AssistantUiState.LISTENING, AssistantUiState.SPEAKING -> (0.28f + audioLevel * 0.72f)
                AssistantUiState.THINKING -> 0.50f
                else -> 0.18f
            }
            val wave = 0.55f + 0.45f * abs(sin(phase + i * 0.42f))
            val barH = (size.height * 0.86f * env * wave * taper).coerceAtLeast(6f)
            val x = i * step + (step - barW) / 2f
            val topY = midY - barH / 2f
            drawRoundRect(
                brush = Brush.verticalGradient(
                    colors = listOf(LavenderBright, uiState.accent, LavenderBright),
                    startY = topY,
                    endY = topY + barH,
                ),
                topLeft = Offset(x, topY),
                size = Size(barW, barH),
                cornerRadius = CornerRadius(barW / 2f, barW / 2f),
            )
            if (i == 0) topPath.moveTo(x + barW / 2f, topY) else topPath.lineTo(x + barW / 2f, topY)
        }
        drawPath(topPath, color = LavenderBright.copy(alpha = 0.50f), style = Stroke(width = 1.6f))
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun VasanHudScreen(
    uiState: AssistantUiState,
    audioLevel: Float,
    micGranted: Boolean,
    voiceEnrolled: Boolean,
    voiceLockEnabled: Boolean,
    enrollmentStep: Int,
    enrollmentStatus: String,
    flashlightOn: Boolean,
    wakeModeEnabled: Boolean,
    selectedLanguage: String,
    heardText: String,
    replyText: String,
    latencyMs: Long?,
    pendingConfirmationText: String?,
    historyItems: List<HistoryItem>,
    tasks: List<VasanTask>,
    savedFacts: Map<String, String>,
    onSpeakClick: () -> Unit,
    onStopClick: () -> Unit,
    onToggleFlashlight: () -> Unit,
    onToggleWakeMode: () -> Unit,
    onToggleVoiceLock: () -> Unit,
    onStartEnrollment: () -> Unit,
    onTestVoiceMatch: () -> Unit,
    onTestSpeakerTts: () -> Unit,
    onClearVoiceprint: () -> Unit,
    onCameraAsk: () -> Unit,
    onLanguageChange: (String) -> Unit,
    onRefreshDrawerData: () -> Unit,
    onClearHistory: () -> Unit,
    onCompleteTask: (Long) -> Unit,
    onConfirmAction: (Boolean) -> Unit,
    onSubmitTextCommand: (String) -> Unit,
) {
    var showHistory by remember { mutableStateOf(false) }
    var showMemoryTasks by remember { mutableStateOf(false) }
    var showVoiceLockDialog by remember { mutableStateOf(false) }
    var quickInput by remember { mutableStateOf("") }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(
                Brush.radialGradient(
                    colors = listOf(GlowVioletBg, MidVioletBg, DeepVioletBg),
                )
            )
            .padding(horizontal = 16.dp, vertical = 18.dp),
    ) {
        Column(
            modifier = Modifier.fillMaxSize(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            // Top Futuristic Lavender HUD Bar
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column {
                    Text(
                        text = "V.A.S.A.N // CORE",
                        color = LavenderBright,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.ExtraBold,
                        letterSpacing = 2.8.sp,
                    )
                    Text(
                        text = "ON-DEVICE NEURAL VOICE • ZERO SERVER",
                        color = Color(0xFFA78BFA),
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 1.4.sp,
                    )
                }
                Spacer(Modifier.weight(1f))
                StatusPill(text = if (micGranted) "MIC" else "NO MIC", ok = micGranted)
                Spacer(Modifier.width(6.dp))
                StatusPill(text = if (voiceLockEnabled) "MY VOICE" else "OPEN", ok = voiceLockEnabled)
                IconButton(onClick = { showVoiceLockDialog = true }) {
                    Icon(
                        if (voiceLockEnabled) Icons.Default.Lock else Icons.Default.LockOpen,
                        contentDescription = "Voice Lock",
                        tint = if (voiceLockEnabled) Color(0xFFE879F9) else LavenderBright,
                    )
                }
                IconButton(onClick = {
                    onRefreshDrawerData()
                    showMemoryTasks = true
                }) {
                    Icon(Icons.Default.Checklist, contentDescription = "Tasks & Memory", tint = LavenderBright)
                }
                IconButton(onClick = {
                    onRefreshDrawerData()
                    showHistory = true
                }) {
                    Icon(Icons.Default.History, contentDescription = "History", tint = LavenderBright)
                }
            }

            Spacer(Modifier.height(4.dp))

            // 7-Layer Lavender Holographic Core
            VasanCoreCanvas(
                uiState = uiState,
                audioLevel = audioLevel,
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f),
            )

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = uiState.label,
                    color = uiState.accent,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 3.5.sp,
                )
                if (latencyMs != null) {
                    Surface(
                        shape = RoundedCornerShape(8.dp),
                        color = Color(0x33C084FC),
                        border = BorderStroke(1.dp, Color(0x77C084FC)),
                    ) {
                        Text(
                            text = "${latencyMs}ms",
                            color = LavenderBright,
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                        )
                    }
                }
            }

            Spacer(Modifier.height(6.dp))

            WaveformCanvas(
                uiState = uiState,
                audioLevel = audioLevel,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(60.dp),
            )

            Spacer(Modifier.height(10.dp))

            // Glassmorphic Lavender Dialogue HUD Card
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(18.dp),
                color = Color(0xCC12082B),
                border = BorderStroke(1.2.dp, Color(0x99C084FC)),
            ) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text(
                        text = "YOU   ▸  $heardText",
                        color = Color(0xFFD8B4FE),
                        fontSize = 13.sp,
                    )
                    Spacer(Modifier.height(6.dp))
                    Text(
                        text = "VASAN ▸  $replyText",
                        color = Color(0xFFFAF5FF),
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    if (pendingConfirmationText != null) {
                        Spacer(Modifier.height(10.dp))
                        Text(
                            text = pendingConfirmationText,
                            color = Color(0xFFFCD34D),
                            fontSize = 13.sp,
                        )
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Button(
                                onClick = { onConfirmAction(true) },
                                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF9333EA)),
                            ) {
                                Text("Confirm", color = Color.White)
                            }
                            OutlinedButton(
                                onClick = { onConfirmAction(false) },
                                border = BorderStroke(1.dp, Color(0xFFFB7185)),
                            ) {
                                Text("Cancel", color = Color(0xFFFDA4AF))
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(8.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedTextField(
                    value = quickInput,
                    onValueChange = { quickInput = it },
                    placeholder = {
                        Text("Type command (e.g. open whatsapp)...", color = Color(0x99C4B5FD), fontSize = 13.sp)
                    },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(
                        onSend = {
                            val cmd = quickInput.trim()
                            if (cmd.isNotEmpty()) {
                                quickInput = ""
                                onSubmitTextCommand(cmd)
                            }
                        }
                    ),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = Color(0xFFFAF5FF),
                        unfocusedTextColor = Color(0xFFFAF5FF),
                        focusedBorderColor = LavenderMain,
                        unfocusedBorderColor = Color(0x66C084FC),
                        focusedContainerColor = Color(0x9912082B),
                        unfocusedContainerColor = Color(0x9912082B),
                    ),
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.weight(1f),
                )
                IconButton(
                    onClick = {
                        val cmd = quickInput.trim()
                        if (cmd.isNotEmpty()) {
                            quickInput = ""
                            onSubmitTextCommand(cmd)
                        }
                    },
                    modifier = Modifier
                        .size(46.dp)
                        .background(Color(0xFF7C3AED), RoundedCornerShape(12.dp)),
                ) {
                    Icon(Icons.AutoMirrored.Filled.Send, contentDescription = "Send", tint = Color.White)
                }
            }

            Spacer(Modifier.height(8.dp))

            // Language + Fast Wake "HEY VASAN" Chips
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                listOf("auto" to "AUTO", "en" to "EN", "ta" to "தமிழ்").forEach { (code, label) ->
                    FilterChip(
                        selected = selectedLanguage == code,
                        onClick = { onLanguageChange(code) },
                        label = { Text(label) },
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = Color(0xFF7C3AED),
                            selectedLabelColor = Color.White,
                            labelColor = LavenderBright,
                        ),
                    )
                }
                FilterChip(
                    selected = wakeModeEnabled,
                    onClick = onToggleWakeMode,
                    label = { Text("HEY VASAN") },
                    colors = FilterChipDefaults.filterChipColors(
                        selectedContainerColor = Color(0xFFC026D3),
                        selectedLabelColor = Color.White,
                        labelColor = Color(0xFFF0ABFC),
                    ),
                )
            }

            Spacer(Modifier.height(10.dp))

            // Futuristic Lavender Control Dock
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onToggleFlashlight) {
                    Icon(
                        Icons.Default.FlashlightOn,
                        contentDescription = "Flashlight",
                        tint = if (flashlightOn) Color(0xFFFDE047) else LavenderBright,
                    )
                }

                Button(
                    onClick = onSpeakClick,
                    shape = CircleShape,
                    modifier = Modifier.size(74.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = LavenderMain),
                ) {
                    Icon(Icons.Default.Mic, contentDescription = "Speak", tint = DeepVioletBg)
                }

                IconButton(onClick = onCameraAsk) {
                    Icon(Icons.Default.CameraAlt, contentDescription = "Camera Scan", tint = LavenderBright)
                }

                IconButton(onClick = onStopClick) {
                    Icon(Icons.Default.Stop, contentDescription = "Stop", tint = Color(0xFFFB7185))
                }
            }
        }
    }

    if (showHistory) {
        ModalBottomSheet(
            onDismissRequest = { showHistory = false },
            containerColor = MidVioletBg,
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "VASAN Conversation History",
                        color = LavenderBright,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = onClearHistory) {
                        Text("Clear", color = Color(0xFFFB7185))
                    }
                }
                Spacer(Modifier.height(8.dp))
                if (historyItems.isEmpty()) {
                    Text("No messages saved yet. Say 'Hey Vasan' to start!", color = Color(0xFFC4B5FD))
                } else {
                    LazyColumn(modifier = Modifier.height(340.dp)) {
                        items(historyItems) { item ->
                            Text(
                                text = "${item.role.uppercase()}: ${item.content}",
                                color = if (item.role == "user") LavenderMain else Color(0xFFFAF5FF),
                                fontSize = 13.sp,
                                modifier = Modifier.padding(vertical = 4.dp),
                            )
                        }
                    }
                }
            }
        }
    }

    if (showMemoryTasks) {
        ModalBottomSheet(
            onDismissRequest = { showMemoryTasks = false },
            containerColor = MidVioletBg,
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text(
                    "On-Device Tasks & Memory",
                    color = LavenderBright,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(10.dp))
                if (savedFacts.isNotEmpty()) {
                    Text("Saved Facts:", color = OrchidGlow, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                    savedFacts.forEach { (k, v) ->
                        Text("• $k: $v", color = Color(0xFFFAF5FF), fontSize = 13.sp)
                    }
                    Spacer(Modifier.height(10.dp))
                }
                Text("Tasks:", color = OrchidGlow, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                if (tasks.isEmpty()) {
                    Text("No tasks yet. Say 'Remind me to ...'", color = Color(0xFFC4B5FD), fontSize = 13.sp)
                } else {
                    LazyColumn(modifier = Modifier.height(260.dp)) {
                        items(tasks) { t ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = "#${t.id} [${t.status}] ${t.title}",
                                    color = if (t.status == "completed") Color(0xFF9CA3AF) else Color(0xFFFAF5FF),
                                    fontSize = 13.sp,
                                    modifier = Modifier.weight(1f),
                                )
                                if (t.status != "completed") {
                                    TextButton(onClick = { onCompleteTask(t.id) }) {
                                        Text("Done", color = LavenderMain)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    if (showVoiceLockDialog) {
        AlertDialog(
            onDismissRequest = { showVoiceLockDialog = false },
            containerColor = MidVioletBg,
            title = {
                Text(
                    "Owner Voiceprint Lock",
                    color = LavenderBright,
                    fontWeight = FontWeight.Bold,
                )
            },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        text = if (voiceEnrolled) {
                            "Voiceprint: ENROLLED (Lock is ${if (voiceLockEnabled) "ON — responds to your voice only" else "OFF"})."
                        } else {
                            "Not enrolled yet. Record 3 quick samples of your voice ('Hey Vasan') so VASAN responds ONLY to your voice."
                        },
                        color = Color(0xFFFAF5FF),
                        fontSize = 13.sp,
                    )
                    if (enrollmentStep > 0) {
                        Text(
                            text = "Recording sample $enrollmentStep of 3 — speak clearly...",
                            color = OrchidGlow,
                            fontWeight = FontWeight.Bold,
                            fontSize = 13.sp,
                        )
                    }
                    if (enrollmentStatus.isNotBlank()) {
                        Text(text = enrollmentStatus, color = LavenderMain, fontSize = 13.sp)
                    }
                    Button(
                        onClick = onStartEnrollment,
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF9333EA)),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(if (voiceEnrolled) "Re-enroll My Voice (3 samples)" else "Enroll My Voice (3 samples)")
                    }
                    if (voiceEnrolled) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(
                                onClick = onToggleVoiceLock,
                                border = BorderStroke(1.dp, LavenderMain),
                                modifier = Modifier.weight(1f),
                            ) {
                                Text(if (voiceLockEnabled) "Lock: ON" else "Lock: OFF", color = LavenderBright)
                            }
                            OutlinedButton(
                                onClick = onTestVoiceMatch,
                                border = BorderStroke(1.dp, OrchidGlow),
                                modifier = Modifier.weight(1f),
                            ) {
                                Text("Test Match", color = OrchidGlow)
                            }
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(
                            onClick = onTestSpeakerTts,
                            border = BorderStroke(1.dp, LavenderMain),
                            modifier = Modifier.weight(1f),
                        ) {
                            Text("Test Voice Out", color = LavenderBright)
                        }
                        if (voiceEnrolled) {
                            TextButton(onClick = onClearVoiceprint) {
                                Text("Reset", color = Color(0xFFFB7185))
                            }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { showVoiceLockDialog = false }) {
                    Text("Close", color = LavenderBright)
                }
            },
        )
    }
}

@Composable
private fun StatusPill(text: String, ok: Boolean) {
    Surface(
        shape = RoundedCornerShape(10.dp),
        color = if (ok) Color(0x33A855F7) else Color(0x33FB7185),
        border = BorderStroke(1.dp, if (ok) LavenderMain else Color(0xFFFB7185)),
    ) {
        Text(
            text = text,
            color = if (ok) LavenderBright else Color(0xFFFDA4AF),
            fontSize = 10.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
        )
    }
}
