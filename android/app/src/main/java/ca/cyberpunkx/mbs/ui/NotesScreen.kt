package ca.cyberpunkx.mbs.ui

import android.app.Activity
import android.content.Intent
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/** Voice-dictated notes for the selected project (and optionally room). */
@Composable
fun NotesScreen(vm: AppViewModel) {
    var text by rememberSaveable { mutableStateOf("") }
    var editingId by rememberSaveable { mutableLongStateOf(0L) }

    val dictate = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        if (r.resultCode == Activity.RESULT_OK) {
            val said = r.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty()
            if (said.isNotBlank()) {
                text = if (text.isBlank()) said.replaceFirstChar { it.uppercase() } else "${text.trimEnd()} $said"
            }
        }
    }
    fun startDictation() {
        val i = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak your note")
        runCatching { dictate.launch(i) }.onFailure { vm.toast("No speech recognizer on this phone. Use the mic on the keyboard instead.") }
    }

    LaunchedEffect(vm.selection.projectId, vm.selection.roomId) { vm.loadNotes() }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SitePicker(vm)
        OutlinedTextField(
            value = text, onValueChange = { text = it },
            label = { Text(if (editingId > 0) "Editing note" else "New note") },
            modifier = Modifier.fillMaxWidth().heightIn(min = 160.dp),
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilledTonalButton(onClick = { startDictation() }) { Text("🎙 Dictate") }
            Button(onClick = { vm.saveNote(text, editingId); text = ""; editingId = 0 },
                enabled = text.isNotBlank() && vm.selection.projectId != 0L) { Text(if (editingId > 0) "Save changes" else "Save note") }
            if (editingId > 0 || text.isNotBlank()) TextButton(onClick = { text = ""; editingId = 0 }) { Text("Clear") }
        }
        Text("Tap 🎙 and talk; each tap adds to the note. Saved notes show up on the web app and in the client report.",
            style = MaterialTheme.typography.bodySmall)

        val roomNames = vm.selection.site(vm.tree)?.rooms?.associate { it.id to it.name }.orEmpty()
        vm.notes.forEach { n ->
            Card(Modifier.fillMaxWidth().clickable { text = n.optString("text"); editingId = n.optLong("id") }) {
                Column(Modifier.padding(12.dp)) {
                    val room = roomNames[n.optLong("room_id")] ?: "General"
                    Text("$room · ${n.optString("updated_at").take(16).replace('T', ' ')} · ${n.optString("source")}",
                        style = MaterialTheme.typography.labelSmall)
                    Text(n.optString("text"), style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
    }
}
