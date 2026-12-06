package ca.cyberpunkx.mbs.data

import android.content.Context
import android.graphics.Bitmap
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

/**
 * Photos waiting to upload. Each entry = a JPEG in filesDir/photo-outbox plus metadata.
 * phase: before | after | label. Label photos may wait for their scan batch to get a batch_id.
 */
class PhotoOutbox(ctx: Context) {
    private val dir = File(ctx.filesDir, "photo-outbox").apply { mkdirs() }
    private val index = File(dir, "index.json")

    @Synchronized
    fun all(): List<JSONObject> = runCatching {
        if (!index.exists()) return emptyList()
        val a = JSONArray(index.readText())
        (0 until a.length()).map { a.getJSONObject(it) }
    }.getOrDefault(emptyList())

    @Synchronized
    fun add(jpeg: File, phase: String, projectId: Long, roomId: Long, batchId: Long = 0, batchLocalId: String = "", note: String = "", taskId: Long = 0): JSONObject {
        val id = UUID.randomUUID().toString()
        val dest = File(dir, "$id.jpg")
        if (!jpeg.renameTo(dest)) { jpeg.copyTo(dest, overwrite = true); jpeg.delete() }
        val o = JSONObject().put("id", id).put("file", dest.absolutePath).put("phase", phase)
            .put("project_id", projectId).put("room_id", roomId).put("batch_id", batchId)
            .put("batch_local_id", batchLocalId).put("taken", System.currentTimeMillis()).put("note", note).put("task_id", taskId)
        write(all() + o)
        return o
    }

    /** A queued scan batch finally reached the server: give its label photos the real batch id. */
    @Synchronized
    fun assignBatch(batchLocalId: String, batchId: Long) {
        write(all().map { if (it.optString("batch_local_id") == batchLocalId) it.put("batch_id", batchId) else it })
    }

    @Synchronized
    fun remove(id: String) {
        all().firstOrNull { it.optString("id") == id }?.let { File(it.optString("file")).delete() }
        write(all().filterNot { it.optString("id") == id })
    }

    /** Server refused it for good (deleted project, no access): stop retrying, keep it for the user to see. */
    @Synchronized
    fun markError(id: String, error: String) =
        write(all().map { if (it.optString("id") == id) it.put("error", error) else it })

    @Synchronized
    fun clearErrors() = write(all().map { it.apply { remove("error") } })

    private fun write(list: List<JSONObject>) {
        val tmp = File(dir, "index.json.tmp")
        tmp.writeText(JSONArray(list).toString())
        tmp.renameTo(index)
    }

    companion object {
        /** Save a bitmap as a JPEG temp file (downscaled to keep uploads quick on bad Wi-Fi). */
        fun jpegFile(ctx: Context, bmp: Bitmap, maxSide: Int = 3200): File {
            val scale = minOf(1f, maxSide.toFloat() / maxOf(bmp.width, bmp.height))
            val b = if (scale < 1f) Bitmap.createScaledBitmap(bmp, (bmp.width * scale).toInt(), (bmp.height * scale).toInt(), true) else bmp
            val f = File(ctx.cacheDir, "shot-${UUID.randomUUID()}.jpg")
            f.outputStream().use { b.compress(Bitmap.CompressFormat.JPEG, 85, it) }
            return f
        }
    }
}
