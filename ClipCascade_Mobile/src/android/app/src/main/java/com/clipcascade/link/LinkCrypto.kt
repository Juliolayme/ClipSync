package com.clipcascade.link

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.TAG_LENGTH
import com.clipcascade.files.number
import com.clipcascade.files.parseObject
import com.clipcascade.files.text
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

    /** What the phone needs to ask for the sign-in: {claimKey, ticket}. The ticket is new each time. */
    fun start(secret: String): JsonObject = buildJsonObject {
        put("claimKey", encode(claimKey(secret(secret))))
        put("ticket", encode(FileCrypto.randomBytes(LENGTH)))
    }

    /** The account in the box: {username, encryption, key, salt, hashRounds}. */
    fun openBox(secret: String, box: String): JsonObject {
        val bytes = Base64.getUrlDecoder().decode(box)
        if (bytes.size < NONCE_LENGTH + TAG_LENGTH) throw GeneralSecurityException("Too short")
        val plain = Cipher.getInstance("AES/GCM/NoPadding").run {
            init(Cipher.DECRYPT_MODE, SecretKeySpec(boxKey(secret(secret)), "AES"),
                GCMParameterSpec(TAG_LENGTH * 8, bytes, 0, NONCE_LENGTH))
            updateAAD(AAD.toByteArray())
            doFinal(bytes, NONCE_LENGTH, bytes.size - NONCE_LENGTH)
        }
        return account(parseObject(plain.toString(Charsets.UTF_8)))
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
