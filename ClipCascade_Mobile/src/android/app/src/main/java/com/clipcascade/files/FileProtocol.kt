package com.clipcascade.files

import java.nio.ByteBuffer
import java.security.GeneralSecurityException
import java.security.SecureRandom
import java.util.Base64
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put

// Messages, keys and records of docs/v1/FILE_SHARE.md. Only the files whose
// names start with "Android" need a phone; scripts/v1/android_core_tests.sh
// runs the others on any computer.

internal const val CHUNK = 256 * 1024
internal const val TAG_LENGTH = 16
internal const val MAX_FILES = 500
internal const val MAX_TEXT_FRAME = 64 * 1024
private const val MAX_SIZE = 1L shl 53

internal data class OfferedFile(val name: String, val size: Long)

/** What two devices say to each other through the server. */
internal sealed class Body(val op: String) {
    abstract val transfer: UUID

    class Offer(
        override val transfer: UUID, val secret: ByteArray, val files: List<OfferedFile>,
        val addresses: List<String>, val port: Int,
    ) : Body("offer")

    class Accept(override val transfer: UUID, val addresses: List<String>, val port: Int) : Body("accept")
    class Decline(override val transfer: UUID, val reason: String) : Body("decline")
    class Relay(override val transfer: UUID) : Body("relay")
    class Cancel(override val transfer: UUID, val reason: String) : Body("cancel")

    fun toJson(): JsonObject = buildJsonObject {
        put("op", op)
        put("transfer", transfer.toString())
        when (val body = this@Body) {
            is Offer -> {
                put("secret", Base64.getEncoder().encodeToString(body.secret))
                put("files", buildJsonArray { body.files.forEach { add(fileJson(it)) } })
                put("addresses", JsonArray(body.addresses.map { JsonPrimitive(it) }))
                put("port", body.port)
            }
            is Accept -> {
                put("addresses", JsonArray(body.addresses.map { JsonPrimitive(it) }))
                put("port", body.port)
            }
            is Decline -> put("reason", body.reason)
            is Cancel -> put("reason", body.reason)
            is Relay -> Unit
        }
    }

    companion object {
        fun fileJson(file: OfferedFile) = buildJsonObject {
            put("name", file.name)
            put("size", file.size)
        }

        /** Null for something newer than this version. Throws for something broken. */
        fun parse(json: JsonObject): Body? {
            val transfer = requireNotNull(uuid(json.text("transfer"))) { "No transfer id" }
            return when (json.text("op")) {
                "offer" -> Offer(transfer, secret(json), files(json), addresses(json), port(json))
                "accept" -> Accept(transfer, addresses(json), port(json))
                "decline" -> Decline(transfer, json.text("reason").orEmpty())
                "relay" -> Relay(transfer)
                "cancel" -> Cancel(transfer, json.text("reason").orEmpty())
                else -> null
            }
        }

        private fun secret(json: JsonObject): ByteArray =
            Base64.getDecoder().decode(json.text("secret").orEmpty()).also { require(it.size == 32) { "Bad secret" } }

        private fun files(json: JsonObject): List<OfferedFile> {
            val files = json["files"] as? JsonArray
            require(files != null && files.size in 1..MAX_FILES) { "Bad number of files" }
            return files.map { entry ->
                require(entry is JsonObject)
                val name = requireNotNull(entry.text("name")?.let(FileNames::received)) { "Bad name" }
                val size = requireNotNull(entry.number("size")) { "Bad size" }
                require(size in 0..MAX_SIZE) { "Bad size" }
                OfferedFile(name, size)
            }.also { all ->
                // Together they stay countable too.
                require(all.sumOf { it.size.toDouble() } <= MAX_SIZE) { "Too large" }
            }
        }

        private fun addresses(json: JsonObject): List<String> =
            (json["addresses"] as? JsonArray).orEmpty().take(8)
                .mapNotNull { (it as? JsonPrimitive)?.takeIf(JsonPrimitive::isString)?.content }

        private fun port(json: JsonObject): Int = json.number("port")?.takeIf { it in 0..65535 }?.toInt() ?: 0
    }
}

