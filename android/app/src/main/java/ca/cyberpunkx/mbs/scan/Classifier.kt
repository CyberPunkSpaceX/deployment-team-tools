package ca.cyberpunkx.mbs.scan

import kotlin.math.max

/**
 * Decides whether a barcode is a serial, MAC, model, part number or UPC.
 *
 * Evidence, strongest first:
 *  1. Key/value data inside the code itself (QR "SN:...;MAC:...", "S/N ABC123", Data Identifiers like "1P")
 *  2. The printed label next to the barcode (OCR): "S/N", "MAC", "Model", "P/N"...
 *  3. The shape of the value (MAC patterns, EAN/UPC formats)
 *  4. A shrug, filed as SERIAL for long alphanumerics, OTHER for everything else.
 */
object Classifier {

    private val MAC_SEP = Regex("^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
    private val MAC_CISCO = Regex("^([0-9A-Fa-f]{4}\\.){2}[0-9A-Fa-f]{4}$")
    private val HEX12 = Regex("^[0-9A-Fa-f]{12}$")
    private val UPC_FORMATS = setOf("EAN_13", "EAN_8", "UPC_A", "UPC_E")

    // Keyword -> kind. Order matters: more specific first.
    private val KEYWORDS: List<Pair<Regex, Kind>> = listOf(
        Regex("\\b(MAC|ETH\\s*MAC|LAN\\s*MAC|BASE\\s*MAC|MAC\\s*ADDR(ESS)?|HW\\s*ADDR|ETHERNET\\s*ID|WLAN\\s*MAC)\\b", RegexOption.IGNORE_CASE) to Kind.MAC,
        Regex("(\\bS\\s*/\\s*N\\b|\\bSN\\b|\\bSER(IAL)?\\s*(NO|NUM(BER)?|#)?\\b|\\bSERIAL\\b|\\bSNR\\b|\\bCT\\s*NO?\\b)", RegexOption.IGNORE_CASE) to Kind.SERIAL,
        Regex("(\\bP\\s*/\\s*N\\b|\\bPN\\b|\\bPART\\s*(NO|NUM(BER)?|#)?\\b|\\bSKU\\b|\\bORDER\\s*(NO|CODE)\\b|\\bMPN\\b|\\b1P\\b)", RegexOption.IGNORE_CASE) to Kind.PART,
        Regex("(\\bMODEL\\b|\\bM\\s*/\\s*N\\b|\\bMN\\b|\\bPID\\b|\\bTYPE\\b|\\bPRODUCT\\s*(ID|NAME)?\\b|\\bMOD\\b)", RegexOption.IGNORE_CASE) to Kind.MODEL,
        Regex("\\b(UPC|EAN|GTIN)\\b", RegexOption.IGNORE_CASE) to Kind.UPC,
    )

    // Keys inside structured payloads (QR codes etc.)
    private val KEY_MAP: Map<String, Kind> = mapOf(
        "SN" to Kind.SERIAL, "S/N" to Kind.SERIAL, "SERIAL" to Kind.SERIAL, "SERIALNUMBER" to Kind.SERIAL,
        "SERIALNO" to Kind.SERIAL, "SER" to Kind.SERIAL,
        "MAC" to Kind.MAC, "MACADDRESS" to Kind.MAC, "ETHMAC" to Kind.MAC, "BASEMAC" to Kind.MAC, "LANMAC" to Kind.MAC,
        "PN" to Kind.PART, "P/N" to Kind.PART, "PART" to Kind.PART, "PARTNUMBER" to Kind.PART, "SKU" to Kind.PART,
        "MODEL" to Kind.MODEL, "PID" to Kind.MODEL, "MN" to Kind.MODEL, "M/N" to Kind.MODEL, "TYPE" to Kind.MODEL,
        "UPC" to Kind.UPC, "EAN" to Kind.UPC, "GTIN" to Kind.UPC,
    )

    /** Normalise to AA:BB:CC:DD:EE:FF, or null if it isn't a MAC shape. */
    fun normalizeMac(v: String): String? {
        val s = v.trim()
        if (!(MAC_SEP.matches(s) || MAC_CISCO.matches(s) || HEX12.matches(s))) return null
        val hex = s.filter { it.isLetterOrDigit() }.uppercase()
        return hex.chunked(2).joinToString(":")
    }

    /**
     * Split a structured payload ("SN:ABC;MAC:001122334455" or multi-line "Serial=..")
     * into labelled pieces. Returns empty if it doesn't look structured.
     */
    fun parseKeyValues(raw: String): List<Pair<Kind, String>> {
        val out = mutableListOf<Pair<Kind, String>>()
        val parts = raw.split(Regex("[;,|\\n\\r\\t]+")).map { it.trim() }.filter { it.isNotEmpty() }
        for (p in parts) {
            val m = Regex("^([A-Za-z/ ]{1,20}?)\\s*[:=#]\\s*(.+)$").find(p) ?: continue
            val key = m.groupValues[1].uppercase().replace(" ", "")
            val kind = KEY_MAP[key] ?: continue
            val value = m.groupValues[2].trim()
            if (value.isNotEmpty()) out += kind to value
        }
        return out
    }

    /** Strip a prefix like "S/N", "SN:", "MAC ", "(S)", data identifiers "S"/"1P" when they are clearly labels. */
    fun stripPrefix(raw: String): Pair<Kind, String>? {
        val v = raw.trim()
        val rules = listOf(
            Regex("^(S\\s*/\\s*N|SN|SERIAL(\\s*NO)?)\\s*[:#.\\-]?\\s*([A-Z0-9][A-Z0-9\\-]{3,})$", RegexOption.IGNORE_CASE) to Kind.SERIAL,
            Regex("^(MAC|MAC\\s*ADDR(ESS)?)\\s*[:#.\\-]?\\s*([0-9A-F:.\\-]{12,17})$", RegexOption.IGNORE_CASE) to Kind.MAC,
            Regex("^(P\\s*/\\s*N|PN|PID|MODEL)\\s*[:#.\\-]\\s*([A-Z0-9][A-Z0-9\\-/+.]{1,})$", RegexOption.IGNORE_CASE) to Kind.MODEL,
            Regex("^(1P)([A-Z0-9][A-Z0-9\\-/+.]{2,})$") to Kind.PART, // ANSI MH10 data identifier "1P" = part number
        )
        for ((re, kind) in rules) {
            val m = re.find(v) ?: continue
            val value = m.groupValues.last().trim()
            val k = if (kind == Kind.MODEL && m.groupValues[1].uppercase().replace(" ", "").let { it == "P/N" || it == "PN" }) Kind.PART else kind
            return k to value
        }
        return null
    }

    /** Find the label keyword printed next to (left of / above / right of) a barcode box. */
    fun contextKind(box: Box?, lines: List<TextLine>, value: String): Pair<Kind, String>? {
        if (box == null || lines.isEmpty()) return null
        val h = max(box.height, 12f)
        var best: Triple<Kind, String, Float>? = null
        for (line in lines) {
            val lb = line.box ?: continue
            val text = line.text
            // Skip the human-readable copy printed under the barcode unless it carries a label too
            val kindMatch = KEYWORDS.firstOrNull { it.first.containsMatchIn(text) } ?: continue
            val vertOverlap = minOf(box.bottom, lb.bottom) - maxOf(box.top, lb.top)
            val dist: Float = when {
                // Same row, label to the left (most common: "S/N ||||||||")
                vertOverlap > -h * 0.6f && lb.right <= box.left + box.width * 0.25f -> (box.left - lb.right).coerceAtLeast(0f)
                // Label directly above, horizontally overlapping
                lb.bottom <= box.top + h * 0.5f && lb.right > box.left - box.width * 0.2f && lb.left < box.right ->
                    (box.top - lb.bottom).coerceAtLeast(0f) * 1.2f
                // Label right below (text line "S/N: ABC" printed beneath bars)
                lb.top >= box.bottom - h * 0.5f && lb.right > box.left - box.width * 0.2f && lb.left < box.right ->
                    (lb.top - box.bottom).coerceAtLeast(0f) * 1.5f + (if (text.contains(value, true)) 0f else h)
                // Same row, label to the right (rare)
                vertOverlap > -h * 0.4f && lb.left >= box.right - box.width * 0.25f -> (lb.left - box.right).coerceAtLeast(0f) * 2f + h
                else -> continue
            }
            if (dist > max(h * 4f, box.width * 0.6f)) continue
            if (best == null || dist < best.third) best = Triple(kindMatch.second, kindMatch.first.find(text)!!.value.trim(), dist)
        }
        return best?.let { it.first to it.second }
    }

    /** Classify one raw barcode. May return several codes when the payload carries several fields. */
    fun classify(raw: RawCode, lines: List<TextLine>): List<Code> {
        val value = raw.value.trim()
        if (value.isEmpty()) return emptyList()

        // 1. Structured payloads
        val kv = parseKeyValues(value)
        if (kv.isNotEmpty()) {
            return kv.map { (k, v) ->
                val vv = if (k == Kind.MAC) normalizeMac(v) ?: v else v
                Code(vv, k, raw.format, raw.box, confident = true, hint = "in code")
            }
        }
        stripPrefix(value)?.let { (k, v) ->
            val vv = if (k == Kind.MAC) normalizeMac(v) ?: v else v
            return listOf(Code(vv, k, raw.format, raw.box, confident = true, hint = "prefix"))
        }

        // URLs and long blobs are not inventory data
        if (value.startsWith("http", ignoreCase = true) || value.length > 64) {
            return listOf(Code(value, Kind.OTHER, raw.format, raw.box, confident = false))
        }

        // 2. Printed label next to the bars
        val ctx = contextKind(raw.box, lines, value)
        if (ctx != null) {
            val (k, hint) = ctx
            val vv = if (k == Kind.MAC) normalizeMac(value) ?: value else value
            return listOf(Code(vv, k, raw.format, raw.box, confident = true, hint = hint))
        }

        // 3. Shape
        if (raw.format in UPC_FORMATS) return listOf(Code(value, Kind.UPC, raw.format, raw.box, confident = true))
        val mac = normalizeMac(value)
        if (mac != null) {
            // 12 hex chars without separators could also be a serial; only call it a MAC if it
            // contains a hex letter or separators (all-digit 12 chars is more often a serial).
            val looksMac = MAC_SEP.matches(value) || MAC_CISCO.matches(value) || value.any { it in "ABCDEFabcdef" }
            if (looksMac) return listOf(Code(mac, Kind.MAC, raw.format, raw.box, confident = MAC_SEP.matches(value)))
        }

        // 4. Shrug
        val alnum = value.all { it.isLetterOrDigit() || it == '-' }
        val kind = if (alnum && value.length in 6..30 && value.any { it.isDigit() }) Kind.SERIAL else Kind.OTHER
        return listOf(Code(value, kind, raw.format, raw.box, confident = false))
    }

    /** Pull "Model: MR46" style facts from text lines that have no barcode at all. */
    fun textFacts(lines: List<TextLine>): List<Code> {
        val out = mutableListOf<Code>()
        val re = Regex("^\\s*(MODEL|M/N|PID|P/N|PN|PART\\s*NO\\.?)\\s*[:#.]?\\s*([A-Z0-9][A-Z0-9\\-/+.]{2,})\\s*$", RegexOption.IGNORE_CASE)
        for (l in lines) {
            val m = re.find(l.text) ?: continue
            val key = m.groupValues[1].uppercase().replace(" ", "")
            val kind = if (key.startsWith("P/N") || key == "PN" || key.startsWith("PART")) Kind.PART else Kind.MODEL
            out += Code(m.groupValues[2], kind, "TEXT", l.box, confident = true, hint = m.groupValues[1])
        }
        return out
    }
}
