package ca.cyberpunkx.mbs.ui

import android.app.Application
import android.graphics.Bitmap
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import ca.cyberpunkx.mbs.data.Api
import ca.cyberpunkx.mbs.data.Client
import ca.cyberpunkx.mbs.data.NoteOutbox
import ca.cyberpunkx.mbs.data.Outbox
import ca.cyberpunkx.mbs.data.PhotoOutbox
import ca.cyberpunkx.mbs.data.Selection
import ca.cyberpunkx.mbs.data.Settings
import ca.cyberpunkx.mbs.data.TreeCache
import ca.cyberpunkx.mbs.scan.Device
import ca.cyberpunkx.mbs.scan.LabelAnalyzer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File

enum class Screen { CAMERA, REVIEW, PHOTOS, MARKUP, TASKS, SIGN, NOTES, SETTINGS, OUTBOX, PAIR }

/** One editable device on the review screen. Snapshot-state backed so edits recompose. */
class EditableDevice(d: Device, val photoIndex: Int) {
    var serial by mutableStateOf(d.serial)
    var mac by mutableStateOf(d.mac)
    var model by mutableStateOf(d.model)
    var partNumber by mutableStateOf(d.partNumber)
    var upc by mutableStateOf(d.upc)
    var notes by mutableStateOf(d.notes)
    /** "Already scanned at …" from the server, or "" */
    var seenElsewhere by mutableStateOf("")
    val other = mutableStateListOf(*d.other.toTypedArray())
    val boxes = d.boxes.toList()

    fun toDevice() = Device(serial, mac, model, partNumber, upc, notes, other.toMutableList())
}

class Photo(val bitmap: Bitmap)

class AppViewModel(app: Application) : AndroidViewModel(app) {
    private val ctx get() = getApplication<Application>()
    private val outbox = Outbox(app)
    private val photoOutbox = PhotoOutbox(app)
    private val noteOutbox = NoteOutbox(app)
    private val syncLock = Mutex()

    var screen by mutableStateOf(Screen.CAMERA)
    var settings by mutableStateOf(Settings.load(app))
        private set
    var busy by mutableStateOf(false)
    var message by mutableStateOf<String?>(null)
    var outboxCount by mutableIntStateOf(0)
        private set

    // scanner review
    val devices = mutableStateListOf<EditableDevice>()
    val photos = mutableStateListOf<Photo>()
    var attachScanToRoom by mutableStateOf(true)

    // clients / sites / projects / rooms
    var tree by mutableStateOf<List<Client>>(TreeCache.load(app))
        private set
    var selection by mutableStateOf(Selection.load(app))
        private set
    val photoCounts = mutableStateMapOf<String, Int>()
    var lastUploaded by mutableStateOf("")

    /** What reached the server lately, newest first (kept across restarts) so an empty outbox reads as "done", not "broken". */
    val recentUploads = mutableStateListOf<String>().apply {
        val raw = app.getSharedPreferences("mbs", android.content.Context.MODE_PRIVATE).getString("recent_uploads", "[]")
        runCatching { org.json.JSONArray(raw) }.getOrNull()?.let { a -> for (i in 0 until a.length()) add(a.getString(i)) }
    }

    private fun logUpload(what: String) {
        val stamp = java.text.SimpleDateFormat("MMM d HH:mm", java.util.Locale.getDefault()).format(java.util.Date())
        recentUploads.add(0, "$stamp · $what")
        while (recentUploads.size > 30) recentUploads.removeAt(recentUploads.size - 1)
        ctx.getSharedPreferences("mbs", android.content.Context.MODE_PRIVATE).edit()
            .putString("recent_uploads", org.json.JSONArray(recentUploads.toList()).toString()).apply()
    }
    var phase by mutableStateOf("before")
    /** Caption for the next photo(s): "Rack is full" etc. Shows on the client report. */
    var photoNote by mutableStateOf("")

    init { refreshOutboxCount() }

    fun toast(msg: String) { message = msg }

    private fun refreshOutboxCount() {
        outboxCount = outbox.all().size + photoOutbox.all().size + noteOutbox.all().size
    }

    fun saveSettings(s: Settings) {
        Settings.save(ctx, s)
        settings = Settings.load(ctx)
    }

    /** A pairing link opened from outside the app (browser button): ask before trusting it. */
    var pendingPair by mutableStateOf<Pair<String, String>?>(null)

    fun pairWith(url: String, token: String) {
        pendingPair = null
        saveSettings(settings.copy(serverUrl = url, token = token))
        toast("Paired with $url")
        screen = Screen.SETTINGS
        testConnection()
        refreshTree()
    }

