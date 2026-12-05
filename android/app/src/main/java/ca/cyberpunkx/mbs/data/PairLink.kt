package ca.cyberpunkx.mbs.data

import java.net.URI
import java.net.URLDecoder

/**
 * Pairing links (pure Kotlin so it's unit-testable on the JVM):
 *  - https://host/pair-phone#TOKEN   what the web app's QR holds; a normal camera app opens a friendly web page
 *  - dtt://pair?url=https://host&token=TOKEN   the "Open in app" button on that page / in the web dialog
 * Returns (serverUrl, token) or null.
 */
object PairLink {
    fun parse(raw: String): Pair<String, String>? = runCatching {
        val u = URI(raw.trim())
        when (u.scheme?.lowercase()) {
            "dtt" -> {
                if (u.host != "pair") return null
                val q = (u.rawQuery ?: return null).split('&').mapNotNull {
                    val i = it.indexOf('=')
                    if (i < 1) null else it.substring(0, i) to URLDecoder.decode(it.substring(i + 1), "UTF-8")
                }.toMap()
                val url = q["url"]?.trim()?.trimEnd('/') ?: return null
                val token = q["token"]?.trim().orEmpty()
                if (!(url.startsWith("https://") || url.startsWith("http://")) || token.isBlank()) null else url to token
            }
            "http", "https" -> {
                val path = (u.path ?: "").trimEnd('/')
                if (!path.endsWith("/pair-phone")) return null
                val token = u.rawFragment?.trim().orEmpty()
                if (token.isBlank() || u.host.isNullOrBlank()) return null
                val port = if (u.port > 0) ":${u.port}" else ""
                "${u.scheme.lowercase()}://${u.host}$port${path.removeSuffix("/pair-phone")}" to token
            }
            else -> null
        }
    }.getOrNull()
}
