package ca.cyberpunkx.mbs.ui

import kotlinx.coroutines.delay
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.remember
import androidx.compose.material3.AlertDialog
import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.foundation.layout.Box
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.File
import java.time.LocalDate

/** Per-project checklist: tick things off, or finish them with a proof photo. Project notes live one tab over. */
@Composable
fun TasksScreen(vm: AppViewModel) {
    val context = LocalContext.current
    var title by rememberSaveable { mutableStateOf("") }
    var proofTaskId by rememberSaveable { mutableLongStateOf(0L) }
    var proofUri by rememberSaveable { mutableStateOf<String?>(null) }
    var tplMenu by rememberSaveable { mutableStateOf(false) }

    val dictate = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        if (r.resultCode == Activity.RESULT_OK) {
            val said = r.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty()
            if (said.isNotBlank()) title = if (title.isBlank()) said.replaceFirstChar { it.uppercase() } else "${title.trimEnd()} $said"
        }
    }
    val takeProof = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        val u = proofUri
        val t = vm.tasks.firstOrNull { it.optLong("id") == proofTaskId }
        proofUri = null; proofTaskId = 0
        if (ok && u != null && t != null) vm.finishTaskWithPhoto(t, Uri.parse(u))
    }
    fun shootProof(t: JSONObject) {
        val dir = File(context.cacheDir, "shots").apply { mkdirs() }
        val f = File(dir, "proof-${System.currentTimeMillis()}.jpg")
        val u = FileProvider.getUriForFile(context, "${context.packageName}.files", f)
        proofTaskId = t.optLong("id"); proofUri = u.toString()
        takeProof.launch(u)
    }

    LaunchedEffect(vm.selection.projectId) { vm.loadTasks(); vm.loadTime() }
    val ready = vm.selection.projectId != 0L
    val roomNames = vm.selection.site(vm.tree)?.rooms?.associate { it.id to it.name }.orEmpty()
    val today = LocalDate.now().toString()

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SitePicker(vm)
        TimeCard(vm)
        if (ready) OutlinedButton(onClick = { vm.screen = Screen.SIGN }, modifier = Modifier.fillMaxWidth()) { Text("✍ Client sign-off") }
        OutlinedTextField(value = title, onValueChange = { title = it.take(300) }, singleLine = true,
            label = { Text("New task" + (vm.selection.room(vm.tree)?.let { " in ${it.name}" } ?: "")) },
            placeholder = { Text("e.g. Mount AP in Room 101") }, modifier = Modifier.fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = {
                val i = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                    .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    .putExtra(RecognizerIntent.EXTRA_PROMPT, "Say the task")
                runCatching { dictate.launch(i) }.onFailure { vm.toast("No speech recognizer. Use the keyboard mic.") }
            }) { Text("🎤 Dictate") }
            Button(onClick = { vm.addTask(title); title = "" }, enabled = ready && title.isNotBlank()) { Text("＋ Add task") }
            TextButton(onClick = { vm.loadTasks() }, enabled = ready) { Text("↻") }
        }
        if (ready && vm.templates.isNotEmpty()) Box {
            OutlinedButton(onClick = { tplMenu = true }) {
                Text("📋 Add from template" + (vm.selection.room(vm.tree)?.let { " for ${it.name}" } ?: " (whole project)"))
            }
            DropdownMenu(expanded = tplMenu, onDismissRequest = { tplMenu = false }) {
                vm.templates.forEach { t ->
                    DropdownMenuItem(text = { Text("${t.optString("name")} (${t.optJSONArray("tasks")?.length() ?: 0})") },
                        onClick = { tplMenu = false; vm.applyTemplate(t) })
                }
            }
        }
        vm.tasksError?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        if (!ready) Text("Pick a client, site and project to see its tasks.", style = MaterialTheme.typography.bodyMedium)

        val (done, open) = vm.tasks.partition { it.optInt("done") == 1 }
        if (ready) Text("To do (${open.size})", style = MaterialTheme.typography.titleSmall)
        if (ready && open.isEmpty()) Text("Nothing open. Either you're done or someone forgot to write it down.", style = MaterialTheme.typography.bodySmall)
        open.forEach { TaskCard(it, roomNames, today, vm, ::shootProof) }
        if (done.isNotEmpty()) Text("Done (${done.size})", style = MaterialTheme.typography.titleSmall)
        done.forEach { TaskCard(it, roomNames, today, vm, ::shootProof) }
        Text("Ticked and open tasks both show in the client report. \"📷 Done + photo\" attaches proof; it waits in the Outbox if there's no signal.",
            style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
private fun TaskCard(t: JSONObject, rooms: Map<Long, String>, today: String, vm: AppViewModel, proof: (JSONObject) -> Unit) {
    val done = t.optInt("done") == 1
    val due = t.optString("due_date")
    val late = !done && due.isNotBlank() && due < today
    Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(
        containerColor = if (done) MaterialTheme.colorScheme.surfaceVariant.copy(alpha = .5f) else MaterialTheme.colorScheme.surfaceVariant)) {
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Checkbox(checked = done, onCheckedChange = { vm.setTaskDone(t.optLong("id"), it) })
            Column(Modifier.weight(1f)) {
                Text(t.optString("title"), style = MaterialTheme.typography.bodyLarge,
                    textDecoration = if (done) TextDecoration.LineThrough else null)
                if (t.optString("details").isNotBlank()) Text(t.optString("details"), style = MaterialTheme.typography.bodySmall)
                val meta = listOfNotNull(
                    rooms[t.optLong("room_id")]?.let { "📍 $it" },
                    t.optString("assignee").takeIf { it.isNotBlank() }?.let { "👤 $it" },
                    due.takeIf { it.isNotBlank() && !done }?.let { "📅 $it" + if (late) " (late)" else "" },
                    if (t.optLong("photo_id") > 0) "📷 proof" else null,
                    if (t.optBoolean("pending_proof")) "⏳ proof uploading" else null,
                    if (t.optBoolean("pending")) "⏳ saved on phone" else null,
                ).joinToString(" · ")
                if (meta.isNotBlank()) Text(meta, style = MaterialTheme.typography.labelSmall,
                    color = if (late) Color(0xFFF87171) else MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (!done) TextButton(onClick = { proof(t) }) { Text("📷 Done\n+ photo") }
        }
    }
}


/** Start/stop for on-site and travel time. One timer per person; starting another stops the first. */
@Composable
private fun TimeCard(vm: AppViewModel) {
    var askKm by remember { mutableStateOf(false) }
    var askOdo by remember { mutableStateOf<String?>(null) }   // kind waiting for an odometer answer
    var km by remember { mutableStateOf("") }
    var odo by remember { mutableStateOf("") }
    var nowMs by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(vm.timer) { while (vm.timer != null) { nowMs = System.currentTimeMillis(); delay(15_000) } }

    val t = vm.timer
    val pid = vm.selection.projectId
    fun hm(m: Int) = "${m / 60}h ${"%02d".format(m % 60)}m"
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            vm.timeTotals?.let {
                Text("⏱ This project: ${hm(it.optInt("work_minutes"))} on site · ${hm(it.optInt("travel_minutes"))} travel · ${it.optDouble("km", 0.0)} km",
                    style = MaterialTheme.typography.labelMedium)
            }
            if (t != null) {
                val started = runCatching { java.time.OffsetDateTime.parse(t.optString("started_at")).toInstant().toEpochMilli() }.getOrNull()
                val mins = if (started != null) ((nowMs - started) / 60_000).toInt() else t.optInt("minutes")
                val here = t.optLong("project_id") == pid
                Text((if (t.optString("kind") == "travel") "🚗 Travelling " else "🛠 On site ") + "for ${hm(mins)}" +
                    if (!here) " on ${t.optString("project")}" else "", style = MaterialTheme.typography.titleSmall)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { if (t.optString("kind") == "travel") askKm = true else vm.stopTimer(null, null) }) { Text("⏹ Stop") }
                    if (!here && pid != 0L) OutlinedButton(onClick = { vm.startTimer("work", null) }) { Text("Switch to this project") }
                }
            } else {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { vm.startTimer("work", null) }, enabled = pid != 0L) { Text("▶ On site") }
                    OutlinedButton(onClick = { odo = ""; askOdo = "travel" }, enabled = pid != 0L) { Text("🚗 Travel") }
                }
            }
        }
    }
    if (askOdo != null) AlertDialog(
        onDismissRequest = { askOdo = null },
        title = { Text("Start travel") },
        text = {
            OutlinedTextField(odo, { odo = it }, label = { Text("Odometer now (optional)") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
        },
        confirmButton = { TextButton(onClick = { vm.startTimer("travel", odo.toDoubleOrNull()); askOdo = null }) { Text("Start") } },
        dismissButton = { TextButton(onClick = { askOdo = null }) { Text("Cancel") } },
    )
    if (askKm) AlertDialog(
        onDismissRequest = { askKm = false },
        title = { Text("Arrived. How far?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedTextField(km, { km = it }, label = { Text("Km driven") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
                OutlinedTextField(odo, { odo = it }, label = { Text("…or odometer now") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
            }
        },
        confirmButton = {
            TextButton(onClick = { vm.stopTimer(km.toDoubleOrNull(), odo.toDoubleOrNull()); askKm = false; km = ""; odo = "" }) { Text("Stop timer") }
        },
        dismissButton = { TextButton(onClick = { askKm = false }) { Text("Keep driving") } },
    )
}
