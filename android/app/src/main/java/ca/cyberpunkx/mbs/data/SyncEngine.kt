package ca.cyberpunkx.mbs.data

import android.content.Context
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.io.File

data class SyncReport(
    val actions: Int = 0,
    val batches: Int = 0,
    val devices: Int = 0,
    val dupes: Int = 0,
    val dupWarnings: List<String> = emptyList(),
    val photos: Int = 0,
    val notes: Int = 0,
    /** Refused by the server for good; kept in the outbox with the reason. */
    val parked: Int = 0,
    val waiting: Int = 0,
    val error: String? = null,
    val offline: Boolean = false,
    val lastPhotoName: String = "",
) {
    val sentAnything get() = actions + batches + photos + notes > 0
}

/**
 * Uploads everything the phone queued, oldest first, and deletes each local copy the moment the server
 * confirms it. Used by the app (Sync now) and by [SyncWorker] in the background when signal comes back.
 *
 * Order: actions (new rooms/projects/tasks/timers/sign-offs) → scan batches → photos → notes,
 * because later things can point at earlier ones (a photo in a room that was created offline).
 */
class SyncEngine(private val ctx: Context) {
    private val actions = ActionQueue(ctx)
    private val outbox = Outbox(ctx)
    private val photoOutbox = PhotoOutbox(ctx)
    private val noteOutbox = NoteOutbox(ctx)
    private val ids = IdMap(ctx)
    private val cache = LocalCache(ctx)

    fun pendingCount(): Int = actions.all().size + outbox.all().size + photoOutbox.all().size + noteOutbox.all().size

    suspend fun run(): SyncReport = LOCK.withLock { runLocked() }

    private suspend fun runLocked(): SyncReport {
        val s = Settings.load(ctx)
        if (!s.configured) return SyncReport(error = "Not paired", waiting = pendingCount())
        var r = SyncReport()
        var stop: Throwable? = null

        fun fail(e: Throwable, park: () -> Unit): Boolean {
            if (e is ApiException && e.permanent) { park(); r = r.copy(parked = r.parked + 1); return false }
            stop = e
            return true
        }

        // 1. actions
        for (a in actions.all()) {
            if (a.has("error")) continue
            val id = a.optString("local_id")
            try {
                if (!sendAction(s, a)) { r = r.copy(waiting = r.waiting + 1); continue }
                actions.remove(id)
                r = r.copy(actions = r.actions + 1)
                UploadLog.add(ctx, ActionQueue.describe(a))
            } catch (e: Exception) {
                if (fail(e) { actions.markError(id, e.message ?: "refused") }) break
            }
        }
        // 2. scan batches
        if (stop == null) for (b in outbox.all()) {
            if (b.has("error")) continue
            val id = b.optString("local_id")
            val pid = ids.resolve(b.optLong("project_id"))
            val rid = ids.resolve(b.optLong("room_id"))
            if (pid == null || rid == null) { r = r.copy(waiting = r.waiting + 1); continue }
            try {
                val body = JSONObject(b.toString())
                if (pid > 0) body.put("project_id", pid) else body.remove("project_id")
                if (rid > 0) body.put("room_id", rid) else body.remove("room_id")
                val res = Api.send(s, body)
                photoOutbox.assignBatch(id, res.batchId)
                outbox.remove(id)
                r = r.copy(batches = r.batches + 1, devices = r.devices + res.count, dupes = r.dupes + res.duplicates,
                    dupWarnings = r.dupWarnings + res.warnings)
                UploadLog.add(ctx, "📦 ${res.count} scanned device(s)")
            } catch (e: Exception) {
                if (fail(e) { outbox.markError(id, e.message ?: "refused") }) break
            }
        }
        // 3. photos (the JPEG is deleted from the phone as soon as the server has it)
        if (stop == null) for (p in photoOutbox.all()) {
            if (p.has("error")) continue
            val id = p.optString("id")
            if (p.optString("phase") == "label" && p.optLong("batch_id") == 0L) { r = r.copy(waiting = r.waiting + 1); continue }
            val pid = ids.resolve(p.optLong("project_id"))
            val rid = ids.resolve(p.optLong("room_id"))
            val tid = ids.resolve(p.optLong("task_id"))
            if (pid == null || rid == null || tid == null) { r = r.copy(waiting = r.waiting + 1); continue }
            val f = File(p.optString("file"))
            if (!f.exists()) { photoOutbox.remove(id); continue }    // nothing left to send
            try {
                val name = Api.uploadPhoto(s, f, p.optString("phase"), pid, rid, p.optLong("batch_id"), p.optLong("taken"),
                    p.optString("note"), tid, ref = id)
                photoOutbox.remove(id)
                r = r.copy(photos = r.photos + 1, lastPhotoName = name)
                UploadLog.add(ctx, "📷 " + name.ifBlank { p.optString("phase") + " photo" })
            } catch (e: Exception) {
                if (fail(e) { photoOutbox.markError(id, e.message ?: "refused") }) break
            }
        }
        // 4. notes
        if (stop == null) for (n in noteOutbox.all()) {
            if (n.has("error")) continue
            val id = n.optString("local_id")
            val pid = ids.resolve(n.optLong("project_id"))
            val rid = ids.resolve(n.optLong("room_id"))
            if (pid == null || rid == null) { r = r.copy(waiting = r.waiting + 1); continue }
            try {
                Api.saveNote(s, JSONObject(n.toString()).put("project_id", pid).put("room_id", rid))
                noteOutbox.remove(id)
                r = r.copy(notes = r.notes + 1)
                UploadLog.add(ctx, "📝 " + n.optString("text").take(50))
            } catch (e: Exception) {
                if (fail(e) { noteOutbox.markError(id, e.message ?: "refused") }) break
            }
        }

        remapLocalState()
        if (stop == null) {
            refreshCaches(s)
            if (pendingCount() == 0) ids.clear()
            Cleanup.afterSync(ctx, photoOutbox.all(), actions.all())
        }
        val e = stop
        return r.copy(error = e?.message, offline = e?.isOffline() == true)
    }

