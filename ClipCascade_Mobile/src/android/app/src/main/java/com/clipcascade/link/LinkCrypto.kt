package com.clipcascade.link

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.TAG_LENGTH
import com.clipcascade.files.number
import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import com.clipcascade.keys.AccountKeys
import com.clipcascade.keys.KEY_LENGTH
import com.clipcascade.keys.Letters
import com.clipcascade.share.ShareCrypto
import java.security.GeneralSecurityException
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** The phone's part of the keys in docs/v1/LINK.md. Everything here throws for input that is not exactly right. */
internal object LinkCrypto {
    private const val LENGTH = 32
    private const val NONCE_LENGTH = 12
    private const val AAD = "clipcascade link v1"

    fun claimKey(secret: ByteArray) = FileCrypto.hkdf(secret, null, "clipcascade link claim v1")

    fun boxKey(secret: ByteArray) = FileCrypto.hkdf(secret, null, "clipcascade link box v1")

    fun secret(text: String): ByteArray =
        Base64.getUrlDecoder().decode(text).also { require(it.size == LENGTH) { "Bad secret" } }

    /** What the phone asks for the sign-in with. The ticket and the key of the phone are new each time. */
    class Asking(val claimKey: String, val ticket: String, val pair: ShareCrypto.KeyPair) {
        fun toJson() = buildJsonObject {
            put("claimKey", claimKey)
            put("ticket", ticket)
            put("publicKey", encode(pair.publicKey))
        }
    }

    fun start(secret: String) =
        Asking(encode(claimKey(secret(secret))), encode(FileCrypto.randomBytes(LENGTH)), ShareCrypto.newKeyPair())

    /** The account in a box of content v 2. */
    class Account(val username: String, val keyId: String, val key: ByteArray)

    fun boxKey(shared: ByteArray, secret: ByteArray) = FileCrypto.hkdf(shared + secret, null, "clipcascade link box v2")

    /** Content v 2: [computer] is the key that the computer made when somebody said yes. */
    fun openBox(secret: String, pair: ShareCrypto.KeyPair, computer: String, box: String): Account {
        val theirs = Letters.read(computer, ShareCrypto.PUBLIC_KEY_LENGTH)
        val key = boxKey(pair.agree(theirs), secret(secret))
        val json = parseObject(open(box, key, "clipcascade link v2".toByteArray() + pair.publicKey + theirs))
        require(json.number("v") == 2L) { "Made by another version" }
        val username = json.text("username")
        require(!username.isNullOrBlank()) { "No username" }
        val accountKey = Letters.read(json.text("key"), KEY_LENGTH)
        val keyId = Letters.of(AccountKeys.keyId(accountKey))
        require(json.text("keyId") == keyId) { "Another key" }
        return Account(username, keyId, accountKey)
    }

    /** The account in a box of content v 1: {username, encryption, key, salt, hashRounds}. */
    fun openBox(secret: String, box: String): JsonObject =
        account(parseObject(open(box, boxKey(secret(secret)), AAD.toByteArray())))

    private fun open(box: String, key: ByteArray, associated: ByteArray): String {
        val bytes = Base64.getUrlDecoder().decode(box)
        if (bytes.size < NONCE_LENGTH + TAG_LENGTH) throw GeneralSecurityException("Too short")
        return Cipher.getInstance("AES/GCM/NoPadding").run {
            init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(TAG_LENGTH * 8, bytes, 0, NONCE_LENGTH))
            updateAAD(associated)
            doFinal(bytes, NONCE_LENGTH, bytes.size - NONCE_LENGTH)
        }.toString(Charsets.UTF_8)
    }

    private fun account(json: JsonObject): JsonObject {
        require(json.number("v") == 1L) { "Made by a newer version" }
        val username = json.text("username")
        require(!username.isNullOrBlank()) { "No username" }
        val encryption = requireNotNull((json["encryption"] as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull) {
            "Encrypted or not?"
        }
        val key = json.text("key")
        if (encryption) {
            require(Base64.getDecoder().decode(key.orEmpty()).size == LENGTH) { "Bad key" }
        } else {
            require(key == "") { "A key without encryption" }
        }
        val rounds = requireNotNull(json.number("hashRounds")) { "No rounds" }
        require(rounds in 1..Int.MAX_VALUE) { "Bad rounds" }
        return buildJsonObject {
            put("username", username)
            put("encryption", encryption)
            put("key", key)
            put("salt", requireNotNull(json.text("salt")) { "No salt" })
            put("hashRounds", rounds)
        }
    }

    private fun encode(bytes: ByteArray) = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
}
