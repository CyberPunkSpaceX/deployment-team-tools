package ca.cyberpunkx.mbs.ui

import android.graphics.Bitmap
import android.graphics.Paint
import android.net.Uri
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin

/** One drawn thing, in screen (canvas) coordinates. */
private data class Mark(val tool: String, val color: Color, val pts: List<Offset>)

private val MARK_COLORS = listOf(Color(0xFFEF4444), Color(0xFFF59E0B), Color(0xFF22D3EE), Color.White)

/** Draw arrows/circles/boxes on a photo before it goes to the outbox ("this one, the one on fire"). */
@Composable
fun MarkupScreen(vm: AppViewModel) {
    val context = LocalContext.current
    val uri = vm.markupUri
    var bmp by remember { mutableStateOf<Bitmap?>(null) }
    val marks = remember { mutableStateListOf<Mark>() }
    var cur by remember { mutableStateOf<Mark?>(null) }
    var tool by remember { mutableStateOf("arrow") }
    var color by remember { mutableStateOf(MARK_COLORS[0]) }
    var view by remember { mutableStateOf(IntSize.Zero) }

    LaunchedEffect(uri) {
        bmp = uri?.let { u -> withContext(Dispatchers.IO) { runCatching { ImageUtil.decode(context, Uri.parse(u), 2400) }.getOrNull() } }
        if (uri != null && bmp == null) { vm.toast("Couldn't open that photo"); vm.finishMarkup(null) }
    }
    val b = bmp ?: run { Text("Loading photo…", Modifier.padding(16.dp)); return }

    fun save() {
        val out = b.copy(Bitmap.Config.ARGB_8888, true)
        val c = android.graphics.Canvas(out)
        val s = out.width.toFloat() / max(1, view.width)
        marks.forEach { m -> drawOnBitmap(c, m, s, out.width) }
        vm.finishMarkup(out)
    }

    Column(Modifier.fillMaxSize().padding(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("arrow" to "➜", "circle" to "◯", "box" to "▭", "pen" to "✎").forEach { (k, l) ->
                FilterChip(selected = tool == k, onClick = { tool = k }, label = { Text(l) })
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            MARK_COLORS.forEach { c ->
                Box(Modifier.size(30.dp).clip(CircleShape).background(c)
                    .border(if (c == color) 3.dp else 1.dp, if (c == color) MaterialTheme.colorScheme.primary else Color.DarkGray, CircleShape)
                    .clickable { color = c })
            }
            TextButton(onClick = { if (marks.isNotEmpty()) marks.removeAt(marks.lastIndex) }, enabled = marks.isNotEmpty()) { Text("↶ Undo") }
        }
        Box(Modifier.fillMaxWidth().aspectRatio(b.width.toFloat() / b.height).onSizeChanged { view = it }) {
            Image(b.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.FillBounds)
            Canvas(Modifier.fillMaxSize().pointerInput(tool, color) {
                detectDragGestures(
                    onDragStart = { cur = Mark(tool, color, listOf(it)) },
                    onDrag = { ch, _ ->
                        ch.consume()
                        cur = cur?.let { m -> if (m.tool == "pen") m.copy(pts = m.pts + ch.position) else m.copy(pts = listOf(m.pts[0], ch.position)) }
                    },
                    onDragEnd = { cur?.let { if (it.pts.size > 1) marks.add(it) }; cur = null },
                    onDragCancel = { cur = null },
                )
            }) {
                (marks + listOfNotNull(cur)).forEach { drawMark(it) }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { save() }, enabled = marks.isNotEmpty()) { Text("✓ Save + upload") }
            OutlinedButton(onClick = { vm.finishMarkup(b) }) { Text("Upload without marks") }
        }
        TextButton(onClick = { vm.finishMarkup(null) }) { Text("Discard photo") }
    }
}

private fun DrawScope.drawMark(m: Mark) {
    val w = max(6f, size.width / 160f)
    val st = Stroke(width = w, cap = StrokeCap.Round, join = StrokeJoin.Round)
    val a = m.pts.first(); val z = m.pts.last()
    when (m.tool) {
        "pen" -> drawPath(Path().apply { moveTo(a.x, a.y); m.pts.drop(1).forEach { lineTo(it.x, it.y) } }, m.color, style = st)
        "box" -> drawRect(m.color, Offset(minOf(a.x, z.x), minOf(a.y, z.y)), Size(kotlin.math.abs(z.x - a.x), kotlin.math.abs(z.y - a.y)), style = st)
        "circle" -> drawOval(m.color, Offset(minOf(a.x, z.x), minOf(a.y, z.y)), Size(kotlin.math.abs(z.x - a.x), kotlin.math.abs(z.y - a.y)), style = st)
        else -> {
            drawLine(m.color, a, z, w, StrokeCap.Round)
            val ang = atan2(z.y - a.y, z.x - a.x); val h = w * 4.5f
            drawPath(Path().apply {
                moveTo(z.x, z.y)
                lineTo(z.x - h * cos(ang - 0.45f), z.y - h * sin(ang - 0.45f))
                lineTo(z.x - h * cos(ang + 0.45f), z.y - h * sin(ang + 0.45f)); close()
            }, m.color)
        }
    }
}

/** Same shapes as drawMark, burned into the full-size bitmap (s = bitmap px per screen px). */
private fun drawOnBitmap(c: android.graphics.Canvas, m: Mark, s: Float, bmpWidth: Int) {
    val w = max(6f, bmpWidth / 160f)
    val p = Paint().apply {
        color = m.color.toArgb(); strokeWidth = w; style = Paint.Style.STROKE; isAntiAlias = true
        strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND
    }
    val pts = m.pts.map { Offset(it.x * s, it.y * s) }
    val a = pts.first(); val z = pts.last()
    val l = minOf(a.x, z.x); val t = minOf(a.y, z.y); val r = max(a.x, z.x); val bo = max(a.y, z.y)
    when (m.tool) {
        "pen" -> c.drawPath(android.graphics.Path().apply { moveTo(a.x, a.y); pts.drop(1).forEach { lineTo(it.x, it.y) } }, p)
        "box" -> c.drawRect(l, t, r, bo, p)
        "circle" -> c.drawOval(l, t, r, bo, p)
        else -> {
            c.drawLine(a.x, a.y, z.x, z.y, p)
            val ang = atan2(z.y - a.y, z.x - a.x); val h = w * 4.5f
            val head = android.graphics.Path().apply {
                moveTo(z.x, z.y)
                lineTo(z.x - h * cos(ang - 0.45f), z.y - h * sin(ang - 0.45f))
                lineTo(z.x - h * cos(ang + 0.45f), z.y - h * sin(ang + 0.45f)); close()
            }
            c.drawPath(head, Paint(p).apply { style = Paint.Style.FILL })
        }
    }
}
