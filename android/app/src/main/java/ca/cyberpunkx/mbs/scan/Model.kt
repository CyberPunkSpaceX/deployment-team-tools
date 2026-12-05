package ca.cyberpunkx.mbs.scan

/** What we think a barcode is. Pure Kotlin so the unit tests run on a plain JVM. */
enum class Kind(val label: String) {
    SERIAL("Serial"),
    MAC("MAC"),
    MODEL("Model"),
    PART("Part #"),
    UPC("UPC/EAN"),
    OTHER("Other");
}

/** Simple rectangle so the logic doesn't depend on android.graphics.Rect. */
data class Box(val left: Float, val top: Float, val right: Float, val bottom: Float) {
    val cx get() = (left + right) / 2f
    val cy get() = (top + bottom) / 2f
    val width get() = right - left
    val height get() = bottom - top
}

/** A raw detection from ML Kit (barcode) or OCR (text line). */
data class RawCode(
    val value: String,
    val format: String,          // e.g. CODE_128, QR_CODE, EAN_13, TEXT
    val box: Box?,
)

data class TextLine(val text: String, val box: Box?)

/** A classified code. [confident] = backed by a label keyword or an unmistakable pattern. */
data class Code(
    val value: String,
    val kind: Kind,
    val format: String,
    val box: Box?,
    val confident: Boolean,
    val hint: String = "",       // the label text that convinced us, e.g. "S/N"
)

/** One physical device (one box / one unit on a multipack label). */
data class Device(
    var serial: String = "",
    var mac: String = "",
    var model: String = "",
    var partNumber: String = "",
    var upc: String = "",
    var notes: String = "",
    val other: MutableList<Code> = mutableListOf(),
    val boxes: MutableList<Box> = mutableListOf(),
) {
    fun isEmpty() = serial.isBlank() && mac.isBlank() && model.isBlank() && partNumber.isBlank() &&
        upc.isBlank() && other.isEmpty()

    fun get(kind: Kind): String = when (kind) {
        Kind.SERIAL -> serial
        Kind.MAC -> mac
        Kind.MODEL -> model
        Kind.PART -> partNumber
        Kind.UPC -> upc
        Kind.OTHER -> ""
    }

    fun set(kind: Kind, v: String) {
        when (kind) {
            Kind.SERIAL -> serial = v
            Kind.MAC -> mac = v
            Kind.MODEL -> model = v
            Kind.PART -> partNumber = v
            Kind.UPC -> upc = v
            Kind.OTHER -> {}
        }
    }
}
