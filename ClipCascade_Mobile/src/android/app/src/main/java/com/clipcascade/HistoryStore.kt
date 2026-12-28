package com.clipcascade

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.text.Normalizer
import java.util.Locale
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * Files of the copy history. Every file is AES-256-GCM ciphertext and is bound
 * to its own name. The data key is random and is itself stored encrypted with
 * a key that never leaves AndroidKeyStore, like the values in ProtectedStorage.
 * Which items exist and in what order is decided in HistoryRules.js.
 */
internal object HistoryStore {
    private const val KEY_ALIAS = "ClipCascade.history.v1"
    private const val DATA_KEY_FILE = "key"
    private const val INDEX_FILE = "index"
    private const val IV_LENGTH = 12
    private const val TAG_BITS = 128
    private const val THUMBNAIL_SIZE = 256
    private val validId = Regex("[a-z0-9-]{1,64}")
    private val itemFile = Regex("([a-z0-9-]{1,64})\\.(?:txt|img|thumb)(?:\\.new|\\.bak)?")
    private val marks = Regex("[\\u0300-\\u036f]")
    private val spaces = Regex("[\\s\\u00a0\\ufeff\\p{Z}]+")

    data class StoredText(val hash: String, val bytes: Int)
    data class StoredImage(val hash: String, val bytes: Int, val width: Int, val height: Int)

    private var dataKey: SecretKey? = null

    @Synchronized
    fun readIndex(context: Context): String? =
        if (File(folder(context), INDEX_FILE).exists() || File(folder(context), "$INDEX_FILE.bak").exists()) {
            read(context, INDEX_FILE).toString(Charsets.UTF_8)
        } else {
            null
        }

    @Synchronized
    fun writeIndex(context: Context, json: String) = write(context, INDEX_FILE, json.toByteArray(Charsets.UTF_8))

    @Synchronized
    fun putText(context: Context, id: String, text: String): StoredText {
        val bytes = text.toByteArray(Charsets.UTF_8)
        write(context, item(id, "txt"), bytes)
        return StoredText(sha256(bytes), bytes.size)
    }

    @Synchronized
    fun readText(context: Context, id: String): String = read(context, item(id, "txt")).toString(Charsets.UTF_8)

    @Synchronized
    fun putImage(context: Context, id: String, bytes: ByteArray): StoredImage {
        val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, size)
        if (size.outWidth <= 0 || size.outHeight <= 0) throw IOException("Not an image")
        val thumbnail = thumbnail(bytes, size.outWidth, size.outHeight)
        write(context, item(id, "img"), bytes)
        write(context, item(id, "thumb"), thumbnail)
        return StoredImage(sha256(bytes), bytes.size + thumbnail.size, size.outWidth, size.outHeight)
    }

    @Synchronized
    fun readImage(context: Context, id: String): ByteArray = read(context, item(id, "img"))

    @Synchronized
    fun readThumbnail(context: Context, id: String): ByteArray = read(context, item(id, "thumb"))

    @Synchronized
    fun delete(context: Context, id: String) {
        for (kind in listOf("txt", "img", "thumb")) AtomicFile(File(folder(context), item(id, kind))).delete()
    }

    /** Deletes what no listed item owns, also files that were only half written. */
    @Synchronized
    fun deleteExcept(context: Context, ids: Set<String>) {
        folder(context).listFiles()?.forEach { file ->
            val id = itemFile.matchEntire(file.name)?.groupValues?.get(1)
            if (id != null && id !in ids && !file.delete()) throw IOException("Could not delete a history file")
        }
    }

    /** `needle` has been through normalizeSearch() in HistoryRules.js; this does the same to the text. */
    fun containsText(context: Context, id: String, needle: String): Boolean =
        Normalizer.normalize(readText(context, id), Normalizer.Form.NFD)
            .replace(marks, "").replace('đ', 'd').replace('Đ', 'd').lowercase(Locale.ROOT)
            .replace(spaces, " ").contains(needle)

    /** Also recovers from a lost key: the next item starts a new history. */
    @Synchronized
    fun clear(context: Context) {
        dataKey = null
        val folder = folder(context)
        if (folder.exists() && !folder.deleteRecursively()) throw IOException("Could not delete the history")
        KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(KEY_ALIAS)
    }

    private fun folder(context: Context) = File(context.noBackupFilesDir, "history")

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
            ?: throw IOException("Not an image")
        val scale = minOf(1f, THUMBNAIL_SIZE.toFloat() / maxOf(decoded.width, decoded.height))
        val scaled = Bitmap.createScaledBitmap(
            decoded, maxOf(1, (decoded.width * scale).toInt()), maxOf(1, (decoded.height * scale).toInt()), true
        )
        // JPEG has no transparency; without this, clear areas would turn black.
        val opaque = Bitmap.createBitmap(scaled.width, scaled.height, Bitmap.Config.ARGB_8888)
        Canvas(opaque).apply { drawColor(Color.WHITE); drawBitmap(scaled, 0f, 0f, null) }
        return ByteArrayOutputStream().also { opaque.compress(Bitmap.CompressFormat.JPEG, 80, it) }.toByteArray()
    }

    private fun read(context: Context, name: String): ByteArray =
        decrypt(dataKey(context, create = false), name, AtomicFile(File(folder(context), name)).readFully())

    private fun write(context: Context, name: String, plain: ByteArray) =
        writeFile(File(folder(context), name), encrypt(dataKey(context, create = true), name, plain))

    /** Replaces the file only after the new content is completely on disk. */
    private fun writeFile(target: File, bytes: ByteArray) {
        target.parentFile?.mkdirs()
        val file = AtomicFile(target)
        val output = file.startWrite()
        try {
            output.write(bytes)
            file.finishWrite(output)
        } catch (error: Exception) {
            file.failWrite(output)
            throw error
        }
    }

    private fun encrypt(key: SecretKey, name: String, plain: ByteArray): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key)
        cipher.updateAAD(name.toByteArray(Charsets.UTF_8))
        val encrypted = cipher.doFinal(plain)
        check(cipher.iv.size == IV_LENGTH)
        return cipher.iv + encrypted
    }

    private fun decrypt(key: SecretKey, name: String, bytes: ByteArray): ByteArray {
        require(bytes.size >= IV_LENGTH + TAG_BITS / 8) { "Damaged history file" }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(TAG_BITS, bytes, 0, IV_LENGTH))
        cipher.updateAAD(name.toByteArray(Charsets.UTF_8))
        return cipher.doFinal(bytes, IV_LENGTH, bytes.size - IV_LENGTH)
    }

    private fun dataKey(context: Context, create: Boolean): SecretKey {
        dataKey?.let { return it }
        val file = File(folder(context), DATA_KEY_FILE)
        val saved = try { AtomicFile(file).readFully() } catch (_: FileNotFoundException) { null }
        val raw = if (saved != null) {
            decrypt(keystoreKey(create = false), DATA_KEY_FILE, saved)
        } else {
            check(create) { "The history key is missing" }
            ByteArray(32).also {
                SecureRandom().nextBytes(it)
                writeFile(file, encrypt(keystoreKey(create = true), DATA_KEY_FILE, it))
            }
        }
        return SecretKeySpec(raw, "AES").also { dataKey = it }
    }

    private fun keystoreKey(create: Boolean): SecretKey {
        val keystore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keystore.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
        check(create) { "The history key is unavailable" }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(
                KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build()
            )
            generateKey()
        }
    }
}
