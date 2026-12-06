package ca.cyberpunkx.mbs.data

import android.content.Context
import org.json.JSONObject

/**
 * Things made offline (a room, a task, a timer) get a temporary NEGATIVE id so the rest of the app
 * can point at them right away. When the server creates the real thing, the temp id is mapped to the
 * real one and every queued item that mentions it is resolved just before it's sent.
 */
class IdMap(ctx: Context) {
    private val prefs = ctx.getSharedPreferences("mbs-ids", Context.MODE_PRIVATE)

    @Synchronized
    fun newTemp(): Long {
        val next = minOf(prefs.getLong("last", 0L) - 1, -1L)
        prefs.edit().putLong("last", next).apply()
        return next
    }

    @Synchronized
    fun put(tempId: Long, serverId: Long) {
        val m = map()
        m.put(tempId.toString(), serverId)
        prefs.edit().putString("map", m.toString()).apply()
    }

    /** id > 0 → itself; temp id → server id once known, else null ("wait"); 0 → 0 (none). */
    @Synchronized
    fun resolve(id: Long): Long? = when {
        id >= 0 -> id
        else -> map().optLong(id.toString(), 0L).takeIf { it > 0 }
    }

    /** Like [resolve] but keeps the temp id when it isn't known yet (for re-pointing the UI). */
    fun current(id: Long): Long = resolve(id) ?: id

    /** Nothing left in any queue → forget old mappings. The counter keeps counting so ids never repeat. */
    @Synchronized
    fun clear() = prefs.edit().remove("map").apply()

    private fun map() = runCatching { JSONObject(prefs.getString("map", "{}") ?: "{}") }.getOrDefault(JSONObject())
}
