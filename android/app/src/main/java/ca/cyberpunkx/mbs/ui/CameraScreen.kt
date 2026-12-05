package ca.cyberpunkx.mbs.ui

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Matrix
import android.graphics.RectF
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.mlkit.vision.MlKitAnalyzer
import androidx.camera.view.CameraController
import androidx.camera.view.LifecycleCameraController
import androidx.camera.view.PreviewView
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Button
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.LargeFloatingActionButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.SuggestionChip
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import ca.cyberpunkx.mbs.data.Settings
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import kotlin.math.max

private const val MAX_SIDE = 4032

/**
 * Live camera. In [pairing] mode it only waits for the web app's pairing QR.
 * Otherwise it shows live boxes around every barcode it sees, and "Snap" takes a
 * full-resolution photo for the real analysis (barcodes + OCR + grouping).
 */
@Composable
fun CameraScreen(vm: AppViewModel, pairing: Boolean) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    var hasPermission by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
    }
    val permLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { hasPermission = it }
    LaunchedEffect(Unit) { if (!hasPermission) permLauncher.launch(Manifest.permission.CAMERA) }

    val pickPhoto = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) {
            runCatching { ImageUtil.decode(context, uri, MAX_SIDE) }
                .onSuccess { bmp ->
                    if (!pairing) vm.analyze(bmp)
                    else BarcodeScanning.getClient(BarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build())
                        .process(InputImage.fromBitmap(bmp, 0))
                        .addOnSuccessListener { codes ->
                            val hit = codes.firstNotNullOfOrNull { b -> b.rawValue?.let { Settings.fromPairingPayload(it) } }
                            if (hit != null) vm.pairWith(hit.first, hit.second)
                            else vm.toast(if (codes.isEmpty()) "No QR code in that picture." else "That QR isn't a pairing code.")
                        }
                        .addOnFailureListener { vm.toast("Couldn't read that picture: ${it.message}") }
                }
                .onFailure { vm.toast("Couldn't open that photo: ${it.message}") }
        }
    }

    if (!hasPermission) {
        Column(Modifier.fillMaxSize().padding(24.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
            Text("Camera permission is needed to scan. You can still pick a photo from the gallery.", textAlign = TextAlign.Center)
            Button(onClick = { permLauncher.launch(Manifest.permission.CAMERA) }, Modifier.padding(top = 16.dp)) { Text("Allow camera") }
            FilledTonalButton(onClick = { pickPhoto.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }, Modifier.padding(top = 8.dp)) {
                Text(if (pairing) "Pick a screenshot of the QR" else "Pick a photo")
            }
        }
        return
    }

    var liveBoxes by remember { mutableStateOf<List<RectF>>(emptyList()) }
    var torch by remember { mutableStateOf(false) }
    var paired by remember { mutableStateOf(false) }
    var seen by remember { mutableStateOf<String?>(null) }   // last non-pairing QR text, so "nothing happens" never happens silently
    val scanner = remember {
        BarcodeScanning.getClient(BarcodeScannerOptions.Builder()
            .setBarcodeFormats(if (pairing) Barcode.FORMAT_QR_CODE else Barcode.FORMAT_ALL_FORMATS).build())
    }
    val controller = remember {
        LifecycleCameraController(context).apply {
            setEnabledUseCases(CameraController.IMAGE_CAPTURE or CameraController.IMAGE_ANALYSIS)
            imageCaptureResolutionSelector = ResolutionSelector.Builder()
                .setResolutionStrategy(ResolutionStrategy.HIGHEST_AVAILABLE_STRATEGY).build()
            imageCaptureMode = ImageCapture.CAPTURE_MODE_MAXIMIZE_QUALITY
            isPinchToZoomEnabled = true
            isTapToFocusEnabled = true
        }
    }
    // Zoom: pinch on the preview, the 1×/2×/4× chips, or the slider. All drive the same camera zoom.
    var zoomRatio by remember { mutableStateOf(1f) }
    var maxZoom by remember { mutableStateOf(1f) }
    var linearZoom by remember { mutableStateOf(0f) }
    DisposableEffect(lifecycleOwner) {
        val obs = androidx.lifecycle.Observer<androidx.camera.core.ZoomState> { z ->
            zoomRatio = z.zoomRatio; maxZoom = z.maxZoomRatio; linearZoom = z.linearZoom
        }
        controller.zoomState.observe(lifecycleOwner, obs)
        onDispose { controller.zoomState.removeObserver(obs) }
    }
    DisposableEffect(lifecycleOwner) {
        controller.bindToLifecycle(lifecycleOwner)
        onDispose { controller.unbind() }
    }

    Box(Modifier.fillMaxSize()) {
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { ctx ->
                PreviewView(ctx).apply {
                    scaleType = PreviewView.ScaleType.FILL_CENTER
                    this.controller = controller
                    controller.setImageAnalysisAnalyzer(
                        ContextCompat.getMainExecutor(ctx),
                        MlKitAnalyzer(listOf(scanner), CameraController.COORDINATE_SYSTEM_VIEW_REFERENCED, ContextCompat.getMainExecutor(ctx)) { result ->
                            val codes = result.getValue(scanner).orEmpty()
                            liveBoxes = codes.mapNotNull { it.boundingBox?.let { r -> RectF(r) } }
                            if (pairing && !paired) {
                                val hit = codes.firstNotNullOfOrNull { b -> b.rawValue?.let { Settings.fromPairingPayload(it) } }
                                if (hit != null) { paired = true; vm.pairWith(hit.first, hit.second) }
                                else codes.firstOrNull()?.rawValue?.let { seen = it.take(60) }
                            }
                        }
                    )
                }
            },
        )
        Canvas(Modifier.fillMaxSize()) {
            liveBoxes.forEach { r ->
                drawRect(Color(0xFF22D3EE), topLeft = Offset(r.left, r.top), size = Size(r.width(), r.height()), style = Stroke(width = 6f))
            }
        }

        Surface(color = Color(0xAA000000), modifier = Modifier.align(Alignment.TopCenter).fillMaxWidth()) {
            Text(
                if (pairing) seen?.let { "I see a QR, but it isn't a pairing code:\n$it" }
                    ?: "Point at the pairing QR on the web app (📱 Pair my phone). Fill most of the screen with it."
                else "${liveBoxes.size} barcode(s) in view · fit every label in frame, then Snap",
                color = Color.White, modifier = Modifier.padding(12.dp), textAlign = TextAlign.Center,
            )
        }

        Column(
            Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(start = 24.dp, end = 24.dp, bottom = if (pairing) 84.dp else 132.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                listOf(1f, 2f, 4f).filter { it <= maxZoom + 0.01f }.forEach { r ->
                    SuggestionChip(onClick = { controller.setZoomRatio(r) }, label = { Text("${r.toInt()}×") })
                }
                Surface(color = Color(0xAA000000), shape = MaterialTheme.shapes.small) {
                    Text("%.1f×".format(zoomRatio), color = Color.White, modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp))
                }
            }
            if (maxZoom > 1.01f) Slider(value = linearZoom, onValueChange = { linearZoom = it; controller.setLinearZoom(it) })
        }
        if (pairing) {
            FilledTonalButton(
                onClick = { pickPhoto.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 28.dp),
            ) { Text("🖼 Use a screenshot instead") }
        }
        if (!pairing) {
            Row(
                Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(bottom = 28.dp),
                horizontalArrangement = Arrangement.SpaceEvenly, verticalAlignment = Alignment.CenterVertically,
            ) {
                FilledTonalButton(onClick = { pickPhoto.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }) { Text("🖼 Photo") }
                LargeFloatingActionButton(
                    onClick = { if (!vm.busy) snap(context, controller, vm) },
                    containerColor = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(88.dp),
                ) { Text(if (vm.busy) "…" else "SNAP", style = MaterialTheme.typography.titleMedium) }
                FilledTonalButton(onClick = { torch = !torch; controller.enableTorch(torch) }) { Text(if (torch) "🔦 On" else "🔦 Off") }
            }
        }
    }
}

private fun snap(context: Context, controller: LifecycleCameraController, vm: AppViewModel) {
    vm.busy = true
    controller.takePicture(ContextCompat.getMainExecutor(context), object : ImageCapture.OnImageCapturedCallback() {
        override fun onCaptureSuccess(image: ImageProxy) {
            val bmp = try { upright(image) } finally { image.close() }
            vm.busy = false
            vm.analyze(bmp)
        }

        override fun onError(exception: ImageCaptureException) {
            vm.busy = false
            vm.toast("Camera hiccup: ${exception.message}")
        }
    })
}

private fun upright(image: ImageProxy): Bitmap {
    val src = image.toBitmap()
    val rot = image.imageInfo.rotationDegrees
    val scale = minOf(1f, MAX_SIDE.toFloat() / max(src.width, src.height))
    if (rot == 0 && scale == 1f) return src
    val m = Matrix().apply { postRotate(rot.toFloat()); postScale(scale, scale) }
    return Bitmap.createBitmap(src, 0, 0, src.width, src.height, m, true)
}