    fun pairWithCode(url: String, code: String) = viewModelScope.launch {
        val u = url.trim().trimEnd('/')
        if (!(u.startsWith("https://") || u.startsWith("http://"))) { toast("Server URL must start with https://"); return@launch }
        busy = true
        runCatching { Api.claimCode(u, code) }
            .onSuccess { token -> busy = false; pairWith(u, token) }
            .onFailure { busy = false; toast("Pairing failed: ${it.message}") }
    }

    // ------------------------------------------------------------------ app updates
    /** null = not checked yet. */
    var updateStatus by mutableStateOf<String?>(null)
    var updateVersion by mutableStateOf<String?>(null)
    private var updateNagged = false

    fun checkForUpdate(quiet: Boolean = false) = viewModelScope.launch {
        if (!settings.configured) { updateStatus = "Pair with the server to check for updates."; return@launch }
        val local = ca.cyberpunkx.mbs.BuildConfig.VERSION_NAME
        runCatching { Api.latestApp(settings) }
            .onSuccess { remote ->
                updateVersion = remote?.takeIf { ca.cyberpunkx.mbs.data.AppVersion.isNewer(it, local) }
                updateStatus = when {
                    remote == null -> "The server has no app uploaded yet (Admin portal → 📲 Phone app)."
                    updateVersion != null -> "Update available: $local → $remote"
                    else -> "✓ Up to date ($local)"
                }
                if (quiet && updateVersion != null && !updateNagged) { updateNagged = true; toast("App update $remote available: ⚙ Settings → Update now") }
            }
            .onFailure { if (!quiet) updateStatus = "Couldn't check for updates: ${it.message}" }
    }

    /** Download the APK from our server and hand it to Android's installer. */
    fun installUpdate() = viewModelScope.launch {
        busy = true
        val f = File(ctx.cacheDir, "update/DeploymentTeamTools-${updateVersion ?: "latest"}.apk")
        runCatching { Api.downloadApp(settings, f) }
            .onSuccess {
                busy = false
                val uri = androidx.core.content.FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", f)
                val i = android.content.Intent(android.content.Intent.ACTION_VIEW)
                    .setDataAndType(uri, "application/vnd.android.package-archive")
                    .addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                runCatching { ctx.startActivity(i) }.onFailure { toast("Couldn't open the installer: ${it.message}") }
            }
            .onFailure { busy = false; toast("Update download failed: ${it.message}") }
    }

    fun testConnection() = viewModelScope.launch {
        busy = true
        message = runCatching { Api.ping(settings) }.getOrElse { "Can't reach server: ${it.message}" }
        busy = false
    }

    // ------------------------------------------------------------------ scanner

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

    /** Queue the batch (+ its label photos) and try to sync. Nothing is lost if the network isn't there. */
    fun send() = viewModelScope.launch {
        val list = devices.map { it.toDevice() }.filterNot { it.isEmpty() }
        if (list.isEmpty()) { toast("Nothing to send"); return@launch }
        busy = true
        val sel = selection
        val useRoom = attachScanToRoom && sel.projectId > 0
        val batch = Outbox.batchJson(list, settings, projectId = if (useRoom) sel.projectId else 0, roomId = if (useRoom) sel.roomId else 0)
        val localId = batch.getString("local_id")
        withContext(Dispatchers.IO) {
            photos.forEach { p ->
                photoOutbox.add(PhotoOutbox.jpegFile(ctx, p.bitmap), "label", 0, 0, batchLocalId = localId)
            }
            outbox.add(batch)
        }
        clearReview()
        screen = Screen.CAMERA
        busy = false
        sync(announce = true)
    }

    // ------------------------------------------------------------------ sync

