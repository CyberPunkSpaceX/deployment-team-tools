package ca.cyberpunkx.mbs.ui

import android.content.Intent
import android.net.Uri
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.TextButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import java.io.File

/** Before/after photos for the selected Client > Site > Project > Room. */
@Composable
fun PhotosScreen(vm: AppViewModel) {
    val context = LocalContext.current
    var pendingUri by rememberSaveable { mutableStateOf<String?>(null) }
    var keepShooting by rememberSaveable { mutableStateOf(true) }
    var relaunch by remember { mutableStateOf(0) }

    fun newShotUri(): Uri {
        val dir = File(context.cacheDir, "shots").apply { mkdirs() }
        val f = File(dir, "site-${System.currentTimeMillis()}.jpg")
        return FileProvider.getUriForFile(context, "${context.packageName}.files", f)
    }

    val takePicture = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        val u = pendingUri
        pendingUri = null
        if (ok && u != null) {
            if (vm.markupEveryShot) vm.startMarkup(u)   // markup screen uploads when done
            else {
                vm.addSiteUris(listOf(Uri.parse(u)))
                if (keepShooting) relaunch++
            }
        }
    }
    val pickMany = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(30)) { uris ->
        if (uris.isNotEmpty()) vm.addSiteUris(uris)
    }
    val dictate = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        val said = r.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty()
        if (said.isNotBlank()) vm.photoNote = listOf(vm.photoNote.trim(), said).filter { it.isNotBlank() }.joinToString(" ")
    }
    fun speak() {
        val i = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PROMPT, "Say the note for this photo")
        runCatching { dictate.launch(i) }.onFailure { vm.toast("No speech recognizer on this phone. Use the mic on the keyboard instead.") }
    }
    fun shoot() {
        val u = newShotUri()
        pendingUri = u.toString()
        takePicture.launch(u)
    }
    LaunchedEffect(relaunch) { if (relaunch > 0) shoot() }
    LaunchedEffect(Unit) { vm.refreshTree() }

    val s = vm.selection
    val ready = s.projectId != 0L
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SitePicker(vm)

        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("before" to "Before", "after" to "After", "during" to "During").forEach { (k, label) ->
                FilterChip(selected = vm.phase == k, onClick = { vm.phase = k }, label = { Text(label) })
            }
        }

        if (ready) {
            val rid = s.roomId
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Text(s.label(vm.tree), style = MaterialTheme.typography.titleSmall)
                    Text("On server: ${vm.photoCounts["$rid:before"] ?: 0} before · ${vm.photoCounts["$rid:after"] ?: 0} after · ${vm.photoCounts["$rid:during"] ?: 0} during",
                        style = MaterialTheme.typography.bodySmall)
                    if (vm.lastUploaded.isNotBlank()) Text("Last upload: ${vm.lastUploaded}", style = MaterialTheme.typography.bodySmall)
                }
            }
        }

        OutlinedTextField(
            value = vm.photoNote, onValueChange = { vm.photoNote = it.take(2000) },
            label = { Text("📌 Note for the next photo (optional)") },
            placeholder = { Text("e.g. Rack is full, no room for the new switch") },
            modifier = Modifier.fillMaxWidth(), minLines = 2, maxLines = 4,
        )
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { speak() }) { Text("🎤 Dictate") }
            if (vm.photoNote.isNotBlank()) TextButton(onClick = { vm.photoNote = "" }) { Text("Clear") }
            Text(" It sticks to the next photo, then clears. Shows on the client report.", style = MaterialTheme.typography.bodySmall)
        }

        Button(onClick = { shoot() }, enabled = ready && !vm.busy, modifier = Modifier.fillMaxWidth().height(64.dp)) {
            Text("📷 Take ${vm.phase.replaceFirstChar { it.uppercase() }} photo", style = MaterialTheme.typography.titleMedium)
        }
        FilledTonalButton(onClick = { pickMany.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
            enabled = ready && !vm.busy, modifier = Modifier.fillMaxWidth()) { Text("🖼 Add from gallery") }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Switch(vm.markupEveryShot, { vm.markupEveryShot = it })
            Text("  ✏ Draw arrows/circles on each shot before upload", style = MaterialTheme.typography.bodyMedium)
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Switch(keepShooting, { keepShooting = it })
            Text("  Reopen the camera after each shot", style = MaterialTheme.typography.bodyMedium)
        }
        Text("Photos upload by themselves and get named like \"Client - Site - Project - Room - Before - 001.jpg\" " +
            "in matching folders on the server. No signal? They wait in the Outbox.",
            style = MaterialTheme.typography.bodySmall)
    }
}
