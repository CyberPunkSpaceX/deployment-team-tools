package ca.cyberpunkx.mbs.ui

import android.app.Application
import android.graphics.Bitmap
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import ca.cyberpunkx.mbs.data.Api
import ca.cyberpunkx.mbs.data.Outbox
import ca.cyberpunkx.mbs.data.Settings
import ca.cyberpunkx.mbs.scan.Device
import ca.cyberpunkx.mbs.scan.LabelAnalyzer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class Screen { CAMERA, REVIEW, SETTINGS, OUTBOX, PAIR }

/** One editable device on the review screen. Snapshot-state backed so edits recompose. */
class EditableDevice(d: Device, val photoIndex: Int) {
    var serial by mutableStateOf(d.serial)
    var mac by mutableStateOf(d.mac)
    var model by mutableStateOf(d.model)
    var partNumber by mutableStateOf(d.partNumber)
    var upc by mutableStateOf(d.upc)
    var notes by mutableStateOf(d.notes)
    val other = mutableStateListOf(*d.other.toTypedArray())
    val boxes = d.boxes.toList()

    fun toDevice() = Device(serial, mac, model, partNumber, upc, notes, other.toMutableList())
}

class Photo(val bitmap: Bitmap)

class AppViewModel(app: Application) : AndroidViewModel(app) {
    private val ctx get() = getApplication<Application>()
    private val outbox = Outbox(app)

    var screen by mutableStateOf(Screen.CAMERA)
    var settings by mutableStateOf(Settings.load(app))
        private set
    var busy by mutableStateOf(false)
    var message by mutableStateOf<String?>(null)
    var outboxCount by mutableIntStateOf(outbox.all().size)
        private set

    val devices = mutableStateListOf<EditableDevice>()
    val photos = mutableStateListOf<Photo>()

    fun toast(msg: String) { message = msg }

    fun saveSettings(s: Settings) {
        Settings.save(ctx, s)
        settings = Settings.load(ctx)
    }

    fun pairWith(url: String, token: String) {
        saveSettings(settings.copy(serverUrl = url, token = token))
        toast("Paired with $url")
        screen = Screen.SETTINGS
        testConnection()
    }

    fun testConnection() = viewModelScope.launch {
        busy = true
        message = runCatching { Api.ping(settings) }.getOrElse { "Can't reach server: ${it.message}" }
        busy = false
    }

    /** Analyze a photo (camera snap or gallery) and append its devices to the review list. */
    fun analyze(bitmap: Bitmap) = viewModelScope.launch {
        busy = true
        try {
            val result = withContext(Dispatchers.Default) { LabelAnalyzer.analyze(bitmap) }
            val idx = photos.size
            photos += Photo(result.bitmap)
            result.devices.forEach { devices += EditableDevice(it, idx) }
            message = when {
                result.codes.isEmpty() -> "No barcodes found. Get closer, add light, hold still. The labels can smell fear."
                result.devices.size == 1 -> "Found ${result.codes.size} code(s) on 1 device"
                else -> "Found ${result.codes.size} codes on ${result.devices.size} devices"
            }
            screen = Screen.REVIEW
        } catch (e: Exception) {
            message = "Scan failed: ${e.message}"
        } finally {
            busy = false
        }
    }

    fun addBlank() { devices += EditableDevice(Device(), -1) }
    fun remove(d: EditableDevice) { devices.remove(d) }

    fun clearReview() {
        devices.clear()
        photos.clear()
    }

    /** Send the reviewed devices. If the network is having a moment, park them in the outbox. */
    fun send() = viewModelScope.launch {
        val list = devices.map { it.toDevice() }.filterNot { it.isEmpty() }
        if (list.isEmpty()) { toast("Nothing to send"); return@launch }
        val batch = Outbox.batchJson(list, settings)
        busy = true
        if (!settings.configured) {
            outbox.add(batch)
            message = "Saved to outbox. Pair with the server in Settings to send it."
        } else {
            message = try {
                val r = Api.send(settings, batch)
                "Sent ${r.count} device(s) as batch #${r.batchId}" +
                    if (r.duplicates > 0) " · ${r.duplicates} already existed (flagged DUP)" else ""
            } catch (e: Exception) {
                outbox.add(batch)
                "Couldn't send (${e.message}). Saved to outbox, retry later."
            }
        }
        outboxCount = outbox.all().size
        clearReview()
        screen = Screen.CAMERA
        busy = false
    }

    fun flushOutbox() = viewModelScope.launch {
        if (!settings.configured) { toast("Pair with the server first"); return@launch }
        busy = true
        var ok = 0
        var failed: String? = null
        for (b in outbox.all()) {
            try {
                Api.send(settings, b)
                outbox.remove(b.optString("local_id"))
                ok++
            } catch (e: Exception) {
                failed = e.message
                break
            }
        }
        outboxCount = outbox.all().size
        message = if (failed == null) "Sent $ok batch(es). Outbox empty." else "Sent $ok, then: $failed"
        busy = false
    }

    fun outboxItems() = outbox.all()

    fun deleteOutbox(id: String) {
        outbox.remove(id)
        outboxCount = outbox.all().size
    }
}