    /** Push everything queued: scan batches, then photos (label photos need their batch id), then notes. */
    fun sync(announce: Boolean = false) = viewModelScope.launch {
        if (!settings.configured) {
            refreshOutboxCount()
            if (announce) toast("Saved on the phone. Pair with the server in Settings to upload.")
            return@launch
        }
        syncLock.withLock {
            var batches = 0; var devicesSent = 0; var dupes = 0; var pics = 0; var notes = 0
            val dupWarnings = mutableListOf<String>()
            var error: String? = null
            for (b in outbox.all()) {
                try {
                    val r = Api.send(settings, b)
                    photoOutbox.assignBatch(b.optString("local_id"), r.batchId)
                    outbox.remove(b.optString("local_id"))
                    batches++; devicesSent += r.count; dupes += r.duplicates; dupWarnings += r.warnings
                    logUpload("📦 ${r.count} scanned device(s)")
                } catch (e: Exception) { error = e.message; break }
            }
            if (error == null) for (p in photoOutbox.all()) {
                if (p.optString("phase") == "label" && p.optLong("batch_id") == 0L) continue // batch not sent yet
                try {
                    lastUploaded = Api.uploadPhoto(settings, File(p.optString("file")), p.optString("phase"),
                        p.optLong("project_id"), p.optLong("room_id"), p.optLong("batch_id"), p.optLong("taken"), p.optString("note"), p.optLong("task_id"))
                    photoOutbox.remove(p.optString("id"))
                    pics++
                    logUpload("📷 " + lastUploaded.ifBlank { p.optString("phase") + " photo" })
                } catch (e: Exception) { error = e.message; break }
            }
            if (error == null) for (n in noteOutbox.all()) {
                try {
                    Api.saveNote(settings, n)
                    noteOutbox.remove(n.optString("local_id"))
                    notes++
                    logUpload("📝 " + n.optString("text").take(50))
                } catch (e: Exception) { error = e.message; break }
            }
            refreshOutboxCount()
            if (announce || error != null || batches + pics + notes > 0) {
                val parts = buildList {
                    if (batches > 0) add("$devicesSent device(s)" + if (dupes > 0) " (⚠ $dupes already existed: ${dupWarnings.firstOrNull() ?: "check the web app"})" else "")
                    if (pics > 0) add("$pics photo(s)")
                    if (notes > 0) add("$notes note(s)")
                }
                message = when {
                    error != null -> "Upload paused: $error. ${outboxCount} item(s) waiting in the outbox."
                    parts.isEmpty() -> "Nothing to upload"
                    else -> "Uploaded " + parts.joinToString(", ")
                }
            }
            if (pics > 0 && selection.projectId > 0) loadCounts()
        }
    }

    fun outboxItems() = outbox.all()
    fun photoOutboxItems() = photoOutbox.all()
    fun noteOutboxItems() = noteOutbox.all()

    fun deleteOutbox(id: String) { outbox.remove(id); refreshOutboxCount() }
    fun deletePhotoOutbox(id: String) { photoOutbox.remove(id); refreshOutboxCount() }
    fun deleteNoteOutbox(id: String) { noteOutbox.remove(id); refreshOutboxCount() }

    // ------------------------------------------------------------------ sites & photos

    fun refreshTree() = viewModelScope.launch {
        if (!settings.configured) return@launch
        runCatching { Api.tree(settings) }
            .onSuccess { json -> TreeCache.save(ctx, json); tree = TreeCache.parse(json); fixSelection() }
            .onFailure { toast("Couldn't load clients (${it.message}). Showing the last saved list.") }
        if (selection.projectId > 0) loadCounts()
    }

    private fun fixSelection() {
        val s = selection
        val c = tree.firstOrNull { it.id == s.clientId }
        val site = c?.sites?.firstOrNull { it.id == s.siteId }
        val p = site?.projects?.firstOrNull { it.id == s.projectId }
        val r = site?.rooms?.firstOrNull { it.id == s.roomId }
        select(Selection(c?.id ?: 0, site?.id ?: 0, p?.id ?: 0, r?.id ?: 0))
    }

    fun select(s: Selection) {
        selection = s
        Selection.save(ctx, s)
        if (s.projectId > 0) loadCounts() else photoCounts.clear()
    }

    fun loadCounts() = viewModelScope.launch {
        val pid = selection.projectId
        if (pid <= 0 || !settings.configured) return@launch
        runCatching { Api.photoCounts(settings, pid) }.onSuccess { photoCounts.clear(); photoCounts.putAll(it) }
    }

    /** Create a client/site/project/room on the server and select it. kind = clients|sites|projects|rooms */
    fun create(kind: String, name: String) = viewModelScope.launch {
        if (!settings.configured) { toast("Pair with the server first (Settings)"); return@launch }
        val s = selection
        val parent: Long? = when (kind) {
            "clients" -> null
            "sites" -> s.clientId.takeIf { it > 0 }
            else -> s.siteId.takeIf { it > 0 }
        }
        if (kind != "clients" && parent == null) { toast("Pick the ${if (kind == "sites") "client" else "site"} first"); return@launch }
        busy = true
        try {
            val id = Api.create(settings, kind, name.trim(), parent)
            val json = Api.tree(settings)
            TreeCache.save(ctx, json)
            tree = TreeCache.parse(json)
            select(when (kind) {
                "clients" -> Selection(clientId = id)
                "sites" -> s.copy(siteId = id, projectId = 0, roomId = 0)
                "projects" -> s.copy(projectId = id)
                else -> s.copy(roomId = id)
            })
        } catch (e: Exception) {
            toast("Couldn't create: ${e.message}")
        } finally {
            busy = false
        }
    }

