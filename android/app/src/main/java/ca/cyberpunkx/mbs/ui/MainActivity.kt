package ca.cyberpunkx.mbs.ui

import android.content.Intent
import android.os.Bundle
import androidx.compose.material3.AlertDialog
import ca.cyberpunkx.mbs.data.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color

class MainActivity : ComponentActivity() {
    private val vm: AppViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { AppTheme { App(vm) } }
        if (savedInstanceState == null) handleLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLink(intent)
    }

    /** dtt://pair?url=...&token=... from the web app's "Open in app" button. */
    private fun handleLink(intent: Intent?) {
        val data = intent?.data?.toString() ?: return
        Settings.fromPairingPayload(data)?.let { vm.pendingPair = it }
        setIntent(Intent(intent).setData(null))
    }

    override fun onResume() {
        super.onResume()
        if (vm.settings.configured) {
            vm.checkForUpdate(quiet = true)
            vm.loadTime()
            vm.refreshTree()
            if (vm.outboxCount > 0) vm.sync()
        }
    }
}

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    val accent = Color(0xFF22D3EE)
    val scheme = if (isSystemInDarkTheme()) darkColorScheme(primary = accent, onPrimary = Color(0xFF04121A))
    else lightColorScheme(primary = Color(0xFF0E7490))
    MaterialTheme(colorScheme = scheme, content = content)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun App(vm: AppViewModel) {
    val snack = remember { SnackbarHostState() }
    LaunchedEffect(vm.message) {
        vm.message?.let { snack.showSnackbar(it); vm.message = null }
    }
    BackHandler(enabled = vm.screen != Screen.CAMERA) {
        vm.screen = when (vm.screen) {
            Screen.PAIR -> Screen.SETTINGS
            Screen.SIGN -> Screen.TASKS
            Screen.MARKUP -> Screen.PHOTOS
            else -> Screen.CAMERA
        }
    }

    vm.pendingPair?.let { (url, token) ->
        AlertDialog(
            onDismissRequest = { vm.pendingPair = null },
            title = { Text("Pair this phone?") },
            text = { Text("Connect to $url? Only say yes if you just tapped \"Open in app\" on your own Deployment Team Tools page.") },
            confirmButton = { TextButton(onClick = { vm.pairWith(url, token) }) { Text("Pair") } },
            dismissButton = { TextButton(onClick = { vm.pendingPair = null }) { Text("Cancel") } },
        )
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Text(when (vm.screen) {
                        Screen.CAMERA -> "Scan barcodes"
                        Screen.REVIEW -> "Review (${vm.devices.size})"
                        Screen.PHOTOS -> "Site photos"
                        Screen.TASKS -> "Tasks"
                        Screen.MARKUP -> "Mark up photo"
                        Screen.SIGN -> "Client sign-off"
                        Screen.NOTES -> "Notes"
                        Screen.SETTINGS -> "Settings"
                        Screen.OUTBOX -> "Outbox"
                        Screen.PAIR -> "Pair with server"
                    })
                },
                actions = {
                    if (vm.screen == Screen.CAMERA && vm.devices.isNotEmpty()) {
                        TextButton(onClick = { vm.screen = Screen.REVIEW }) { Text("Review ${vm.devices.size}") }
                    }
                    if (vm.offline) TextButton(onClick = { vm.screen = Screen.OUTBOX }) { Text("📴 Offline") }
                    TextButton(onClick = { vm.screen = Screen.SETTINGS }) { Text("⚙") }
                },
            )
        },
        bottomBar = {
            NavigationBar {
                val tab = when (vm.screen) {
                    Screen.CAMERA, Screen.REVIEW -> Screen.CAMERA
                    Screen.PAIR -> Screen.SETTINGS
                    Screen.SIGN -> Screen.TASKS
                    Screen.MARKUP -> Screen.PHOTOS
                    else -> vm.screen
                }
                NavigationBarItem(selected = tab == Screen.CAMERA, onClick = {
                    vm.screen = if (vm.devices.isNotEmpty() && vm.screen == Screen.CAMERA) Screen.REVIEW else Screen.CAMERA
                }, icon = { Text("▥") }, label = { Text("Scan") })
                NavigationBarItem(selected = tab == Screen.PHOTOS, onClick = { vm.screen = Screen.PHOTOS },
                    icon = { Text("📷") }, label = { Text("Photos") })
                NavigationBarItem(selected = tab == Screen.TASKS, onClick = { vm.screen = Screen.TASKS },
                    icon = { Text("✅") }, label = { Text("Tasks") })
                NavigationBarItem(selected = tab == Screen.NOTES, onClick = { vm.screen = Screen.NOTES },
                    icon = { Text("📝") }, label = { Text("Notes") })
                NavigationBarItem(selected = tab == Screen.OUTBOX, onClick = { vm.screen = Screen.OUTBOX }, icon = {
                    BadgedBox(badge = { if (vm.outboxCount > 0) Badge { Text("${vm.outboxCount}") } }) { Text("📤") }
                }, label = { Text("Outbox") })
            }
        },
        snackbarHost = { SnackbarHost(snack) },
    ) { pad ->
        Box(Modifier.padding(pad)) {
            when (vm.screen) {
                Screen.CAMERA -> CameraScreen(vm, pairing = false)
                Screen.PAIR -> CameraScreen(vm, pairing = true)
                Screen.REVIEW -> ReviewScreen(vm)
                Screen.PHOTOS -> PhotosScreen(vm)
                Screen.TASKS -> TasksScreen(vm)
                Screen.MARKUP -> MarkupScreen(vm)
                Screen.SIGN -> SignOffScreen(vm)
                Screen.NOTES -> NotesScreen(vm)
                Screen.SETTINGS -> SettingsScreen(vm)
                Screen.OUTBOX -> OutboxScreen(vm)
            }
            if (vm.busy) LinearProgressIndicator(Modifier.fillMaxWidth().align(Alignment.TopCenter))
        }
    }
}
