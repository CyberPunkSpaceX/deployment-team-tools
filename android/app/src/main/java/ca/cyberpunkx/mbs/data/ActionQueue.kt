package ca.cyberpunkx.mbs.data

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

/**
 * Everything else the phone can do offline, in the order it was done:
 *   create      kind (clients|sites|projects|rooms), name, parent_id, temp_id
 *   task_add    project_id, room_id, title, temp_id
 *   task_done   task_id, done
 *   template    project_id, template_id, room_id, name
 *   timer_start project_id, kind, day, odo_start, at, temp_id
 *   timer_stop  entry_id, km, odo_end, at
 *   signoff     project_id, name, title, comment, mark_done, file (PNG on the phone until it lands)
 * Ids may be temp (negative) ids from [IdMap]; they're resolved just before sending.
 */
class ActionQueue(ctx: Context) {
    private val file = File(ctx.filesDir, "action-outbox.json")
    val signDir = File(ctx.filesDir, "signoffs").apply { mkdirs() }

    @Synchronized
    fun all(): List<JSONObject> = runCatching {
        if (!file.exists()) return emptyList()
        val a = JSONArray(file.readText())
        (0 until a.length()).map { a.getJSONObject(it) }
    }.getOrDefault(emptyList())

    @Synchronized
    fun add(type: String, fields: JSONObject): JSONObject {
        val o = JSONObject(fields.toString()).put("local_id", UUID.randomUUID().toString()).put("type", type)
            .put("created", System.currentTimeMillis())
        write(all() + o)
        return o
    }

    @Synchronized
    fun remove(localId: String) {
        all().firstOrNull { it.optString("local_id") == localId }?.optString("file")?.takeIf { it.isNotBlank() }
            ?.let { File(it).delete() }
        write(all().filterNot { it.optString("local_id") == localId })
    }

    /** Change a queued action in place (keeps its spot in the line). */
    @Synchronized
    fun update(localId: String, f: (JSONObject) -> JSONObject) =
        write(all().map { if (it.optString("local_id") == localId) f(it) else it })

    /** The server refused it for good: keep it visible in the outbox (user decides) but stop retrying. */
    @Synchronized
    fun markError(localId: String, error: String) =
        write(all().map { if (it.optString("local_id") == localId) it.put("error", error) else it })

    @Synchronized
    fun clearErrors() = write(all().map { it.apply { remove("error") } })

    private fun write(list: List<JSONObject>) {
        val tmp = File(file.parentFile, "action-outbox.json.tmp")
        tmp.writeText(JSONArray(list).toString())
        tmp.renameTo(file)
    }

    companion object {
        fun describe(a: JSONObject): String = when (a.optString("type")) {
            "create" -> "➕ New ${a.optString("kind").removeSuffix("s")}: ${a.optString("name")}"
            "task_add" -> "☑ New task: ${a.optString("title").take(50)}"
            "task_done" -> if (a.optBoolean("done")) "✔ Task ticked off" else "↩ Task re-opened"
            "template" -> "📋 Checklist: ${a.optString("name")}"
            "timer_start" -> if (a.optString("kind") == "travel") "🚗 Travel timer started" else "🛠 On-site timer started"
            "timer_stop" -> "⏹ Timer stopped" + if (a.optDouble("km", 0.0) > 0) " · ${a.optDouble("km")} km" else ""
            "signoff" -> "✍ Sign-off by ${a.optString("name")}"
            else -> a.optString("type")
        }
    }
}
