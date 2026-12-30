package com.clipcascade

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.security.KeyStore
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * A folder of the app in which every file is AES-256-GCM ciphertext, bound to
 * its own name. The data key is random and is itself stored encrypted with a
 * key that never leaves AndroidKeyStore, like the values in ProtectedStorage.
 * Each folder has keys of its own, so clearing one leaves the others alone.
 */
internal class EncryptedFolder(private val name: String, private val keyAlias: String) {
    private companion object {
        const val DATA_KEY_FILE = "key"
        const val IV_LENGTH = 12
        const val TAG_BITS = 128
    }

    private var dataKey: SecretKey? = null

    // Never part of a backup or of a move to another phone.
    fun folder(context: Context) = File(context.noBackupFilesDir, name)

    /** Null when nothing was ever saved there. A file that cannot be opened is an error instead. */
    @Synchronized
    fun readText(context: Context, file: String): String? =
        if (File(folder(context), file).exists() || File(folder(context), "$file.bak").exists()) {
            read(context, file).toString(Charsets.UTF_8)
        } else {
            null
        }

    @Synchronized
    fun writeText(context: Context, file: String, text: String) = write(context, file, text.toByteArray(Charsets.UTF_8))

    @Synchronized
    fun read(context: Context, file: String): ByteArray =
        decrypt(dataKey(context, create = false), file, AtomicFile(File(folder(context), file)).readFully())

    @Synchronized
    fun write(context: Context, file: String, plain: ByteArray) =
        writeFile(File(folder(context), file), encrypt(dataKey(context, create = true), file, plain))

    @Synchronized
    fun delete(context: Context, file: String) = AtomicFile(File(folder(context), file)).delete()

    /** Also the way out after a lost key: the next file starts anew. */
    @Synchronized
    fun clear(context: Context) {
        dataKey = null
        val folder = folder(context)
        if (folder.exists() && !folder.deleteRecursively()) throw IOException("Could not delete the folder")
        KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(keyAlias)
    }

    /** Replaces the file only after the new content is completely on disk. Otherwise the old one stays. */
    private fun writeFile(target: File, bytes: ByteArray) {
        target.parentFile?.mkdirs()
        val file = AtomicFile(target)
        val output = file.startWrite()
        try {
            output.write(bytes)
            // AtomicFile does the same but only logs when it fails.
            output.fd.sync()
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
        require(bytes.size >= IV_LENGTH + TAG_BITS / 8) { "Damaged file" }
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
            check(create) { "The key is missing" }
            ByteArray(32).also {
                SecureRandom().nextBytes(it)
                writeFile(file, encrypt(keystoreKey(create = true), DATA_KEY_FILE, it))
            }
        }
        return SecretKeySpec(raw, "AES").also { dataKey = it }
    }

    private fun keystoreKey(create: Boolean): SecretKey {
        val keystore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keystore.getKey(keyAlias, null) as? SecretKey)?.let { return it }
        check(create) { "The key is unavailable" }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(
                KeyGenParameterSpec.Builder(keyAlias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build()
            )
            generateKey()
        }
    }
}