    /** Queue before/after photos for the selected project+room and upload them. */
    fun addSitePhotos(files: List<File>) {
        val s = selection
        if (s.projectId <= 0) { toast("Pick a client, site and project first"); files.forEach { it.delete() }; return }
        val note = photoNote.trim()
        files.forEach { photoOutbox.add(it, phase, s.projectId, s.roomId, note = note) }
        if (note.isNotEmpty() && files.isNotEmpty()) { photoNote = ""; toast("📌 Note attached to ${files.size} photo(s)") }
        refreshOutboxCount()
        sync(announce = true)
    }

    /** Decode + shrink one at a time (ten 50 MP photos at once is how apps die). */
    fun addSiteUris(uris: List<android.net.Uri>) = viewModelScope.launch {
        if (selection.projectId <= 0) { toast("Pick a client, site and project first"); return@launch }
        busy = true
        val files = withContext(Dispatchers.IO) {
            uris.mapNotNull { u ->
                runCatching { PhotoOutbox.jpegFile(ctx, ImageUtil.decode(ctx, u, 3200)) }.getOrNull()
            }
        }
        busy = false
        if (files.size < uris.size) toast("${uris.size - files.size} photo(s) couldn't be read")
        addSitePhotos(files)
    }

    // ------------------------------------------------------------------ notes

    val notes = mutableStateListOf<org.json.JSONObject>()

    fun loadNotes() = viewModelScope.launch {
        val pid = selection.projectId
        notes.clear()
        if (pid <= 0 || !settings.configured) return@launch
        runCatching { Api.notes(settings, pid) }.onSuccess { notes.addAll(it) }
    }

    fun saveNote(text: String, serverId: Long = 0) {
        val s = selection
        if (s.projectId <= 0) { toast("Pick a project first"); return }
        if (text.isBlank()) return
        noteOutbox.add(NoteOutbox.note(text.trim(), s.projectId, s.roomId, settings.deviceName, serverId))
        refreshOutboxCount()
        viewModelScope.launch { sync(announce = true).join(); loadNotes() }
    }

    // ------------------------------------------------------------------ tasks

    val tasks = mutableStateListOf<org.json.JSONObject>()
    val templates = mutableStateListOf<org.json.JSONObject>()
    var tasksError by mutableStateOf<String?>(null)

    fun loadTasks() = viewModelScope.launch {
        val pid = selection.projectId
        if (pid <= 0 || !settings.configured) { tasks.clear(); return@launch }
        runCatching { Api.tasks(settings, pid) }
            .onSuccess { tasks.clear(); tasks.addAll(it); tasksError = null }
            .onFailure { tasksError = "Can't reach the server right now: ${it.message}" }
        runCatching { Api.templates(settings) }.onSuccess { templates.clear(); templates.addAll(it) }
    }

    fun applyTemplate(t: org.json.JSONObject) = viewModelScope.launch {
        val s = selection
        if (s.projectId <= 0) { toast("Pick a project first"); return@launch }
        runCatching { Api.applyTemplate(settings, s.projectId, t.optLong("id"), s.roomId) }
            .onSuccess {
                val skipped = it.optInt("skipped")
                toast("📋 Added ${it.optInt("added")} task(s) from ${t.optString("name")}" + if (skipped > 0) " ($skipped already there)" else "")
                loadTasks()
            }
            .onFailure { toast("Couldn't add the template (no signal?): ${it.message}") }
    }

    fun addTask(title: String) = viewModelScope.launch {
        val s = selection
        if (s.projectId <= 0) { toast("Pick a project first"); return@launch }
        runCatching { Api.addTask(settings, s.projectId, s.roomId, title.trim()) }
            .onSuccess { loadTasks() }
            .onFailure { toast("Couldn't add the task (no signal?): ${it.message}") }
    }

    fun setTaskDone(id: Long, done: Boolean) = viewModelScope.launch {
        runCatching { Api.setTaskDone(settings, id, done) }
            .onSuccess { loadTasks() }
            .onFailure { toast("Couldn't update the task (no signal?): ${it.message}") }
    }

