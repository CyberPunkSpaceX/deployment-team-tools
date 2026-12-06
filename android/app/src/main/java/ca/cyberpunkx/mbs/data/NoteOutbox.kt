package ca.cyberpunkx.mbs.data

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

/** Notes waiting to reach the server. Dictated in a basement with no signal? Still saved. */
class NoteOutbox(ctx: Context) {
    private val file = File(ctx.filesDir, "note-outbox.json")

    @Synchronized
    fun all(): List<JSONObject> = runCatching {
        if (!file.exists()) return emptyList()
        val a = JSONArray(file.readText())
        (0 until a.length()).map { a.getJSONObject(it) }
    }.getOrDefault(emptyList())

    @Synchronized
    fun add(n: JSONObject) = write(all() + n)

    @Synchronized
    fun remove(localId: String) = write(all().filterNot { it.optString("local_id") == localId })

    /** Server refused it for good (deleted project, no access): stop retrying, keep it for the user to see. */
    @Synchronized
    fun markError(id: String, error: String) =
        write(all().map { if (it.optString("local_id") == id) it.put("error", error) else it })

    @Synchronized
    fun clearErrors() = write(all().map { it.apply { remove("error") } })

    private fun write(list: List<JSONObject>) {
        val tmp = File(file.parentFile, "note-outbox.json.tmp")
        tmp.writeText(JSONArray(list).toString())
        tmp.renameTo(file)
    }

    companion object {
        fun note(text: String, projectId: Long, roomId: Long, source: String, serverId: Long = 0): JSONObject =
            JSONObject().put("local_id", UUID.randomUUID().toString()).put("text", text)
                .put("project_id", projectId).put("room_id", roomId).put("source", source)
                .put("server_id", serverId).put("created", System.currentTimeMillis())
    }
}
