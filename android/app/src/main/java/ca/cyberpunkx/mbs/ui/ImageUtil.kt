package ca.cyberpunkx.mbs.ui

import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import kotlin.math.max

object ImageUtil {
    /** A full-size camera original we took into our own cache (content://<pkg>.files/shots/...):
     *  delete it once the downscaled copy is in the outbox. Gallery picks are never touched. */
    fun deleteOwnShot(context: Context, uri: Uri) {
        if (uri.authority != "${context.packageName}.files") return
        val seg = uri.pathSegments
        if (seg.size == 2 && seg[0] == "shots") java.io.File(java.io.File(context.cacheDir, "shots"), seg[1]).delete()
    }

    /** Decode a content/file Uri, honoring EXIF rotation, downscaled so the longest side <= maxSide. */
    fun decode(context: Context, uri: Uri, maxSide: Int = 4032): Bitmap {
        val source = ImageDecoder.createSource(context.contentResolver, uri)
        return ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE // ML Kit can't read hardware bitmaps
            val longest = max(info.size.width, info.size.height)
            if (longest > maxSide) {
                val s = maxSide.toFloat() / longest
                decoder.setTargetSize((info.size.width * s).toInt(), (info.size.height * s).toInt())
            }
        }
    }
}
