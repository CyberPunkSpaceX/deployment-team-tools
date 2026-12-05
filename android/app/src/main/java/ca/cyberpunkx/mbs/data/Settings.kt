package ca.cyberpunkx.mbs.data

import android.content.Context
import android.os.Build
import org.json.JSONObject

data class Settings(
    val serverUrl: String = "",
    val token: String = "",
    val deviceName: String = Build.MODEL ?: "Android",
    val location: String = "",
) {
    val configured get() = serverUrl.isNotBlank() && token.isNotBlank()

    companion object {
        private const val PREFS = "mbs"

        fun load(ctx: Context): Settings {
            val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            return Settings(
                serverUrl = p.getString("serverUrl", "") ?: "",
                token = p.getString("token", "") ?: "",
                deviceName = p.getString("deviceName", null) ?: (Build.MODEL ?: "Android"),
                location = p.getString("location", "") ?: "",
            )
        }

        fun save(ctx: Context, s: Settings) {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString("serverUrl", s.serverUrl.trim().trimEnd('/'))
                .putString("token", s.token.trim())
                .putString("deviceName", s.deviceName.trim())
                .putString("location", s.location.trim())
                .apply()
        }

        /** Pairing QR/link from the web app: https://host/pair-phone#token, dtt://pair?..., or the
         *  older JSON {"mbs":1,"url":"https://...","token":"..."}. */
        fun fromPairingPayload(raw: String): Pair<String, String>? = PairLink.parse(raw) ?: runCatching {
            val o = JSONObject(raw)
            if (o.optInt("mbs") != 1) return null
            val url = o.getString("url").trim().trimEnd('/')
            val token = o.getString("token").trim()
            if (url.isBlank() || token.isBlank()) null else url to token
        }.getOrNull()
    }
}
