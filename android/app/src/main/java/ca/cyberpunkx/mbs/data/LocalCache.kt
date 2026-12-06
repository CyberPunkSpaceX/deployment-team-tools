package ca.cyberpunkx.mbs.data

import android.content.Context
import org.json.JSONArray
import java.io.File

/**
 * Text-only copies of what the server last said (tasks, notes, timer, templates) so the phone still
 * works in a basement. No photos, no scans: those live only in the outbox until they upload.
 * Wiped with "🧹 Clear phone data" in Settings, and when the phone is unpaired.
 */
class LocalCache(ctx: Context) {
    private val dir = File(ctx.filesDir, "offline-cache").apply { mkdirs() }

    private fun f(key: String) = File(dir, key.replace(Regex("[^A-Za-z0-9_-]"), "_") + ".json")

    fun put(key: String, json: String?) {
        val file = f(key)
        if (json == null) { file.delete(); return }
        val tmp = File(dir, file.name + ".tmp")
        tmp.writeText(json)
        tmp.renameTo(file)
    }

    fun get(key: String): String? = f(key).takeIf { it.exists() }?.readText()

    fun putList(key: String, list: List<org.json.JSONObject>) = put(key, JSONArray(list).toString())

    fun getList(key: String): List<org.json.JSONObject>? = get(key)?.let { raw ->
        runCatching { JSONArray(raw).let { a -> (0 until a.length()).map { a.getJSONObject(it) } } }.getOrNull()
    }

    fun wipe() { dir.listFiles()?.forEach { it.delete() } }
}

/** "Dec 5 14:02 · 📷 Acme - HQ - …" lines: what reached the server lately (text only, last 30). */
object UploadLog {
    private const val KEY = "recent_uploads"

    fun load(ctx: Context): List<String> {
        val raw = ctx.getSharedPreferences("mbs", Context.MODE_PRIVATE).getString(KEY, "[]")
        return runCatching { JSONArray(raw).let { a -> (0 until a.length()).map { a.getString(it) } } }.getOrDefault(emptyList())
    }

    @Synchronized
    fun add(ctx: Context, what: String) {
        val stamp = java.text.SimpleDateFormat("MMM d HH:mm", java.util.Locale.getDefault()).format(java.util.Date())
        val list = (listOf("$stamp · $what") + load(ctx)).take(30)
        ctx.getSharedPreferences("mbs", Context.MODE_PRIVATE).edit().putString(KEY, JSONArray(list).toString()).apply()
    }

    fun clear(ctx: Context) = ctx.getSharedPreferences("mbs", Context.MODE_PRIVATE).edit().remove(KEY).apply()
}
