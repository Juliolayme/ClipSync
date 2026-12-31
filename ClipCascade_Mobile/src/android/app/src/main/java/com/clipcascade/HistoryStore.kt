package com.clipcascade

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.security.MessageDigest
import java.text.Normalizer
import java.util.Locale

/**
 * Files of the copy history, all of them encrypted, see [EncryptedFolder].
 * Which items exist and in what order is decided in HistoryRules.js.
 */
internal object HistoryStore {
    private const val INDEX_FILE = "index"
    private const val THUMBNAIL_SIZE = 256
    private const val MAX_SEARCHABLE = 4_000_000L // characters
    private val validId = Regex("[a-z0-9-]{1,64}")
    private val itemFile = Regex("([a-z0-9-]{1,64})\\.(?:txt|img|thumb)(?:\\.new|\\.bak)?")
    private val marks = Regex("[\\u0300-\\u036f]")
    private val spaces = Regex("[\\s\\u00a0\\ufeff\\p{Z}]+")

    class NotAnImage : IOException("Not an image")

    data class StoredText(val hash: String, val bytes: Int)
    data class StoredImage(val hash: String, val bytes: Int, val width: Int, val height: Int)

    private val files = EncryptedFolder("history", "ClipCascade.history.v1")

    /**
     * Long texts as the search compares them, so that a search reads each file only once.
     * Like the list itself they are readable in memory only. The most recently used stay.
     */
    private val searchable = LinkedHashMap<String, String>(64, 0.75f, true)
    private var searchableLength = 0L

    @Synchronized
    fun readIndex(context: Context): String? = files.readText(context, INDEX_FILE)

    @Synchronized
    fun writeIndex(context: Context, json: String) = files.writeText(context, INDEX_FILE, json)

    @Synchronized
    fun putText(context: Context, id: String, text: String): StoredText {
        val bytes = text.toByteArray(Charsets.UTF_8)
        files.write(context, item(id, "txt"), bytes)
        return StoredText(sha256(bytes), bytes.size)
    }

    @Synchronized
    fun readText(context: Context, id: String): String = files.read(context, item(id, "txt")).toString(Charsets.UTF_8)

    @Synchronized
    fun putImage(context: Context, id: String, bytes: ByteArray): StoredImage {
        val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, size)
        if (size.outWidth <= 0 || size.outHeight <= 0) throw NotAnImage()
        val thumbnail = thumbnail(bytes, size.outWidth, size.outHeight)
        files.write(context, item(id, "img"), bytes)
        files.write(context, item(id, "thumb"), thumbnail)
        return StoredImage(sha256(bytes), bytes.size + thumbnail.size, size.outWidth, size.outHeight)
    }

    @Synchronized
    fun readImage(context: Context, id: String): ByteArray = files.read(context, item(id, "img"))

    /** A piece of what an item holds. [hash] and [size] are those of the whole. */
    class Piece(val bytes: ByteArray, val size: Int, val hash: String)

    /** [text] is given for a text that is in the list and has no file. */
    @Synchronized
    fun readPiece(context: Context, id: String, type: String, text: String?, offset: Int, length: Int): Piece {
        val all = text?.toByteArray(Charsets.UTF_8) ?: files.read(context, item(id, if (type == "text") "txt" else "img"))
        require(offset in 0..all.size && length >= 0) { "Outside of the item" }
        return Piece(all.copyOfRange(offset, minOf(all.size, offset + length)), all.size, sha256(all))
    }

    /** What arrived as bytes: its hash, and as text if it is one. */
    fun readArrived(bytes: ByteArray): Pair<String, String?> = sha256(bytes) to try {
        Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString()
    } catch (_: CharacterCodingException) {
        null
    }

    @Synchronized
    fun readThumbnail(context: Context, id: String): ByteArray = files.read(context, item(id, "thumb"))

    @Synchronized
    fun delete(context: Context, id: String) {
        for (kind in listOf("txt", "img", "thumb")) files.delete(context, item(id, kind))
        forget(id)
    }

    /** Deletes what no listed item owns, also files that were only half written. */
    @Synchronized
    fun deleteExcept(context: Context, ids: Set<String>) {
        files.folder(context).listFiles()?.forEach { file ->
            val id = itemFile.matchEntire(file.name)?.groupValues?.get(1)
            if (id != null && id !in ids && !file.delete()) throw IOException("Could not delete a history file")
        }
    }

    /** `needle` has been through normalizeSearch() in HistoryRules.js; this does the same to the text. */
    fun containsText(context: Context, id: String, needle: String): Boolean = searchable(context, id).contains(needle)

    /** Reads what a search will need, before anybody types. */
    fun prepareSearch(context: Context, id: String) {
        searchable(context, id)
    }

    @Synchronized
    private fun searchable(context: Context, id: String): String = searchable[id]
        ?: Normalizer.normalize(readText(context, id), Normalizer.Form.NFD)
            .replace(marks, "").replace('đ', 'd').replace('Đ', 'd').lowercase(Locale.ROOT)
            .replace(spaces, " ").also {
                searchable[id] = it
                searchableLength += it.length
                val oldest = searchable.entries.iterator()
                while (searchableLength > MAX_SEARCHABLE && oldest.hasNext()) {
                    searchableLength -= oldest.next().value.length
                    oldest.remove()
                }
            }

    private fun forget(id: String) {
        searchable.remove(id)?.let { searchableLength -= it.length }
    }

    /** Also recovers from a lost key: the next item starts a new history. */
    @Synchronized
    fun clear(context: Context) {
        searchable.clear()
        searchableLength = 0
        files.clear(context)
    }

    private fun item(id: String, kind: String): String {
        require(validId.matches(id)) { "Invalid history item" }
        return "$id.$kind"
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    private fun thumbnail(bytes: ByteArray, width: Int, height: Int): ByteArray {
        val largest = maxOf(width, height)
        var sample = 1
        while (largest / (sample * 2) >= THUMBNAIL_SIZE) sample *= 2
        val decoded = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample })
            ?: throw NotAnImage()
        val scale = minOf(1f, THUMBNAIL_SIZE.toFloat() / maxOf(decoded.width, decoded.height))
        val scaled = Bitmap.createScaledBitmap(
            decoded, maxOf(1, (decoded.width * scale).toInt()), maxOf(1, (decoded.height * scale).toInt()), true
        )
        // JPEG has no transparency; without this, clear areas would turn black.
        val opaque = Bitmap.createBitmap(scaled.width, scaled.height, Bitmap.Config.ARGB_8888)
        Canvas(opaque).apply { drawColor(Color.WHITE); drawBitmap(scaled, 0f, 0f, null) }
        return ByteArrayOutputStream().also { opaque.compress(Bitmap.CompressFormat.JPEG, 80, it) }.toByteArray()
    }
}