    /** true = sent; false = waits for something created earlier that hasn't reached the server yet. */
    private suspend fun sendAction(s: Settings, a: JSONObject): Boolean {
        val ref = a.optString("local_id")
        fun res(key: String) = ids.resolve(a.optLong(key))
        when (a.optString("type")) {
            "create" -> {
                val kind = a.optString("kind")
                val parent = if (kind == "clients") 0L else res("parent_id") ?: return false
                val id = Api.create(s, kind, a.optString("name"), parent.takeIf { it > 0 }, ref)
                ids.put(a.optLong("temp_id"), id)
            }
            "task_add" -> {
                val pid = res("project_id") ?: return false
                val rid = res("room_id") ?: return false
                val t = Api.addTask(s, pid, rid, a.optString("title"), ref, a.optBoolean("done"))
                ids.put(a.optLong("temp_id"), t.getLong("id"))
            }
            "task_done" -> {
                val tid = res("task_id") ?: return false
                Api.setTaskDone(s, tid, a.optBoolean("done"))
            }
            "template" -> {
                val pid = res("project_id") ?: return false
                val rid = res("room_id") ?: return false
                Api.applyTemplate(s, pid, a.optLong("template_id"), rid, ref)
            }
            "timer_start" -> {
                val pid = res("project_id") ?: return false
                val odo = if (a.has("odo_start")) a.optDouble("odo_start") else null
                val e = Api.startTimer(s, pid, a.optString("kind"), odo, a.optLong("at"), a.optString("day"), ref)
                ids.put(a.optLong("temp_id"), e.getLong("id"))
            }
            "timer_stop" -> {
                val eid = res("entry_id") ?: return false
                val km = if (a.has("km")) a.optDouble("km") else null
                val odo = if (a.has("odo_end")) a.optDouble("odo_end") else null
                Api.stopTimer(s, eid, km, odo, a.optLong("at"), ref)
            }
            "signoff" -> {
                val pid = res("project_id") ?: return false
                val png = File(a.optString("file")).takeIf { it.exists() }?.readBytes()
                    ?: throw ApiException("The signature image is missing on the phone", 410)
                Api.signOff(s, pid, a.optString("name"), a.optString("title"), a.optString("comment"), png,
                    a.optBoolean("mark_done"), ref)
            }
            else -> throw ApiException("Unknown queued action ${a.optString("type")}", 400)
        }
        return true
    }

