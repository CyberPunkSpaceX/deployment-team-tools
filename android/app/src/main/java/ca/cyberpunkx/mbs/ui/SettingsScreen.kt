package ca.cyberpunkx.mbs.ui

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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import ca.cyberpunkx.mbs.BuildConfig

@Composable
fun SettingsScreen(vm: AppViewModel) {
    var url by remember { mutableStateOf(vm.settings.serverUrl) }
    var token by remember { mutableStateOf(vm.settings.token) }
    var name by remember { mutableStateOf(vm.settings.deviceName) }
    // keep fields in sync after pairing
    if (vm.settings.serverUrl != url && vm.settings.token != token && vm.settings.configured) {
        url = vm.settings.serverUrl; token = vm.settings.token
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("Server", style = MaterialTheme.typography.titleLarge)
        Text("Easiest: open the web app, click 📱 Pair phone, then tap the button below and point at the QR.",
            style = MaterialTheme.typography.bodyMedium)
        Button(onClick = { vm.screen = Screen.PAIR }, modifier = Modifier.fillMaxWidth()) { Text("📷 Scan pairing QR") }
        HorizontalDivider()
        Text("…or type it in like it's 1999:", style = MaterialTheme.typography.bodySmall)
        OutlinedTextField(url, { url = it }, label = { Text("Server URL (https://…)") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri), modifier = Modifier.fillMaxWidth())
        OutlinedTextField(token, { token = it }, label = { Text("API token") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth())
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
    }
}

@Composable
fun OutboxScreen(vm: AppViewModel) {
    var tick by remember { mutableStateOf(0) }
    val batches = remember(vm.outboxCount, tick) { vm.outboxItems() }
    val pics = remember(vm.outboxCount, tick) { vm.photoOutboxItems() }
    val notes = remember(vm.outboxCount, tick) { vm.noteOutboxItems() }
    val fmt = java.text.DateFormat.getDateTimeInstance()
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Outbox (${batches.size + pics.size + notes.size})", style = MaterialTheme.typography.titleLarge)
        Text("Stuff that hasn't reached the server yet. It survives app restarts. Unlike some of us.",
            style = MaterialTheme.typography.bodySmall)
        Button(onClick = { vm.sync(announce = true); tick++ }, enabled = batches.size + pics.size + notes.size > 0 && !vm.busy,
            modifier = Modifier.fillMaxWidth()) { Text("Upload all now") }
        batches.forEach { b ->
            OutboxRow("📦 ${b.optJSONArray("devices")?.length() ?: 0} scanned device(s) · ${b.optString("location").ifBlank { "no location" }}",
                fmt.format(java.util.Date(b.optLong("created")))) { vm.deleteOutbox(b.optString("local_id")); tick++ }
        }
        pics.forEach { p ->
            val waiting = p.optString("phase") == "label" && p.optLong("batch_id") == 0L
            OutboxRow("📷 ${p.optString("phase")} photo" + if (waiting) " (waits for its scan batch)" else "",
                fmt.format(java.util.Date(p.optLong("taken")))) { vm.deletePhotoOutbox(p.optString("id")); tick++ }
        }
        notes.forEach { n ->
            OutboxRow("📝 " + n.optString("text").take(60), fmt.format(java.util.Date(n.optLong("created")))) {
                vm.deleteNoteOutbox(n.optString("local_id")); tick++
            }
        }
    }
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