internal fun JsonObject.text(key: String): String? =
    (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull

internal fun JsonObject.number(key: String): Long? =
    (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.longOrNull

private val uuidForm = Regex("[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")

internal fun uuid(text: String?): UUID? = text?.takeIf(uuidForm::matches)?.let(UUID::fromString)

internal fun UUID.bytes(): ByteArray =
    ByteBuffer.allocate(16).putLong(mostSignificantBits).putLong(leastSignificantBits).array()

internal fun ByteBuffer.uuid() = UUID(getLong(), getLong())

/** Throws for anything but an object, also for one nested so deep that reading it would fail in a worse way. */
internal fun parseObject(text: String): JsonObject {
    var depth = 0
    var quoted = false
    var index = 0
    while (index < text.length) {
        when (text[index]) {
            '\\' -> if (quoted) index++
            '"' -> quoted = !quoted
            '{', '[' -> if (!quoted) require(++depth <= 16) { "Nested too deep" }
            '}', ']' -> if (!quoted) depth--
        }
        index++
    }
    return requireNotNull(Json.parseToJsonElement(text) as? JsonObject) { "Not an object" }
}

internal object FileCrypto {
    const val SENDER = 1
    const val RECEIVER = 2
    private const val NONCE_LENGTH = 12
    private val random = SecureRandom()

    fun randomBytes(count: Int) = ByteArray(count).also(random::nextBytes)

    private fun hmac(key: ByteArray, vararg parts: ByteArray): ByteArray = Mac.getInstance("HmacSHA256").run {
        init(SecretKeySpec(key, "HmacSHA256"))
        parts.forEach(::update)
        doFinal()
    }

    /** HKDF-SHA256 for 32 bytes, which is a single round. No salt counts as 32 zeros. */
    internal fun hkdf(input: ByteArray, salt: ByteArray?, info: String): ByteArray =
        hmac(hmac(salt ?: ByteArray(32), input), info.toByteArray(), byteArrayOf(1))

    fun signalKey(shared: ByteArray) = hkdf(shared, null, "clipcascade files signal v1")

    fun recordKey(secret: ByteArray, transfer: UUID, way: String, direction: String) =
        hkdf(secret, transfer.bytes(), "clipcascade files $way $direction v1")

    fun connectProof(secret: ByteArray, transfer: UUID, role: Int) =
        hmac(secret, "connect".toByteArray(), transfer.bytes(), byteArrayOf(role.toByte()))

    fun acceptProof(secret: ByteArray, transfer: UUID, role: Int) =
        hmac(secret, "accept".toByteArray(), transfer.bytes(), byteArrayOf(role.toByte()))

    fun seal(key: ByteArray, from: String, to: String, body: JsonObject, nonce: ByteArray = randomBytes(NONCE_LENGTH)): JsonObject {
        val sealed = cipher(Cipher.ENCRYPT_MODE, key, nonce, from, to).doFinal(body.toString().toByteArray())
        return buildJsonObject { put("sealed", Base64.getEncoder().encodeToString(nonce + sealed)) }
    }

    fun open(key: ByteArray, from: String, to: String, sealed: String): JsonObject {
        val bytes = Base64.getDecoder().decode(sealed)
        if (bytes.size < NONCE_LENGTH + TAG_LENGTH) throw GeneralSecurityException("Too short")
        val plain = cipher(Cipher.DECRYPT_MODE, key, bytes.copyOf(NONCE_LENGTH), from, to)
            .doFinal(bytes, NONCE_LENGTH, bytes.size - NONCE_LENGTH)
        return parseObject(plain.toString(Charsets.UTF_8))
    }

    private fun cipher(mode: Int, key: ByteArray, nonce: ByteArray, from: String, to: String) =
        Cipher.getInstance("AES/GCM/NoPadding").apply {
            init(mode, SecretKeySpec(key, "AES"), GCMParameterSpec(TAG_LENGTH * 8, nonce))
            updateAAD("$from|$to".toByteArray())
        }
}

/** In plain, to a device that cannot open what this one sends. It has no transfer id for the same reason. */
internal val encryptionDiffers = buildJsonObject {
    put("op", "decline")
    put("transfer", JsonNull)
    put("reason", "encryption")
}

internal object Record {
    const val FILE_START = 1
    const val DATA = 2
    const val FILE_END = 3
    const val ALL_SENT = 4
    const val PROGRESS = 5
    const val ALL_SAVED = 6
}

/** The records of one direction. Each one takes the next number, so none can be left out, repeated or swapped. */
internal class RecordCipher(key: ByteArray) {
    private val key = SecretKeySpec(key, "AES")
    private val cipher = Cipher.getInstance("AES/GCM/NoPadding")
    private var counter = 0L

    /** [plain] starts with the type of the record. */
    fun seal(plain: ByteArray, length: Int = plain.size): ByteArray = next(Cipher.ENCRYPT_MODE).doFinal(plain, 0, length)

    fun seal(type: Int, content: ByteArray = ByteArray(0)): ByteArray = seal(byteArrayOf(type.toByte()) + content)

    /** Throws a GeneralSecurityException for anything but the next record. */
    fun open(sealed: ByteArray): ByteArray {
        if (sealed.size <= TAG_LENGTH) throw GeneralSecurityException("Too short")
        return next(Cipher.DECRYPT_MODE).doFinal(sealed)
    }

    private fun next(mode: Int): Cipher {
        val nonce = ByteBuffer.allocate(12).putInt(0).putLong(counter++).array()
        cipher.init(mode, key, GCMParameterSpec(TAG_LENGTH * 8, nonce))
        return cipher
    }
}
