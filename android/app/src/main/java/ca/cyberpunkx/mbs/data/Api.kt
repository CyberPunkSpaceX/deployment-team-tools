package ca.cyberpunkx.mbs.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.asRequestBody
import java.io.File
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class SendResult(val batchId: Long, val count: Int, val duplicates: Int, val warnings: List<String> = emptyList())

class ApiException(msg: String) : Exception(msg)

object Api {
    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .build()
    private val JSON = "application/json".toMediaType()

    suspend fun ping(s: Settings): String = withContext(Dispatchers.IO) {
        val req = Request.Builder().url("${s.serverUrl}/api/v1/ping")
            .header("Authorization", "Bearer ${s.token}").header("X-App-Version", ca.cyberpunkx.mbs.BuildConfig.VERSION_NAME).build()
        client.newCall(req).execute().use { r ->
            val body = r.body?.string() ?: "{}"
            if (r.code == 401) throw ApiException("This phone isn't paired (or was revoked). Ask an admin for a new pairing QR.")
            if (!r.isSuccessful) throw ApiException(detailOf(body) ?: "Server answered HTTP ${r.code}")
            val o = JSONObject(body)
            val who = o.optString("user").takeIf { it.isNotBlank() }?.let { " as $it (${o.optString("role")})" } ?: ""
            "Connected$who · server version ${o.optString("version", "?")}"
        }
    }

    suspend fun send(s: Settings, batchJson: JSONObject): SendResult = withContext(Dispatchers.IO) {
        val req = Request.Builder().url("${s.serverUrl}/api/v1/scans")
            .header("Authorization", "Bearer ${s.token}")
            .post(batchJson.toString().toRequestBody(JSON)).build()
        client.newCall(req).execute().use { r ->
            val body = r.body?.string() ?: ""
            if (r.code == 401) throw ApiException("Token rejected (401). Re-pair in Settings.")
            if (!r.isSuccessful) throw ApiException(detailOf(body) ?: "HTTP ${r.code}: ${body.take(200)}")
            val o = JSONObject(body)
            SendResult(
                batchId = o.optLong("batch_id"),
                count = o.optJSONArray("item_ids")?.length() ?: 0,
                duplicates = o.optJSONObject("duplicates")?.length() ?: 0,
                warnings = o.optJSONArray("warnings")?.let { a ->
                    (0 until a.length()).mapNotNull { i -> a.optJSONObject(i)?.optJSONArray("seen")?.let { seenText(it) } }
                }.orEmpty(),
            )
        }
    }

    /** "SN123 already at Acme / HQ / Refresh / IDF 1 (2026-11-02)" from the server's seen[] list. */
    fun seenText(seen: org.json.JSONArray): String? {
        if (seen.length() == 0) return null
        val first = seen.getJSONObject(0)
        val id = first.optString("serial").ifBlank { first.optString("mac") }
        val more = if (seen.length() > 1) " +${seen.length() - 1} more" else ""
        return "$id already scanned at ${first.optString("where")} (${first.optString("when")})$more"
    }

    /** index -> warning text, for devices that are already in the system somewhere. */
    suspend fun checkDevices(s: Settings, devices: List<Pair<String, String>>): Map<Int, String> = withContext(Dispatchers.IO) {
        val arr = org.json.JSONArray()
        devices.forEach { (serial, mac) -> arr.put(JSONObject().put("serial", serial).put("mac", mac)) }
        call(authed(s, "/api/v1/check").post(JSONObject().put("devices", arr).toString().toRequestBody(JSON)).build()) { body ->
            val hits = JSONObject(body).getJSONArray("hits")
            (0 until hits.length()).mapNotNull { i ->
                val h = hits.getJSONObject(i)
                seenText(h.getJSONArray("seen"))?.let { h.getInt("index") to it }
            }.toMap()
        }
    }

    /** FastAPI puts the human-readable reason in {"detail": "..."}; 403s say what the role can't do. */
    private fun detailOf(body: String): String? =
        runCatching { JSONObject(body).optString("detail") }.getOrNull()?.takeIf { it.isNotBlank() }

    private fun authed(s: Settings, path: String) =
        Request.Builder().url("${s.serverUrl}$path").header("Authorization", "Bearer ${s.token}")
            .header("X-App-Version", ca.cyberpunkx.mbs.BuildConfig.VERSION_NAME)

    /** Newest app version the server offers, or null if none uploaded. */
    suspend fun latestApp(s: Settings): String? = withContext(Dispatchers.IO) {
        call(authed(s, "/api/v1/app/latest").build()) { JSONObject(it).optString("version").takeIf { v -> v.isNotBlank() && v != "null" } }
    }

