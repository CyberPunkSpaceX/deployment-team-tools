package ca.cyberpunkx.mbs.scan

import android.graphics.Bitmap
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.tasks.await

data class ScanResult(
    val bitmap: Bitmap,
    val codes: List<Code>,
    val devices: List<Device>,
)

/** Runs barcode detection + OCR on a still photo and turns it into devices. */
object LabelAnalyzer {

    private val barcodeScanner by lazy {
        BarcodeScanning.getClient(
            BarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_ALL_FORMATS).build()
        )
    }
    private val textRecognizer by lazy { TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS) }

    fun formatName(f: Int): String = when (f) {
        Barcode.FORMAT_CODE_128 -> "CODE_128"
        Barcode.FORMAT_CODE_39 -> "CODE_39"
        Barcode.FORMAT_CODE_93 -> "CODE_93"
        Barcode.FORMAT_CODABAR -> "CODABAR"
        Barcode.FORMAT_DATA_MATRIX -> "DATA_MATRIX"
        Barcode.FORMAT_EAN_13 -> "EAN_13"
        Barcode.FORMAT_EAN_8 -> "EAN_8"
        Barcode.FORMAT_ITF -> "ITF"
        Barcode.FORMAT_QR_CODE -> "QR_CODE"
        Barcode.FORMAT_UPC_A -> "UPC_A"
        Barcode.FORMAT_UPC_E -> "UPC_E"
        Barcode.FORMAT_PDF417 -> "PDF417"
        Barcode.FORMAT_AZTEC -> "AZTEC"
        else -> "UNKNOWN"
    }

    private fun android.graphics.Rect?.toBox(): Box? =
        this?.let { Box(it.left.toFloat(), it.top.toFloat(), it.right.toFloat(), it.bottom.toFloat()) }

    suspend fun analyze(bitmap: Bitmap): ScanResult = coroutineScope {
        val image = InputImage.fromBitmap(bitmap, 0)
        val barcodesJob = async { barcodeScanner.process(image).await() }
        val textJob = async { runCatching { textRecognizer.process(image).await() }.getOrNull() }
        val barcodes = barcodesJob.await()
        val text = textJob.await()

        val lines = text?.textBlocks?.flatMap { b -> b.lines.map { TextLine(it.text, it.boundingBox.toBox()) } }.orEmpty()
        val raw = barcodes.mapNotNull { b ->
            val v = b.rawValue ?: b.displayValue ?: return@mapNotNull null
            RawCode(v, formatName(b.format), b.boundingBox.toBox())
        }
        val codes = raw.flatMap { Classifier.classify(it, lines) } + Classifier.textFacts(lines)
        ScanResult(bitmap, codes, Grouper.group(codes))
    }
}