    /** Proof photo: queued like any photo, and the server ticks the task off when it lands. Works offline. */
    fun finishTaskWithPhoto(task: org.json.JSONObject, uri: android.net.Uri) = viewModelScope.launch {
        val s = selection
        busy = true
        val f = withContext(Dispatchers.IO) { runCatching { PhotoOutbox.jpegFile(ctx, ImageUtil.decode(ctx, uri, 3200)) }.getOrNull() }
        busy = false
        if (f == null) { toast("Couldn't read that photo"); return@launch }
        photoOutbox.add(f, "after", s.projectId, task.optLong("room_id"), note = "Proof: " + task.optString("title"),
            taskId = task.optLong("id"))
        val i = tasks.indexOfFirst { it.optLong("id") == task.optLong("id") }
        if (i >= 0) tasks[i] = org.json.JSONObject(task.toString()).put("done", 1).put("pending_proof", true)
        refreshOutboxCount()
        sync(announce = true).join()
        loadTasks()
    }

    // ------------------------------------------------------------------ time on site + travel

    var timer by mutableStateOf<org.json.JSONObject?>(null)
    var timeTotals by mutableStateOf<org.json.JSONObject?>(null)

    fun loadTime() = viewModelScope.launch {
        if (!settings.configured) return@launch
        runCatching { Api.myTimer(settings) }.onSuccess { timer = it }
        val pid = selection.projectId
        timeTotals = if (pid > 0) runCatching { Api.timeTotals(settings, pid) }.getOrNull() else null
    }

    fun startTimer(kind: String, odoStart: Double?) = viewModelScope.launch {
        val pid = selection.projectId
        if (pid <= 0) { toast("Pick a project first"); return@launch }
        runCatching { Api.startTimer(settings, pid, kind, odoStart) }
            .onSuccess {
                toast(if (kind == "travel") "🚗 Travel timer started. Eyes on the road." else "🛠 On-site timer started")
                loadTime()
            }
            .onFailure { toast("Couldn't start the timer (no signal?): ${it.message}") }
    }

    fun stopTimer(km: Double?, odoEnd: Double?) = viewModelScope.launch {
        val t = timer ?: return@launch
        runCatching { Api.stopTimer(settings, t.optLong("id"), km, odoEnd) }
            .onSuccess {
                val mins = it.optInt("minutes")
                toast("⏹ Logged ${mins / 60}h ${"%02d".format(mins % 60)}m" + if (it.optDouble("km", 0.0) > 0) " · ${it.optDouble("km")} km" else "")
                loadTime()
            }
            .onFailure { toast("Couldn't stop the timer (no signal?): ${it.message}") }
    }

    // ------------------------------------------------------------------ client sign-off

    fun signOff(name: String, title: String, comment: String, png: ByteArray, markDone: Boolean, done: () -> Unit) =
        viewModelScope.launch {
            val pid = selection.projectId
            if (pid <= 0) { toast("Pick a project first"); return@launch }
            busy = true
            runCatching { Api.signOff(settings, pid, name.trim(), title.trim(), comment.trim(), png, markDone) }
                .onSuccess { toast("✍ Signed by ${name.trim()}. It's in the client report."); refreshTree(); done() }
                .onFailure { toast("Couldn't save the signature (needs signal): ${it.message}") }
            busy = false
        }

    // ------------------------------------------------------------------ duplicate warnings

    /** Ask the server which serials/MACs on the review screen already exist somewhere. Quietly skips offline. */
    fun checkDuplicates() = viewModelScope.launch {
        if (!settings.configured || devices.isEmpty()) return@launch
        val snapshot = devices.toList()
        val hits = runCatching { Api.checkDevices(settings, snapshot.map { it.serial to it.mac }) }.getOrNull() ?: return@launch
        snapshot.forEachIndexed { i, d -> d.seenElsewhere = hits[i].orEmpty() }
    }

    // ------------------------------------------------------------------ photo markup

    /** Photo waiting on the markup screen (content uri as string), and whether to offer markup after each shot. */
    var markupUri by mutableStateOf<String?>(null)
    var markupEveryShot by mutableStateOf(false)

    fun startMarkup(uri: String) { markupUri = uri; screen = Screen.MARKUP }

    /** bmp = finished picture (marked up or not); null = throw the shot away. */
    fun finishMarkup(bmp: android.graphics.Bitmap?) {
        markupUri = null
        screen = Screen.PHOTOS
        if (bmp == null) return
        viewModelScope.launch {
            val f = withContext(Dispatchers.IO) { PhotoOutbox.jpegFile(ctx, bmp) }
            addSitePhotos(listOf(f))
        }
    }
}
