package com.clipcascade.reading

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.ExifInterface
import java.io.ByteArrayOutputStream
import java.io.IOException

/** From the file of a picture to the text on it. */
internal object AndroidPictures {
    private const val ROWS = 64
    private val unpackedByServices = setOf("image/heif", "image/heic", "image/avif")

    fun textOn(file: ByteArray, language: ByteArray): String {
        val bitmap = decode(file)
        val orientation = orientation(file)
        val picture = grey(bitmap, 255).upright(orientation)
        val seeThrough = bitmap.hasAlpha()
        if (!seeThrough) bitmap.recycle() // It is four times as large as the grey one.
        return Tesseract(language).use { tesseract ->
            Reading.read(tesseract, picture) { if (seeThrough) grey(bitmap, 0).upright(orientation) else null }
        }
    }

    /**
     * For the app itself: Android unpacks these kinds of photos with services that an isolated process may not ask,
     * so they are handed over as a JPEG. The app has unpacked the same file before, for the small picture in the list.
     */
    fun forIsolatedProcess(file: ByteArray): ByteArray {
        if (sizeOf(file).outMimeType !in unpackedByServices) return file
        return ByteArrayOutputStream().also { decode(file).compress(Bitmap.CompressFormat.JPEG, 95, it) }.toByteArray()
    }

    private fun sizeOf(file: ByteArray) = BitmapFactory.Options().apply {
        inJustDecodeBounds = true
        BitmapFactory.decodeByteArray(file, 0, file.size, this)
    }

    private fun decode(file: ByteArray): Bitmap {
        val options = sizeOf(file)
        // Photos can have many times the points that are read in the end, more than a phone can hold.
        val points = options.outWidth.toLong() * options.outHeight
        options.inJustDecodeBounds = false
        options.inSampleSize = 1
        while (points / options.inSampleSize / options.inSampleSize > 2L * Preparation.MAX_POINTS) options.inSampleSize *= 2
        return BitmapFactory.decodeByteArray(file, 0, file.size, options) ?: throw IOException("Not a picture")
    }

    private fun grey(bitmap: Bitmap, behind: Int): Grey {
        val result = Grey(bitmap.width, bitmap.height)
        val colours = IntArray(bitmap.width * ROWS)
        for (y in 0 until bitmap.height step ROWS) {
            val rows = minOf(ROWS, bitmap.height - y)
            bitmap.getPixels(colours, 0, bitmap.width, 0, y, bitmap.width, rows)
            Colours.toGrey(colours, rows * bitmap.width, result, y * bitmap.width, behind)
        }
        return result
    }

    /** A phone held upright saves the photo lying down, with a note how it was held. */
    private fun orientation(file: ByteArray): Int = try {
        ExifInterface(file.inputStream()).getAttributeInt(ExifInterface.TAG_ORIENTATION, 1)
    } catch (_: Exception) { // Whatever it says about damaged notes beside the picture.
        1
    }
}