    /** Download the offered APK into [dest]. */
    suspend fun downloadApp(s: Settings, dest: File) = withContext(Dispatchers.IO) {
        val slow = client.newBuilder().readTimeout(5, TimeUnit.MINUTES).build()
        slow.newCall(authed(s, "/api/v1/app/download").build()).execute().use { r ->
            if (!r.isSuccessful) throw ApiException(detailOf(r.body?.string() ?: "") ?: "Download failed (HTTP ${r.code})")
            dest.parentFile?.mkdirs()
            r.body!!.byteStream().use { inp -> dest.outputStream().use { inp.copyTo(it) } }
        }
    }

    private fun <T> call(req: Request, parse: (String) -> T): T =
        client.newCall(req).execute().use { r ->
            val body = r.body?.string() ?: ""
            if (r.code == 401) throw ApiException("Token rejected (401). Re-pair in Settings.")
            if (!r.isSuccessful) throw ApiException(detailOf(body) ?: "HTTP ${r.code}")
            parse(body)
        }

    /** Swap a short pairing code (e.g. "K7Q4-MZP2") for this phone's token. */
    suspend fun claimCode(serverUrl: String, code: String): String = withContext(Dispatchers.IO) {
        val req = Request.Builder().url("${serverUrl.trim().trimEnd('/')}/api/v1/pair/claim")
            .post(JSONObject().put("code", code.trim()).toString().toRequestBody(JSON)).build()
        call(req) { JSONObject(it).getString("token") }
    }

    /** Raw JSON of /api/v1/tree, so it can be cached as-is for offline use. */
    suspend fun tree(s: Settings): String = withContext(Dispatchers.IO) {
        call(authed(s, "/api/v1/tree").build()) { it }
    }

    /** kind = clients | sites | projects | rooms. Returns the new id. */
    suspend fun create(s: Settings, kind: String, name: String, parentId: Long?): Long = withContext(Dispatchers.IO) {
        val o = JSONObject().put("name", name)
        if (parentId != null) o.put("parent_id", parentId)
        call(authed(s, "/api/v1/$kind").post(o.toString().toRequestBody(JSON)).build()) { JSONObject(it).getLong("id") }
    }

    /** Returns the server's file name, e.g. "Acme - HQ - Refresh - IDF 1 - Before - 003.jpg". */
    suspend fun uploadPhoto(s: Settings, file: File, phase: String, projectId: Long, roomId: Long, batchId: Long, taken: Long, note: String = "", taskId: Long = 0): String =
        withContext(Dispatchers.IO) {
            val body = MultipartBody.Builder().setType(MultipartBody.FORM)
                .addFormDataPart("file", file.name, file.asRequestBody("image/jpeg".toMediaType()))
                .addFormDataPart("phase", phase)
                .addFormDataPart("source", s.deviceName)
                .addFormDataPart("taken_at", java.time.Instant.ofEpochMilli(taken).toString())
                .apply {
                    if (projectId > 0) addFormDataPart("project_id", projectId.toString())
                    if (roomId > 0) addFormDataPart("room_id", roomId.toString())
                    if (batchId > 0) addFormDataPart("batch_id", batchId.toString())
                    if (note.isNotBlank()) addFormDataPart("note", note.trim())
                    if (taskId > 0) addFormDataPart("task_id", taskId.toString())
                }.build()
            call(authed(s, "/api/v1/photos").post(body).build()) { JSONObject(it).optString("filename") }
        }

    /** Count of photos per "roomId:phase" for the project screen. */
    suspend fun photoCounts(s: Settings, projectId: Long): Map<String, Int> = withContext(Dispatchers.IO) {
        call(authed(s, "/api/v1/projects/$projectId/photos").build()) { body ->
            val arr = JSONObject(body).getJSONArray("photos")
            (0 until arr.length()).map { arr.getJSONObject(it) }
                .groupingBy { "${it.optLong("room_id")}:${it.optString("phase")}" }.eachCount()
        }
    }

    suspend fun notes(s: Settings, projectId: Long): List<JSONObject> = withContext(Dispatchers.IO) {
        call(authed(s, "/api/v1/projects/$projectId/notes").build()) { body ->
            val a = JSONObject(body).getJSONArray("notes")
            (0 until a.length()).map { a.getJSONObject(it) }
        }
    }

