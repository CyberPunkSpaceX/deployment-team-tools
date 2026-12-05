package ca.cyberpunkx.mbs.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import ca.cyberpunkx.mbs.data.Selection

/** Client > Site > Project > Room pickers, each with a "＋" to create a new one on the server. */
@Composable
fun SitePicker(vm: AppViewModel, showRoom: Boolean = true) {
    val tree = vm.tree
    val s = vm.selection
    val client = s.client(tree)
    val site = s.site(tree)
    var creating by remember { mutableStateOf<String?>(null) }

    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        PickRow("Client", client?.name, tree.map { it.id to it.name }, onPick = { vm.select(Selection(clientId = it)) },
            onAdd = { creating = "clients" })
        PickRow("Site", site?.name, client?.sites?.map { it.id to it.name }.orEmpty(), enabled = client != null,
            onPick = { vm.select(s.copy(siteId = it, projectId = 0, roomId = 0)) }, onAdd = { creating = "sites" })
        PickRow("Project", s.project(tree)?.name,
            site?.projects?.map { it.id to (it.name + if (it.status == "done") " (done)" else "") }.orEmpty(), enabled = site != null,
            onPick = { vm.select(s.copy(projectId = it)) }, onAdd = { creating = "projects" })
        if (showRoom) {
            PickRow("Room", s.room(tree)?.name, listOf(0L to "— no room —") + site?.rooms?.map { it.id to it.name }.orEmpty(),
                enabled = site != null, onPick = { vm.select(s.copy(roomId = it)) }, onAdd = { creating = "rooms" })
        }
        if (tree.isEmpty()) {
            Text(if (vm.settings.configured) "No clients yet. Tap ＋ next to Client." else "Pair with the server in Settings to load clients.",
                style = MaterialTheme.typography.bodySmall)
        }
    }

    creating?.let { kind ->
        var name by remember(kind) { mutableStateOf("") }
        val what = mapOf("clients" to "client", "sites" to "site", "projects" to "project", "rooms" to "room / location")[kind]
        AlertDialog(
            onDismissRequest = { creating = null },
            title = { Text("New $what") },
            text = {
                OutlinedTextField(name, { name = it }, singleLine = true, label = { Text("Name") },
                    placeholder = { Text(when (kind) { "projects" -> "2026-12 Wi-Fi refresh"; "rooms" -> "Server Room"; "sites" -> "Head Office"; else -> "Acme Corp" }) })
            },
            confirmButton = { TextButton(onClick = { if (name.isNotBlank()) vm.create(kind, name); creating = null }) { Text("Create") } },
            dismissButton = { TextButton(onClick = { creating = null }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun PickRow(
    label: String, current: String?, options: List<Pair<Long, String>>, enabled: Boolean = true,
    onPick: (Long) -> Unit, onAdd: () -> Unit,
) {
    var open by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.padding(end = 8.dp).fillMaxWidth(0.22f), style = MaterialTheme.typography.labelLarge)
        Box(Modifier.weight(1f)) {
            OutlinedButton(onClick = { open = true }, enabled = enabled && options.isNotEmpty(), modifier = Modifier.fillMaxWidth()) {
                Text(current ?: "Choose…", maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                options.forEach { (id, name) ->
                    DropdownMenuItem(text = { Text(name) }, onClick = { onPick(id); open = false })
                }
            }
        }
        FilledTonalButton(onClick = onAdd, enabled = enabled, modifier = Modifier.padding(start = 6.dp)) { Text("＋") }
    }
}
