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
import ca.cyberpunkx.mbs.data.ActionQueue
import ca.cyberpunkx.mbs.data.Api
import ca.cyberpunkx.mbs.data.Cleanup
import ca.cyberpunkx.mbs.data.IdMap
import ca.cyberpunkx.mbs.data.LocalCache
import ca.cyberpunkx.mbs.data.SyncEngine
import ca.cyberpunkx.mbs.data.SyncWorker
import ca.cyberpunkx.mbs.data.UploadLog
import ca.cyberpunkx.mbs.data.isOffline
import org.json.JSONObject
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
    private val actions = ActionQueue(app)
    private val ids = IdMap(app)
    private val cache = LocalCache(app)
    private val engine = SyncEngine(app)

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
    val recentUploads = mutableStateListOf<String>().apply { addAll(UploadLog.load(app)) }
    var phase by mutableStateOf("before")
    /** Caption for the next photo(s): "Rack is full" etc. Shows on the client report. */
    var photoNote by mutableStateOf("")

    fun toast(msg: String) { message = msg }

    private fun refreshOutboxCount() {
        outboxCount = engine.pendingCount()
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
        val useRoom = attachScanToRoom && sel.projectId != 0L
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

    /** True when the last try couldn't reach the server. Shown as "📴 Offline" in the top bar. */
    var offline by mutableStateOf(false)
        private set

    /** Push everything queued, then refresh what the screens show. Nothing is lost if the network isn't there:
     *  the background worker picks it up the moment there's signal, even with the app closed. */
    fun sync(announce: Boolean = false) = viewModelScope.launch {
        if (!settings.configured) {
            refreshOutboxCount()
            if (announce) toast("Saved on the phone. Pair with the server in Settings to upload.")
            return@launch
        }
        val r = engine.run()
        offline = r.offline
        lastUploaded = r.lastPhotoName.ifBlank { lastUploaded }
        reloadLocalState()
        if (r.error != null || r.waiting > 0) SyncWorker.kick(ctx)
        if (announce || r.error != null || r.sentAnything || r.parked > 0) {
            val parts = buildList {
                if (r.actions > 0) add("${r.actions} change(s)")
                if (r.batches > 0) add("${r.devices} device(s)" + if (r.dupes > 0) " (⚠ ${r.dupes} already existed: ${r.dupWarnings.firstOrNull() ?: "check the web app"})" else "")
                if (r.photos > 0) add("${r.photos} photo(s)")
                if (r.notes > 0) add("${r.notes} note(s)")
            }
            message = when {
                r.offline -> "📴 Offline. Saved on the phone; ${outboxCount} item(s) upload automatically when there's signal."
                r.error != null -> "Upload paused: ${r.error}. ${outboxCount} item(s) waiting in the outbox."
                r.parked > 0 -> "⚠ ${r.parked} item(s) were refused by the server. See ⚙ Settings → Outbox." +
                    if (parts.isNotEmpty()) " Uploaded " + parts.joinToString(", ") + "." else ""
                parts.isEmpty() -> if (outboxCount > 0) "${outboxCount} item(s) waiting for something created offline" else "Nothing to upload"
                else -> "Uploaded " + parts.joinToString(", ") + if (outboxCount == 0) ". Phone copies deleted. 🧹" else ""
            }
        }
        if (r.sentAnything) { loadTasks(); loadTime(); if (r.notes > 0) loadNotes(); if (r.photos > 0) loadCounts() }
    }

    /** The background worker (or a sync) changed things on disk: re-read them. */
    private fun reloadLocalState() {
        refreshOutboxCount()
        tree = TreeCache.load(ctx)
        val sel = Selection.load(ctx)
        if (sel != selection) select(sel)
        recentUploads.clear(); recentUploads.addAll(UploadLog.load(ctx))
    }

    fun outboxItems() = outbox.all()
    fun photoOutboxItems() = photoOutbox.all()
    fun noteOutboxItems() = noteOutbox.all()
    fun actionItems() = actions.all()

    fun deleteOutbox(id: String) { outbox.remove(id); refreshOutboxCount() }
    fun deletePhotoOutbox(id: String) { photoOutbox.remove(id); refreshOutboxCount() }
    fun deleteNoteOutbox(id: String) { noteOutbox.remove(id); refreshOutboxCount() }
    fun deleteAction(id: String) {
        val a = actions.all().firstOrNull { it.optString("local_id") == id } ?: return
        actions.remove(id)
        if (a.optString("type") == "timer_start" && timer?.optLong("id") == a.optLong("temp_id")) saveTimer(null)
        if (a.optString("type") == "create") refreshTree()
        refreshOutboxCount(); loadTasks()
    }

    /** Try the refused ones again (after an admin fixed access, say). */
    fun retryParked() {
        actions.clearErrors(); outbox.clearErrors(); photoOutbox.clearErrors(); noteOutbox.clearErrors()
        sync(announce = true)
    }

    /** Settings → 🧹 Clear phone data. Never touches what hasn't uploaded yet. */
    fun wipePhoneCopies() {
        Cleanup.wipeCopies(ctx)
        recentUploads.clear()
        tasks.clear(); notes.clear(); templates.clear()
        toast(if (outboxCount > 0) "🧹 Cleared. Kept $outboxCount item(s) that haven't uploaded yet." else "🧹 Cleared. Nothing of yours is left on this phone but the pairing.")
    }

    // ------------------------------------------------------------------ sites & photos

    fun refreshTree() = viewModelScope.launch {
        if (!settings.configured) return@launch
        runCatching { Api.tree(settings) }
            .onSuccess { json ->
                offline = false
                TreeCache.save(ctx, TreeCache.withPending(json, actions.all(), ids))
                tree = TreeCache.load(ctx); fixSelection()
            }
            .onFailure { offline = it.isOffline(); if (!offline) toast("Couldn't load clients (${it.message}). Showing the last saved list.") }
        if (selection.projectId > 0) loadCounts()
    }

    private fun fixSelection() {
        val s = selection
        val c = tree.firstOrNull { it.id == ids.current(s.clientId) }
        val site = c?.sites?.firstOrNull { it.id == ids.current(s.siteId) }
        val p = site?.projects?.firstOrNull { it.id == ids.current(s.projectId) }
        val r = site?.rooms?.firstOrNull { it.id == ids.current(s.roomId) }
        select(Selection(c?.id ?: 0, site?.id ?: 0, p?.id ?: 0, r?.id ?: 0))
    }

    fun select(s: Selection) {
        val changed = s.projectId != selection.projectId
        selection = s
        Selection.save(ctx, s)
        if (s.projectId > 0) loadCounts() else photoCounts.clear()
        if (changed) { loadTasks(); loadTime() }
    }

    fun loadCounts() = viewModelScope.launch {
        val pid = selection.projectId
        if (pid <= 0 || !settings.configured) return@launch
        runCatching { Api.photoCounts(settings, pid) }.onSuccess { photoCounts.clear(); photoCounts.putAll(it) }
    }

    /**
     * Create a client/site/project/room and select it. kind = clients|sites|projects|rooms.
     * Online: straight away (so "name already exists" shows now). No signal: made on the phone with a
     * temporary id, usable at once, and created on the server when the outbox syncs.
     */
    fun create(kind: String, name: String) = viewModelScope.launch {
        if (!settings.configured) { toast("Pair with the server first (Settings)"); return@launch }
        val s = selection
        val parent: Long = when (kind) {
            "clients" -> 0L
            "sites" -> s.clientId
            else -> s.siteId
        }
        if (kind != "clients" && parent == 0L) { toast("Pick the ${if (kind == "sites") "client" else "site"} first"); return@launch }
        val clean = name.trim()
        busy = true
        try {
            val id = if (parent < 0) null else try {
                Api.create(settings, kind, clean, parent.takeIf { it > 0 })
            } catch (e: Exception) {
                if (!e.isOffline()) throw e
                null
            }
            val newId = if (id != null) {
                TreeCache.save(ctx, TreeCache.withPending(Api.tree(settings), actions.all(), ids))
                id
            } else {
                val temp = ids.newTemp()
                actions.add("create", JSONObject().put("kind", kind).put("name", clean).put("parent_id", parent).put("temp_id", temp))
                TreeCache.save(ctx, TreeCache.addLocal(TreeCache.raw(ctx), kind, temp, clean, parent))
                refreshOutboxCount()
                SyncWorker.kick(ctx)
                toast("📴 Saved on the phone. \"$clean\" is created on the server when there's signal.")
                temp
            }
            tree = TreeCache.load(ctx)
            select(when (kind) {
                "clients" -> Selection(clientId = newId)
                "sites" -> s.copy(siteId = newId, projectId = 0, roomId = 0)
                "projects" -> s.copy(projectId = newId)
                else -> s.copy(roomId = newId)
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
        if (s.projectId == 0L) { toast("Pick a client, site and project first"); files.forEach { it.delete() }; return }
        val note = photoNote.trim()
        files.forEach { photoOutbox.add(it, phase, s.projectId, s.roomId, note = note) }
        if (note.isNotEmpty() && files.isNotEmpty()) { photoNote = ""; toast("📌 Note attached to ${files.size} photo(s)") }
        refreshOutboxCount()
        sync(announce = true)
    }

    /** Decode + shrink one at a time (ten 50 MP photos at once is how apps die). Our own camera
     *  originals are deleted right after: the outbox keeps the only (smaller) copy until it uploads. */
    fun addSiteUris(uris: List<android.net.Uri>) = viewModelScope.launch {
        if (selection.projectId == 0L) { toast("Pick a client, site and project first"); return@launch }
        busy = true
        val files = withContext(Dispatchers.IO) {
            uris.mapNotNull { u ->
                runCatching { PhotoOutbox.jpegFile(ctx, ImageUtil.decode(ctx, u, 3200)) }.getOrNull()
                    .also { ImageUtil.deleteOwnShot(ctx, u) }
            }
        }
        busy = false
        if (files.size < uris.size) toast("${uris.size - files.size} photo(s) couldn't be read")
        addSitePhotos(files)
    }

    // ------------------------------------------------------------------ notes

    val notes = mutableStateListOf<JSONObject>()

    fun loadNotes() = viewModelScope.launch {
        val pid = selection.projectId
        val real = ids.resolve(pid)
        val fresh = if (real != null && real > 0 && settings.configured) {
            runCatching { Api.notes(settings, real) }.onSuccess { cache.putList("notes_$real", it); offline = false }
                .onFailure { offline = it.isOffline() }.getOrNull()
        } else null
        val base = fresh ?: real?.let { cache.getList("notes_$it") }.orEmpty()
        val pending = noteOutbox.all().filter { ids.current(it.optLong("project_id")) == ids.current(pid) }.map {
            JSONObject().put("id", 0).put("text", it.optString("text")).put("room_id", it.optLong("room_id"))
                .put("source", it.optString("source")).put("updated_at", "⏳ waiting to upload")
        }
        notes.clear()
        notes.addAll(pending + base.filterNot { b -> noteOutbox.all().any { it.optLong("server_id") == b.optLong("id") && b.optLong("id") > 0 } })
    }

    fun saveNote(text: String, serverId: Long = 0) {
        val s = selection
        if (s.projectId == 0L) { toast("Pick a project first"); return }
        if (text.isBlank()) return
        noteOutbox.add(NoteOutbox.note(text.trim(), s.projectId, s.roomId, settings.deviceName, serverId))
        refreshOutboxCount()
        loadNotes()
        viewModelScope.launch { sync(announce = true).join(); loadNotes() }
    }

    // ------------------------------------------------------------------ tasks (work offline: queued + shown at once)

    val tasks = mutableStateListOf<JSONObject>()
    val templates = mutableStateListOf<JSONObject>()
    var tasksError by mutableStateOf<String?>(null)

    fun loadTasks() = viewModelScope.launch {
        val pid = selection.projectId
        if (pid == 0L) { tasks.clear(); return@launch }
        val real = ids.resolve(pid)
        var fresh: List<JSONObject>? = null
        if (real != null && real > 0 && settings.configured) {
            runCatching { Api.tasks(settings, real) }
                .onSuccess { fresh = it; cache.putList("tasks_$real", it); tasksError = null; offline = false }
                .onFailure { offline = it.isOffline(); tasksError = if (offline) null else "Can't load tasks: ${it.message}" }
            runCatching { Api.templates(settings) }.onSuccess { templates.clear(); templates.addAll(it); cache.putList("templates", it) }
        }
        if (templates.isEmpty()) cache.getList("templates")?.let { templates.addAll(it) }
        val base = fresh ?: real?.let { cache.getList("tasks_$it") }.orEmpty()
        tasks.clear()
        tasks.addAll(withPendingTasks(base, pid))
    }

    /** Server list (or the saved copy) + what was added/ticked on the phone and hasn't synced yet. */
    private fun withPendingTasks(base: List<JSONObject>, pid: Long): List<JSONObject> {
        val list = base.map { JSONObject(it.toString()) }.toMutableList()
        for (a in actions.all()) when (a.optString("type")) {
            "task_add" -> if (ids.current(a.optLong("project_id")) == ids.current(pid) && ids.resolve(a.optLong("temp_id")) == null)
                list.add(JSONObject().put("id", a.optLong("temp_id")).put("title", a.optString("title"))
                    .put("room_id", a.optLong("room_id")).put("done", if (a.optBoolean("done")) 1 else 0).put("pending", true))
            "task_done" -> list.firstOrNull { ids.current(it.optLong("id")) == ids.current(a.optLong("task_id")) }
                ?.put("done", if (a.optBoolean("done")) 1 else 0)?.put("pending", true)
        }
        for (p in photoOutbox.all()) if (p.optLong("task_id") != 0L)
            list.firstOrNull { ids.current(it.optLong("id")) == ids.current(p.optLong("task_id")) }?.put("done", 1)?.put("pending_proof", true)
        return list
    }

    private fun queue(type: String, fields: JSONObject) {
        actions.add(type, fields)
        refreshOutboxCount()
    }

    /** Checklist templates are added on the phone as plain tasks, so they work offline too
     *  (same rule as the server: a title already in that room isn't added twice). */
    fun applyTemplate(t: JSONObject) {
        val s = selection
        if (s.projectId == 0L) { toast("Pick a project first"); return }
        val have = tasks.map { it.optString("title").lowercase() to ids.current(it.optLong("room_id")) }.toSet()
        val items = t.optJSONArray("tasks")?.let { a -> (0 until a.length()).map { a.optString(it) } }.orEmpty()
            .map { it.trim() }.filter { it.isNotEmpty() }
        val fresh = items.filter { (it.lowercase() to ids.current(s.roomId)) !in have }
        fresh.forEach { title ->
            queue("task_add", JSONObject().put("project_id", s.projectId).put("room_id", s.roomId).put("title", title).put("temp_id", ids.newTemp()))
        }
        val skipped = items.size - fresh.size
        toast("📋 Added ${fresh.size} task(s) from ${t.optString("name")}" + if (skipped > 0) " ($skipped already there)" else "")
        loadTasks()
        sync()
    }

    fun addTask(title: String) {
        val s = selection
        if (s.projectId == 0L) { toast("Pick a project first"); return }
        if (title.isBlank()) return
        queue("task_add", JSONObject().put("project_id", s.projectId).put("room_id", s.roomId).put("title", title.trim()).put("temp_id", ids.newTemp()))
        loadTasks()
        sync()
    }

    fun setTaskDone(id: Long, done: Boolean) {
        // Ticking a task that only exists on the phone: just update its queued "add"
        val pendingAdd = actions.all().firstOrNull { it.optString("type") == "task_add" && it.optLong("temp_id") == id && ids.resolve(id) == null }
        if (pendingAdd != null) actions.update(pendingAdd.optString("local_id")) { it.put("done", done) }
        else queue("task_done", JSONObject().put("task_id", id).put("done", done))
        refreshOutboxCount()
        loadTasks()
        sync()
    }

    /** Proof photo: queued like any photo, and the server ticks the task off when it lands. Works offline. */
    fun finishTaskWithPhoto(task: JSONObject, uri: android.net.Uri) = viewModelScope.launch {
        val s = selection
        busy = true
        val f = withContext(Dispatchers.IO) {
            runCatching { PhotoOutbox.jpegFile(ctx, ImageUtil.decode(ctx, uri, 3200)) }.getOrNull().also { ImageUtil.deleteOwnShot(ctx, uri) }
        }
        busy = false
        if (f == null) { toast("Couldn't read that photo"); return@launch }
        photoOutbox.add(f, "after", s.projectId, task.optLong("room_id"), note = "Proof: " + task.optString("title"),
            taskId = task.optLong("id"))
        refreshOutboxCount()
        loadTasks()
        sync(announce = true)
    }

    // ------------------------------------------------------------------ time on site + travel (works offline)

    var timer by mutableStateOf<JSONObject?>(null)
        private set
    var timeTotals by mutableStateOf<JSONObject?>(null)

    private fun saveTimer(t: JSONObject?) { timer = t; cache.put("timer", t?.toString()) }

    private fun pendingTimerActions() = actions.all().any { it.optString("type").startsWith("timer") && !it.has("error") }

    fun loadTime() = viewModelScope.launch {
        if (!settings.configured) return@launch
        // While timer changes are still queued, the phone knows better than the server.
        if (pendingTimerActions()) {
            timer = cache.get("timer")?.let { runCatching { JSONObject(it) }.getOrNull() }
        } else {
            runCatching { Api.myTimer(settings) }
                .onSuccess { saveTimer(it); offline = false }
                .onFailure { offline = it.isOffline(); timer = cache.get("timer")?.let { c -> runCatching { JSONObject(c) }.getOrNull() } }
        }
        val real = ids.resolve(selection.projectId)
        timeTotals = if (real != null && real > 0) {
            val online = runCatching { Api.timeTotals(settings, real) }.getOrNull()
            if (online != null) cache.put("time_$real", online.toString())
            online ?: cache.get("time_$real")?.let { runCatching { JSONObject(it) }.getOrNull() }
        } else null
    }

    fun startTimer(kind: String, odoStart: Double?) {
        val s = selection
        if (s.projectId == 0L) { toast("Pick a project first"); return }
        val now = System.currentTimeMillis()
        val temp = ids.newTemp()
        queue("timer_start", JSONObject().put("project_id", s.projectId).put("kind", kind).put("at", now)
            .put("day", java.time.LocalDate.now().toString()).put("temp_id", temp).apply { if (odoStart != null) put("odo_start", odoStart) })
        saveTimer(JSONObject().put("id", temp).put("project_id", s.projectId).put("kind", kind)
            .put("started_at", java.time.Instant.ofEpochMilli(now).toString()).put("project", s.label(tree)).put("pending", true)
            .apply { if (odoStart != null) put("odo_start", odoStart) })
        toast(if (kind == "travel") "🚗 Travel timer started. Eyes on the road." else "🛠 On-site timer started")
        sync()
    }

    fun stopTimer(km: Double?, odoEnd: Double?) {
        val t = timer ?: return
        val now = System.currentTimeMillis()
        queue("timer_stop", JSONObject().put("entry_id", t.optLong("id")).put("at", now)
            .apply { if (km != null) put("km", km); if (odoEnd != null) put("odo_end", odoEnd) })
        val started = runCatching { java.time.OffsetDateTime.parse(t.optString("started_at")).toInstant().toEpochMilli() }
            .recoverCatching { java.time.Instant.parse(t.optString("started_at")).toEpochMilli() }.getOrNull()
        val mins = if (started != null) ((now - started) / 60_000).toInt() else 0
        val dist = km ?: if (odoEnd != null && t.has("odo_start")) odoEnd - t.optDouble("odo_start") else null
        saveTimer(null)
        toast("⏹ Logged ${mins / 60}h ${"%02d".format(mins % 60)}m" + if (dist != null && dist > 0) " · ${"%.1f".format(dist)} km" else "")
        sync()
    }

    // ------------------------------------------------------------------ client sign-off (works offline)

    fun signOff(name: String, title: String, comment: String, png: ByteArray, markDone: Boolean, done: () -> Unit) {
        val pid = selection.projectId
        if (pid == 0L) { toast("Pick a project first"); return }
        val f = File(actions.signDir, "${java.util.UUID.randomUUID()}.png").apply { writeBytes(png) }
        queue("signoff", JSONObject().put("project_id", pid).put("name", name.trim()).put("title", title.trim())
            .put("comment", comment.trim()).put("mark_done", markDone).put("file", f.absolutePath))
        toast("✍ Signed by ${name.trim()}. It goes into the client report as soon as it uploads.")
        done()
        sync()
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
        markupUri?.let { ImageUtil.deleteOwnShot(ctx, android.net.Uri.parse(it)) }
        markupUri = null
        screen = Screen.PHOTOS
        if (bmp == null) return
        viewModelScope.launch {
            val f = withContext(Dispatchers.IO) { PhotoOutbox.jpegFile(ctx, bmp) }
            addSitePhotos(listOf(f))
        }
    }

    // Last on purpose: everything above is initialised before the first background-sync callback can land.
    init {
        refreshOutboxCount()
        SyncWorker.schedulePeriodic(app)
        if (outboxCount > 0) SyncWorker.kick(app)
        // The background worker uploaded something while we were looking: show it.
        viewModelScope.launch {
            androidx.work.WorkManager.getInstance(app).getWorkInfosForUniqueWorkFlow("dtt-sync").collect { infos ->
                if (infos.any { it.state.isFinished }) reloadLocalState()
            }
        }
    }
}
