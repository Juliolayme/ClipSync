package com.clipcascade.keys

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.TAG_LENGTH
import java.security.GeneralSecurityException
import java.text.Normalizer
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

// The account's key, docs/v1/KEYS.md. Only the files whose names start with
// "Android" need a phone; scripts/v1/android_core_tests.sh runs the others.

/** base64url without padding, and only as every writer writes it. */
internal object Letters {
    fun of(bytes: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)

    /** Throws an IllegalArgumentException unless this is written in the one right form. */
    fun read(text: String?): ByteArray {
        val bytes = Base64.getUrlDecoder().decode(requireNotNull(text) { "Missing" })
        require(of(bytes) == text) { "Bits left over" }
        return bytes
    }

    fun read(text: String?, length: Int): ByteArray = read(text).also { require(it.size == length) { "Another length" } }
}

internal const val KEY_LENGTH = 32
internal const val NONCE_LENGTH = 12

/** Section 3: what comes out of a password, and the box with the account's key. */
internal object AccountKeys {
    /** For new passwords. */
    const val ROUNDS = 1_000_000
    private val ACCEPTED = 1_000_000..2_000_000
    private const val SALT_LENGTH = 16
    private const val KEY_ID_LENGTH = 8
    private const val BOX_LENGTH = NONCE_LENGTH + KEY_LENGTH + TAG_LENGTH

    fun newSalt() = FileCrypto.randomBytes(SALT_LENGTH)

    fun newKey() = FileCrypto.randomBytes(KEY_LENGTH)

    fun keyId(key: ByteArray): ByteArray = FileCrypto.hkdf(key, null, "clipcascade v2 key id").copyOf(KEY_ID_LENGTH)

    fun readKeyId(text: String?): ByteArray = Letters.read(text, KEY_ID_LENGTH)

    /** The salt, or an IllegalArgumentException for settings that no app may use. */
    fun settings(salt: String?, rounds: Long?): ByteArray {
        require(rounds in ACCEPTED.first.toLong()..ACCEPTED.last.toLong()) { "Bad rounds" }
        return Letters.read(salt, SALT_LENGTH)
    }

    /**
     * M. Takes seconds, on an old phone more. The system's class takes characters and writes them as UTF-8, which
     * the vectors check on the computer and the emulator walk checks on Android.
     */
    fun stretch(password: String, salt: ByteArray, rounds: Int): ByteArray {
        val spec = PBEKeySpec(Normalizer.normalize(password, Normalizer.Form.NFC).toCharArray(), salt, rounds, KEY_LENGTH * 8)
        try {
            return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }

    /** For the server, in place of the password. */
    fun proof(stretched: ByteArray): String = "v2." + Letters.of(FileCrypto.hkdf(stretched, null, "clipcascade v2 sign-in"))

    fun box(stretched: ByteArray, key: ByteArray, nonce: ByteArray = FileCrypto.randomBytes(NONCE_LENGTH)): String =
        Letters.of(nonce + boxCipher(Cipher.ENCRYPT_MODE, stretched, nonce, keyId(key)).doFinal(key))

    /** Throws when the box does not open, or when what is in it is not the key with this name. */
    fun openBox(stretched: ByteArray, keyId: String, wrapped: String): ByteArray {
        val id = readKeyId(keyId)
        val box = Letters.read(wrapped, BOX_LENGTH)
        val key = boxCipher(Cipher.DECRYPT_MODE, stretched, box.copyOf(NONCE_LENGTH), id)
            .doFinal(box, NONCE_LENGTH, box.size - NONCE_LENGTH)
        if (!keyId(key).contentEquals(id)) throw GeneralSecurityException("Another key")
        return key
    }

    private fun boxCipher(mode: Int, stretched: ByteArray, nonce: ByteArray, keyId: ByteArray): Cipher =
        gcm(mode, FileCrypto.hkdf(stretched, null, "clipcascade v2 open"), nonce, "clipcascade account key v2".toByteArray() + keyId)
}

internal fun gcm(mode: Int, key: ByteArray, nonce: ByteArray, associated: ByteArray): Cipher =
    Cipher.getInstance("AES/GCM/NoPadding").apply {
        init(mode, SecretKeySpec(key, "AES"), GCMParameterSpec(TAG_LENGTH * 8, nonce))
        updateAAD(associated)
    }
