package ca.cyberpunkx.mbs.data

import android.content.Context
import ca.cyberpunkx.mbs.scan.Device
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Batches waiting to reach the server. Stored as one JSON file so a dead Wi-Fi
 * closet doesn't eat your morning's work.
 */
class Outbox(ctx: Context) {
    private val file = File(ctx.filesDir, "outbox.json")

    @Synchronized
    fun all(): List<JSONObject> = runCatching {
        if (!file.exists()) return emptyList()
        val arr = JSONArray(file.readText())
        (0 until arr.length()).map { arr.getJSONObject(it) }
    }.getOrDefault(emptyList())

    @Synchronized
    fun add(batch: JSONObject) = write(all() + batch)

    @Synchronized
    fun remove(id: String) = write(all().filterNot { it.optString("local_id") == id })

    /** Server refused it for good (deleted project, no access): stop retrying, keep it for the user to see. */
    @Synchronized
    fun markError(id: String, error: String) =
        write(all().map { if (it.optString("local_id") == id) it.put("error", error) else it })

    @Synchronized
    fun clearErrors() = write(all().map { it.apply { remove("error") } })

    private fun write(list: List<JSONObject>) {
        val tmp = File(file.parentFile, "outbox.json.tmp")
        tmp.writeText(JSONArray(list).toString())
        tmp.renameTo(file)
    }

    companion object {
        fun batchJson(devices: List<Device>, s: Settings, note: String = "", projectId: Long = 0, roomId: Long = 0): JSONObject {
            val arr = JSONArray()
            devices.filterNot { it.isEmpty() }.forEach { d ->
                arr.put(JSONObject().apply {
                    put("serial", d.serial.trim())
                    put("mac", d.mac.trim())
                    put("model", d.model.trim())
                    put("part_number", d.partNumber.trim())
                    put("upc", d.upc.trim())
                    put("notes", d.notes.trim())
                    put("other", JSONArray().apply {
                        d.other.forEach { c ->
                            put(JSONObject().put("value", c.value).put("format", c.format)
                                .put("kind", c.kind.name).put("label", c.hint))
                        }
                    })
                })
            }
            return JSONObject().apply {
                put("local_id", java.util.UUID.randomUUID().toString())
                put("created", System.currentTimeMillis())
                put("source", s.deviceName)
                put("location", s.location)
                put("note", note)
                if (projectId != 0L) put("project_id", projectId)
                if (roomId != 0L) put("room_id", roomId)
                put("devices", arr)
            }
        }
    }
}
