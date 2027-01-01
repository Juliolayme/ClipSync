package com.clipcascade.share

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.TAG_LENGTH
import java.math.BigInteger
import java.security.GeneralSecurityException
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.interfaces.ECPrivateKey
import java.security.interfaces.ECPublicKey
import java.security.spec.ECFieldFp
import java.security.spec.ECGenParameterSpec
import java.security.spec.ECPoint
import java.security.spec.ECPrivateKeySpec
import java.security.spec.ECPublicKeySpec
import javax.crypto.Cipher
import javax.crypto.KeyAgreement
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

// What share-core.js needs of cryptography, see "Handshake" in docs/v1/SHARE.md.
// Only the files whose names start with "Android" need a phone.

internal object ShareCrypto {
    const val PUBLIC_KEY_LENGTH = 65
    private const val COORDINATE = 32

    fun sha256(bytes: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(bytes)

    /** HKDF-SHA256 for at most 32 bytes. Shorter results are the start of longer ones. */
    fun hkdf(input: ByteArray, salt: ByteArray, info: String, length: Int): ByteArray {
        require(length in 1..32) { "Bad length" }
        return FileCrypto.hkdf(input, salt, info).copyOf(length)
    }

    /** One device's key for one meeting, on P-256. */
    class KeyPair(private val secret: ECPrivateKey, point: ECPoint) {
        /** 4, x, y */
        val publicKey: ByteArray = byteArrayOf(4) + coordinate(point.affineX) + coordinate(point.affineY)

        /** For whoever has to keep it, see [keyPair]. */
        val secretKey: ByteArray get() = coordinate(secret.s)

        /** The x-coordinate that both devices arrive at. */
        fun agree(theirs: ByteArray): ByteArray = KeyAgreement.getInstance("ECDH").run {
            init(secret)
            doPhase(KeyFactory.getInstance("EC").generatePublic(ECPublicKeySpec(point(theirs), secret.params)), true)
            generateSecret()
        }

        /** Throws for anything that is not on the curve, which could give away parts of the secret key. */
        private fun point(bytes: ByteArray): ECPoint {
            val point = pointOf(bytes)
            val (x, y) = point.affineX to point.affineY
            val curve = secret.params.curve
            val p = (curve.field as ECFieldFp).p
            val fits = x < p && y < p && (y * y - (x * x * x + curve.a * x + curve.b)).mod(p).signum() == 0
            if (!fits) throw GeneralSecurityException("Not on the curve")
            return point
        }
    }

    private fun pointOf(bytes: ByteArray): ECPoint {
        if (bytes.size != PUBLIC_KEY_LENGTH || bytes[0].toInt() != 4) throw GeneralSecurityException("Not a public key")
        return ECPoint(BigInteger(1, bytes.copyOfRange(1, 1 + COORDINATE)), BigInteger(1, bytes.copyOfRange(1 + COORDINATE, PUBLIC_KEY_LENGTH)))
    }

    private fun newPair() = KeyPairGenerator.getInstance("EC").run {
        initialize(ECGenParameterSpec("secp256r1"))
        generateKeyPair()
    }

    fun newKeyPair(): KeyPair = newPair().let { KeyPair(it.private as ECPrivateKey, (it.public as ECPublicKey).w) }

    /** One that was kept. */
    fun keyPair(secretKey: ByteArray, publicKey: ByteArray): KeyPair {
        val curve = (newPair().public as ECPublicKey).params
        val secret = KeyFactory.getInstance("EC").generatePrivate(ECPrivateKeySpec(BigInteger(1, secretKey), curve)) as ECPrivateKey
        return KeyPair(secret, pointOf(publicKey))
    }

    private fun coordinate(value: BigInteger): ByteArray {
        val bytes = value.toByteArray() // Shorter with zeros in front, longer with a sign.
        val result = ByteArray(COORDINATE)
        val length = minOf(bytes.size, COORDINATE)
        bytes.copyInto(result, COORDINATE - length, bytes.size - length)
        return result
    }
}

/** AES-256-GCM with one key. The tag stands behind the ciphertext. For one thread at a time. */
internal class ShareCipher(key: ByteArray) {
    private val key = SecretKeySpec(key.also { require(it.size == 32) { "Bad key" } }, "AES")
    private val cipher = Cipher.getInstance("AES/GCM/NoPadding")

    fun seal(nonce: ByteArray, plain: ByteArray): ByteArray = with(Cipher.ENCRYPT_MODE, nonce).doFinal(plain)

    /** Throws when anything was changed. */
    fun open(nonce: ByteArray, sealed: ByteArray): ByteArray {
        if (sealed.size < TAG_LENGTH) throw GeneralSecurityException("Too short")
        return with(Cipher.DECRYPT_MODE, nonce).doFinal(sealed)
    }

    private fun with(mode: Int, nonce: ByteArray): Cipher {
        require(nonce.size == 12) { "Bad nonce" }
        cipher.init(mode, key, GCMParameterSpec(TAG_LENGTH * 8, nonce))
        return cipher
    }
}