    /** Things picked while offline (temp ids) now have real ids: point the app at the real ones. */
    private fun remapLocalState() {
        val sel = Selection.load(ctx)
        val fixed = Selection(ids.current(sel.clientId), ids.current(sel.siteId), ids.current(sel.projectId), ids.current(sel.roomId))
        if (fixed != sel) Selection.save(ctx, fixed)
        cache.get("timer")?.let { raw ->
            runCatching { JSONObject(raw) }.getOrNull()?.let { t ->
                val real = ids.current(t.optLong("id"))
                if (real != t.optLong("id")) cache.put("timer", t.put("id", real).put("project_id", ids.current(t.optLong("project_id"))).toString())
            }
        }
    }

    /** Online and caught up: refresh the offline copies for the project the phone is working on. */
    private suspend fun refreshCaches(s: Settings) {
        runCatching { Api.tree(s) }.onSuccess { json -> TreeCache.save(ctx, TreeCache.withPending(json, actions.all(), ids)) }
        runCatching { Api.templates(s) }.onSuccess { cache.putList("templates", it) }
        if (actions.all().none { it.optString("type").startsWith("timer") }) {
            runCatching { Api.myTimer(s) }.onSuccess { cache.put("timer", it?.toString()) }
        }
        val pid = Selection.load(ctx).projectId
        if (pid > 0) {
            runCatching { Api.tasks(s, pid) }.onSuccess { cache.putList("tasks_$pid", it) }
            runCatching { Api.notes(s, pid) }.onSuccess { cache.putList("notes_$pid", it) }
            runCatching { Api.timeTotals(s, pid) }.onSuccess { cache.put("time_$pid", it.toString()) }
        }
    }

    companion object {
        /** One sync at a time, whether the app or the background worker started it. */
        val LOCK = Mutex()
    }
}

/** Nothing worth keeping stays on the phone. */
object Cleanup {
    private const val GRACE_MS = 15 * 60_000L   // a photo that is still being taken / marked up

    /**
     * After a successful sync: delete camera originals and temp files (the outbox keeps its own
     * downscaled copy until upload), downloaded update APKs, and anything orphaned by a crash.
     */
    fun afterSync(ctx: Context, photos: List<JSONObject>, actions: List<JSONObject>) {
        val old = System.currentTimeMillis() - GRACE_MS
        fun sweep(dir: File, keep: Set<String> = emptySet(), olderThan: Long = old) =
            dir.listFiles()?.forEach { f -> if (f.isFile && f.absolutePath !in keep && f.lastModified() < olderThan) f.delete() }
        sweep(File(ctx.cacheDir, "shots"))
        sweep(File(ctx.cacheDir, "update"))
        ctx.cacheDir.listFiles { f -> f.name.startsWith("shot-") && f.name.endsWith(".jpg") }?.forEach { if (it.lastModified() < old) it.delete() }
        val photoDir = File(ctx.filesDir, "photo-outbox")
        sweep(photoDir, photos.map { it.optString("file") }.toSet() + File(photoDir, "index.json").absolutePath)
        sweep(File(ctx.filesDir, "signoffs"), actions.map { it.optString("file") }.filter { it.isNotBlank() }.toSet())
    }

    /** Settings → Clear phone data: everything except what hasn't uploaded yet and the pairing itself. */
    fun wipeCopies(ctx: Context) {
        LocalCache(ctx).wipe()
        UploadLog.clear(ctx)
        File(ctx.cacheDir, "shots").deleteRecursively()
        File(ctx.cacheDir, "update").deleteRecursively()
        ctx.cacheDir.listFiles { f -> f.name.startsWith("shot-") }?.forEach { it.delete() }
    }
}
