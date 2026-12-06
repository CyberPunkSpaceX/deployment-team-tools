package ca.cyberpunkx.mbs.ui

import ca.cyberpunkx.mbs.data.ActionQueue

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import ca.cyberpunkx.mbs.BuildConfig

@Composable
fun SettingsScreen(vm: AppViewModel) {
    // keyed on settings so a fresh pairing refreshes the fields (and Save can't write back a stale token)
    var url by remember(vm.settings.serverUrl) { mutableStateOf(vm.settings.serverUrl.ifBlank { "https://tools.cyberpunkx.ca" }) }
    val token = vm.settings.token
    var name by remember { mutableStateOf(vm.settings.deviceName) }
    var code by remember { mutableStateOf("") }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Server", style = MaterialTheme.typography.titleLarge)
        Text("Easiest: open the web app, click 📱 Pair my phone, then tap the button below and point at the QR.",
            style = MaterialTheme.typography.bodyMedium)
        Button(onClick = { vm.screen = Screen.PAIR }, modifier = Modifier.fillMaxWidth()) { Text("📷 Scan pairing QR") }
        HorizontalDivider()
        Text("Pair with a code (the 8 letters under the QR, like it's 1999):", style = MaterialTheme.typography.bodySmall)
        OutlinedTextField(url, { url = it }, label = { Text("Server URL (https://…)") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri), modifier = Modifier.fillMaxWidth())
        OutlinedTextField(code, { code = it.uppercase() }, label = { Text("Pairing code (e.g. K7Q4-MZP2)") }, singleLine = true,
            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters, autoCorrectEnabled = false),
            modifier = Modifier.fillMaxWidth())
        Button(onClick = { vm.pairWithCode(url, code) }, enabled = !vm.busy && code.count { it.isLetterOrDigit() } >= 8,
            modifier = Modifier.fillMaxWidth()) { Text("Pair with code") }
        HorizontalDivider()
        OutlinedTextField(name, { name = it }, label = { Text("This phone's name (shows as Source)") }, singleLine = true,
            modifier = Modifier.fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { vm.saveSettings(vm.settings.copy(serverUrl = url, token = token, deviceName = name)); vm.toast("Saved") }) { Text("Save") }
            OutlinedButton(onClick = {
                vm.saveSettings(vm.settings.copy(serverUrl = url, token = token, deviceName = name)); vm.testConnection()
            }, enabled = !vm.busy) { Text("Save + test") }
        }
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(12.dp)) {
                Text(if (vm.settings.configured) "Paired with ${vm.settings.serverUrl}" else "Not paired yet: scans wait in the outbox.",
                    style = MaterialTheme.typography.bodyMedium)
                Text("App version ${BuildConfig.VERSION_NAME}", style = MaterialTheme.typography.bodySmall)
            }
        }
        androidx.compose.runtime.LaunchedEffect(vm.settings.token) { vm.checkForUpdate() }
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("App updates", style = MaterialTheme.typography.titleMedium)
                Text(vm.updateStatus ?: "Checking…", style = MaterialTheme.typography.bodyMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (vm.updateVersion != null) Button(onClick = { vm.installUpdate() }, enabled = !vm.busy) { Text("Update now") }
                    OutlinedButton(onClick = { vm.checkForUpdate() }, enabled = !vm.busy) { Text("Check again") }
                }
                if (vm.updateVersion != null) Text("Android may ask you to allow installs from this app the first time. Allow it, then tap Update now again.",
                    style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@Composable
fun OutboxScreen(vm: AppViewModel) {
    var tick by remember { mutableStateOf(0) }
    var confirmWipe by remember { mutableStateOf(false) }
    val acts = remember(vm.outboxCount, tick) { vm.actionItems() }
    val batches = remember(vm.outboxCount, tick) { vm.outboxItems() }
    val pics = remember(vm.outboxCount, tick) { vm.photoOutboxItems() }
    val notes = remember(vm.outboxCount, tick) { vm.noteOutboxItems() }
    val fmt = java.text.DateFormat.getDateTimeInstance()
    val waiting = acts.size + batches.size + pics.size + notes.size
    val refused = (acts + batches + pics + notes).count { it.has("error") }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Outbox ($waiting)", style = MaterialTheme.typography.titleLarge)
        Text(
            (if (vm.offline) "📴 Offline. " else "") +
                "Everything you do works without signal and waits here. It uploads by itself the moment the phone is " +
                "online again (even with the app closed), and each photo, scan and signature is deleted from the phone " +
                "as soon as the server has it.",
            style = MaterialTheme.typography.bodySmall,
        )
        if (waiting == 0) {
            Card(Modifier.fillMaxWidth()) {
                Text(
                    if (vm.settings.configured) "✓ All caught up. Nothing is waiting, and no photos or scans are left on this phone."
                    else "Not paired yet: anything you save will wait here until you pair in ⚙ Settings.",
                    Modifier.padding(12.dp), style = MaterialTheme.typography.bodyMedium,
                )
            }
        }
        Button(onClick = { vm.sync(announce = true); tick++ }, enabled = !vm.busy && (waiting > 0 || vm.settings.configured),
            modifier = Modifier.fillMaxWidth()) { Text(if (waiting > 0) "Upload all now ($waiting)" else "Check again") }
        if (refused > 0) OutlinedButton(onClick = { vm.retryParked(); tick++ }, modifier = Modifier.fillMaxWidth()) {
            Text("⚠ Retry $refused refused item(s)")
        }
        fun sub(o: org.json.JSONObject, at: Long) = fmt.format(java.util.Date(at)) +
            if (o.has("error")) "\n⚠ Refused: ${o.optString("error")}" else ""
        acts.forEach { a ->
            OutboxRow(ActionQueue.describe(a), sub(a, a.optLong("created"))) { vm.deleteAction(a.optString("local_id")); tick++ }
        }
        batches.forEach { b ->
            OutboxRow("📦 ${b.optJSONArray("devices")?.length() ?: 0} scanned device(s) · ${b.optString("location").ifBlank { "no location" }}",
                sub(b, b.optLong("created"))) { vm.deleteOutbox(b.optString("local_id")); tick++ }
        }
        pics.forEach { p ->
            val label = p.optString("phase") == "label" && p.optLong("batch_id") == 0L
            OutboxRow("📷 ${p.optString("phase")} photo" + if (label) " (waits for its scan batch)" else "",
                sub(p, p.optLong("taken"))) { vm.deletePhotoOutbox(p.optString("id")); tick++ }
        }
        notes.forEach { n ->
            OutboxRow("📝 " + n.optString("text").take(60), sub(n, n.optLong("created"))) {
                vm.deleteNoteOutbox(n.optString("local_id")); tick++
            }
        }
        if (vm.recentUploads.isNotEmpty()) {
            HorizontalDivider()
            Text("Recently uploaded ✓ (deleted from the phone)", style = MaterialTheme.typography.titleMedium)
            vm.recentUploads.forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
        HorizontalDivider()
        Text("For working offline the phone keeps a text-only copy of your client list, tasks, notes and timer " +
            "(no photos). Clear it whenever you like; it comes back next time you're online.", style = MaterialTheme.typography.bodySmall)
        OutlinedButton(onClick = { confirmWipe = true }, modifier = Modifier.fillMaxWidth()) { Text("🧹 Clear phone data") }
    }
    if (confirmWipe) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmWipe = false },
        title = { Text("Clear phone data?") },
        text = { Text("Deletes the offline copies, the upload history and any leftover camera files. " +
            (if (waiting > 0) "The $waiting item(s) that haven't uploaded yet are kept, so nothing is lost." else "Nothing is waiting to upload, so nothing is lost.")) },
        confirmButton = { androidx.compose.material3.TextButton(onClick = { confirmWipe = false; vm.wipePhoneCopies(); tick++ }) { Text("Clear") } },
        dismissButton = { androidx.compose.material3.TextButton(onClick = { confirmWipe = false }) { Text("Cancel") } },
    )
}

@Composable
private fun OutboxRow(title: String, sub: String, onDelete: () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Row(Modifier.padding(12.dp).fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Column(Modifier.weight(1f)) {
                Text(title)
                Text(sub, style = MaterialTheme.typography.bodySmall)
            }
            OutlinedButton(onClick = onDelete) { Text("Delete") }
        }
    }
}
