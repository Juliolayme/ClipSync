package com.clipcascade.scan

import com.google.zxing.Binarizer
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.GlobalHistogramBinarizer
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader

/** Finds a QR code in the brightness of a camera picture, whichever way it is turned. For one thread. */
internal class CodeReader {
    private val reader = QRCodeReader()
    private val hints = mapOf(DecodeHintType.TRY_HARDER to true)

    /** [luma] has [rowStride] bytes for each row, of which the first [width] are the picture. The last row may be shorter. */
    fun read(luma: ByteArray, rowStride: Int, width: Int, height: Int): String? {
        val source = PlanarYUVLuminanceSource(luma, rowStride, height, 0, 0, width, height, false)
        // The first copes with shadows, the second with blur.
        return attempt(HybridBinarizer(source)) ?: attempt(GlobalHistogramBinarizer(source))
    }

    private fun attempt(binarizer: Binarizer): String? = try {
        reader.decode(BinaryBitmap(binarizer), hints).text
    } catch (_: ReaderException) {
        null
    } catch (_: RuntimeException) {
        null // Something in the picture looked like a code and was not. The next picture may do better.
    }
}
