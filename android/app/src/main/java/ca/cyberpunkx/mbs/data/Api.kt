package ca.cyberpunkx.mbs.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class SendResult(val batchId: Long, val count: Int, val duplicates: Int)

class ApiException(msg: String) : Exception(msg)

object Api {
    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .build()
    private val JSON = "application/json".toMediaType()

    suspend fun ping(s: Settings): String = withContext(Dispatchers.IO) {
        val req = Request.Builder().url("${s.serverUrl}/api/v1/ping")
            .header("Authorization", "Bearer ${s.token}").build()
        client.newCall(req).execute().use { r ->
            if (r.code == 401) throw ApiException("Server says the token is wrong (401)")
            if (!r.isSuccessful) throw ApiException("Server answered HTTP ${r.code}")
            val o = JSONObject(r.body?.string() ?: "{}")
            "Connected · server version ${o.optString("version", "?")}"
        }
    }

    suspend fun send(s: Settings, batchJson: JSONObject): SendResult = withContext(Dispatchers.IO) {
        val req = Request.Builder().url("${s.serverUrl}/api/v1/scans")
            .header("Authorization", "Bearer ${s.token}")
            .post(batchJson.toString().toRequestBody(JSON)).build()
        client.newCall(req).execute().use { r ->
            val body = r.body?.string() ?: ""
            if (r.code == 401) throw ApiException("Token rejected (401). Re-pair in Settings.")
            if (!r.isSuccessful) throw ApiException("HTTP ${r.code}: ${body.take(200)}")
            val o = JSONObject(body)
            SendResult(
                batchId = o.optLong("batch_id"),
                count = o.optJSONArray("item_ids")?.length() ?: 0,
                duplicates = o.optJSONObject("duplicates")?.length() ?: 0,
            )
        }
    }
}
