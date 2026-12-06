package ca.cyberpunkx.mbs.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import ca.cyberpunkx.mbs.scan.Kind

val DEVICE_COLORS = listOf(
    Color(0xFF22D3EE), Color(0xFFF59E0B), Color(0xFFA78BFA), Color(0xFF34D399),
    Color(0xFFF43F5E), Color(0xFF60A5FA), Color(0xFFFBBF24), Color(0xFFE879F9),
)

@Composable
fun ReviewScreen(vm: AppViewModel) {
    // Re-check for duplicates when codes change (debounced: don't hammer the server per keystroke)
    val codes = vm.devices.joinToString("|") { it.serial + "/" + it.mac }
    androidx.compose.runtime.LaunchedEffect(codes) {
        kotlinx.coroutines.delay(700)
        vm.checkDuplicates()
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(12.dp)) {
        if (vm.photos.isNotEmpty()) {
            item {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    itemsIndexed(vm.photos) { pi, photo -> PhotoWithBoxes(vm, pi, photo) }
                }
                Text("Colored boxes = which device each barcode was grouped into.",
                    style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 6.dp))
            }
        }
        item {
            OutlinedTextField(
                value = vm.settings.location, onValueChange = { vm.saveSettings(vm.settings.copy(location = it)) },
                label = { Text("Location for this batch (e.g. Rack 4, Closet B)") }, singleLine = true,
                modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
            )
        }
        if (vm.selection.projectId != 0L) {
            item {
                Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    androidx.compose.material3.Switch(vm.attachScanToRoom, { vm.attachScanToRoom = it })
                    Text("  File under ${vm.selection.label(vm.tree)}", style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
        itemsIndexed(vm.devices) { i, d -> DeviceCard(vm, i, d) }
        item {
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { vm.screen = Screen.CAMERA }) { Text("＋ Scan more") }
                OutlinedButton(onClick = { vm.addBlank() }) { Text("＋ Blank") }
                TextButton(onClick = { vm.clearReview(); vm.screen = Screen.CAMERA }) { Text("Discard") }
            }
            Button(
                onClick = { vm.send() }, enabled = !vm.busy && vm.devices.isNotEmpty(),
                modifier = Modifier.fillMaxWidth().padding(vertical = 12.dp),
            ) { Text(if (vm.settings.configured) "Send ${vm.devices.size} device(s) + label photo" else "Save ${vm.devices.size} device(s) to outbox") }
        }
    }
}

@Composable
private fun PhotoWithBoxes(vm: AppViewModel, photoIndex: Int, photo: Photo) {
    val bmp = photo.bitmap
    val img = remember(bmp) { bmp.asImageBitmap() }
    Box(Modifier.padding(2.dp).fillMaxWidth(0.9f).aspectRatio(bmp.width.toFloat() / bmp.height)) {
        Image(img, null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
        Canvas(Modifier.fillMaxSize()) {
            val s = size.width / bmp.width
            vm.devices.forEachIndexed { di, d ->
                if (d.photoIndex != photoIndex) return@forEachIndexed
                val c = DEVICE_COLORS[di % DEVICE_COLORS.size]
                d.boxes.forEach { b ->
                    drawRect(c, Offset(b.left * s, b.top * s), Size(b.width * s, b.height * s), style = Stroke(5f))
                }
            }
        }
    }
}

@Composable
private fun DeviceCard(vm: AppViewModel, index: Int, d: EditableDevice) {
    val color = DEVICE_COLORS[index % DEVICE_COLORS.size]
    Card(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
        Column(Modifier.padding(12.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("■ Device ${index + 1}", color = color, style = MaterialTheme.typography.titleMedium)
                TextButton(onClick = { vm.remove(d) }) { Text("Remove") }
            }
            if (d.seenElsewhere.isNotBlank()) {
                Text("⚠ ${d.seenElsewhere}", color = Color(0xFFF59E0B), style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(bottom = 4.dp))
            }
            Field("Serial", d.serial) { d.serial = it }
            Field("MAC", d.mac) { d.mac = it }
            Field("Model", d.model) { d.model = it }
            Field("Part #", d.partNumber) { d.partNumber = it }
            Field("UPC/EAN", d.upc) { d.upc = it }
            Field("Notes", d.notes, mono = false) { d.notes = it }
            if (d.other.isNotEmpty()) {
                Text("Other codes (tap to use as…)", style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 6.dp))
                d.other.toList().forEach { code -> OtherChip(d, code) }
            }
        }
    }
}

@Composable
private fun OtherChip(d: EditableDevice, code: ca.cyberpunkx.mbs.scan.Code) {
    var open by remember { mutableStateOf(false) }
    Box {
        AssistChip(onClick = { open = true }, label = {
            Text("${code.kind.label}: ${code.value}", fontFamily = FontFamily.Monospace, maxLines = 1)
        })
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            listOf(Kind.SERIAL, Kind.MAC, Kind.MODEL, Kind.PART, Kind.UPC).forEach { k ->
                DropdownMenuItem(text = { Text("Use as ${k.label}") }, onClick = {
                    val v = if (k == Kind.MAC) ca.cyberpunkx.mbs.scan.Classifier.normalizeMac(code.value) ?: code.value else code.value
                    when (k) {
                        Kind.SERIAL -> d.serial = v
                        Kind.MAC -> d.mac = v
                        Kind.MODEL -> d.model = v
                        Kind.PART -> d.partNumber = v
                        Kind.UPC -> d.upc = v
                        else -> {}
                    }
                    d.other.remove(code)
                    open = false
                })
            }
            DropdownMenuItem(text = { Text("Delete") }, onClick = { d.other.remove(code); open = false })
        }
    }
}

@Composable
private fun Field(label: String, value: String, mono: Boolean = true, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value, onValueChange = onChange, label = { Text(label) }, singleLine = true,
        textStyle = if (mono) MaterialTheme.typography.bodyLarge.copy(fontFamily = FontFamily.Monospace) else MaterialTheme.typography.bodyLarge,
        modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp),
    )
}