    suspend fun tasks(s: Settings, projectId: Long): List<JSONObject> = withContext(Dispatchers.IO) {
        call(authed(s, "/api/v1/projects/$projectId/tasks").build()) { body ->
            val a = JSONObject(body).getJSONArray("tasks")
            (0 until a.length()).map { a.getJSONObject(it) }
        }
    }

    suspend fun addTask(s: Settings, projectId: Long, roomId: Long, title: String): JSONObject = withContext(Dispatchers.IO) {
        val o = JSONObject().put("project_id", projectId).put("title", title)
        if (roomId > 0) o.put("room_id", roomId)
        call(authed(s, "/api/v1/tasks").post(o.toString().toRequestBody(JSON)).build()) { JSONObject(it) }
    }

    suspend fun templates(s: Settings): List<JSONObject> = withContext(Dispatchers.IO) {
        call(authed(s, "/api/v1/templates").build()) { body ->
            val a = JSONObject(body).getJSONArray("templates")
            (0 until a.length()).map { a.getJSONObject(it) }
        }
    }

    /** Returns {added, skipped, template}. Same template in the same room twice = no duplicates. */
    suspend fun applyTemplate(s: Settings, projectId: Long, templateId: Long, roomId: Long): JSONObject = withContext(Dispatchers.IO) {
        val o = JSONObject().put("template_id", templateId)
        if (roomId > 0) o.put("room_id", roomId)
        call(authed(s, "/api/v1/projects/$projectId/apply-template").post(o.toString().toRequestBody(JSON)).build()) { JSONObject(it) }
    }

    /** {running: entry|null}: this user's timer on any project. */
    suspend fun myTimer(s: Settings): JSONObject? = withContext(Dispatchers.IO) {
        call(authed(s, "/api/v1/me/timer").build()) { JSONObject(it).optJSONObject("running") }
    }

    suspend fun timeTotals(s: Settings, projectId: Long): JSONObject = withContext(Dispatchers.IO) {
        call(authed(s, "/api/v1/projects/$projectId/time").build()) { JSONObject(it).getJSONObject("totals") }
    }

    suspend fun startTimer(s: Settings, projectId: Long, kind: String, odoStart: Double?): JSONObject = withContext(Dispatchers.IO) {
        val o = JSONObject().put("kind", kind).put("day", java.time.LocalDate.now().toString())
        if (odoStart != null) o.put("odo_start", odoStart)
        call(authed(s, "/api/v1/projects/$projectId/timer").post(o.toString().toRequestBody(JSON)).build()) { JSONObject(it) }
    }

    suspend fun stopTimer(s: Settings, entryId: Long, km: Double?, odoEnd: Double?): JSONObject = withContext(Dispatchers.IO) {
        val o = JSONObject()
        if (km != null) o.put("km", km)
        if (odoEnd != null) o.put("odo_end", odoEnd)
        call(authed(s, "/api/v1/time/$entryId/stop").post(o.toString().toRequestBody(JSON)).build()) { JSONObject(it) }
    }

    suspend fun signOff(s: Settings, projectId: Long, name: String, title: String, comment: String,
                        png: ByteArray, markDone: Boolean): JSONObject = withContext(Dispatchers.IO) {
        val o = JSONObject().put("name", name).put("title", title).put("comment", comment).put("mark_done", markDone)
            .put("image", "data:image/png;base64," + android.util.Base64.encodeToString(png, android.util.Base64.NO_WRAP))
        call(authed(s, "/api/v1/projects/$projectId/signoffs").post(o.toString().toRequestBody(JSON)).build()) { JSONObject(it) }
    }

    suspend fun setTaskDone(s: Settings, taskId: Long, done: Boolean): JSONObject = withContext(Dispatchers.IO) {
        val o = JSONObject().put("done", done)
        call(authed(s, "/api/v1/tasks/$taskId").patch(o.toString().toRequestBody(JSON)).build()) { JSONObject(it) }
    }

    /** Create (id = 0) or update a note. */
    suspend fun saveNote(s: Settings, n: JSONObject) = withContext(Dispatchers.IO) {
        val o = JSONObject().put("text", n.getString("text")).put("source", n.optString("source"))
            .put("project_id", n.getLong("project_id"))
        if (n.optLong("room_id") > 0) o.put("room_id", n.getLong("room_id"))
        val id = n.optLong("server_id")
        val req = if (id > 0) authed(s, "/api/v1/notes/$id").patch(o.toString().toRequestBody(JSON))
        else authed(s, "/api/v1/notes").post(o.toString().toRequestBody(JSON))
        call(req.build()) { }
    }
}
