package ca.cyberpunkx.mbs.ui

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color

class MainActivity : ComponentActivity() {
    private val vm: AppViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { AppTheme { App(vm) } }
    }

    override fun onResume() {
        super.onResume()
        if (vm.outboxCount > 0 && vm.settings.configured) vm.flushOutbox()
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
        vm.screen = if (vm.screen == Screen.PAIR) Screen.SETTINGS else Screen.CAMERA
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Text(when (vm.screen) {
                        Screen.CAMERA -> "Multi Barcode Scanner"
                        Screen.REVIEW -> "Review (${vm.devices.size})"
                        Screen.SETTINGS -> "Settings"
                        Screen.OUTBOX -> "Outbox"
                        Screen.PAIR -> "Pair with server"
                    })
                },
                actions = {
                    if (vm.screen == Screen.CAMERA && vm.devices.isNotEmpty()) {
                        TextButton(onClick = { vm.screen = Screen.REVIEW }) { Text("Review ${vm.devices.size}") }
                    }
                    TextButton(onClick = { vm.screen = Screen.OUTBOX }) {
                        BadgedBox(badge = { if (vm.outboxCount > 0) Badge { Text("${vm.outboxCount}") } }) { Text("Outbox") }
                    }
                    TextButton(onClick = { vm.screen = Screen.SETTINGS }) { Text("⚙") }
                },
            )
        },
        snackbarHost = { SnackbarHost(snack) },
    ) { pad ->
        Box(Modifier.padding(pad)) {
            when (vm.screen) {
                Screen.CAMERA -> CameraScreen(vm, pairing = false)
                Screen.PAIR -> CameraScreen(vm, pairing = true)
                Screen.REVIEW -> ReviewScreen(vm)
                Screen.SETTINGS -> SettingsScreen(vm)
                Screen.OUTBOX -> OutboxScreen(vm)
            }
            if (vm.busy) LinearProgressIndicator(Modifier.fillMaxWidth().align(Alignment.TopCenter))
        }
    }
}
