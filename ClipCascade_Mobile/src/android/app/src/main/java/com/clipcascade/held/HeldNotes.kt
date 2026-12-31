package com.clipcascade.held

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.FileNames
import com.clipcascade.files.TAG_LENGTH
import com.clipcascade.files.number
import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import com.clipcascade.keys.KEY_LENGTH
import com.clipcascade.keys.Letters
import com.clipcascade.keys.NONCE_LENGTH
import com.clipcascade.keys.gcm
import java.security.GeneralSecurityException
import javax.crypto.Cipher
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** What the receiver needs before the content, docs/v1/HELD.md, section 2. All but [key] is only for showing. */
internal class HeldNote(val key: ByteArray, val name: String, val count: Int, val folders: Int, val bytes: Long, val from: String) {
    fun toJson(): ByteArray = buildJsonObject {
        put("v", 1)
        put("key", Letters.of(key))
        put("name", name)
        put("count", count)
        put("folders", folders)
        put("bytes", bytes)
        put("from", from)
    }.toString().toByteArray()

    companion object {
        /** Whatever could turn a text around, hide it or start a new line, as in SignedInDevices.js. */
        private val notShown = Regex("[\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff]")
        private const val MOST_NAME = 64

        /** What a device calls itself, fit for the screen. */
        fun deviceName(text: String): String {
            val name = text.replace(notShown, "").trim()
            return if (name.codePointCount(0, name.length) <= MOST_NAME) name else name.substring(0, name.offsetByCodePoints(0, MOST_NAME))
        }

        /** Throws an IllegalArgumentException for anything else. */
        fun read(json: ByteArray): HeldNote {
            val note = parseObject(json.toString(Charsets.UTF_8))
            require(note.number("v") == 1L) { "Newer" }
            val count = (note.number("count") ?: 1).coerceIn(1, Int.MAX_VALUE.toLong()).toInt()
            return HeldNote(
                Letters.read(note.text("key"), KEY_LENGTH), FileNames.outgoing(note.text("name").orEmpty()), count,
                (note.number("folders") ?: 0).coerceIn(0, count.toLong()).toInt(), maxOf(0, note.number("bytes") ?: 0),
                deviceName(note.text("from").orEmpty()),
            )
        }
    }
}

/** The note of a parcel for the device [to] of the same account. The account's key seals it. */
internal class DeviceNote(accountKey: ByteArray, id: String, to: String) {
    private val key = FileCrypto.hkdf(accountKey, null, NAME)
    private val place = NAME.toByteArray() + Letters.read(id, HeldEntry.ID_LENGTH) + 0 + to.toByteArray()

    fun seal(note: HeldNote, nonce: ByteArray = FileCrypto.randomBytes(NONCE_LENGTH)): ByteArray =
        nonce + gcm(Cipher.ENCRYPT_MODE, key, nonce, place).doFinal(note.toJson())

    /** Null when it is not for this device, or made with another key. */
    fun open(sealed: ByteArray): HeldNote? = try {
        require(sealed.size > NONCE_LENGTH + TAG_LENGTH) { "Too short" }
        HeldNote.read(gcm(Cipher.DECRYPT_MODE, key, sealed.copyOf(NONCE_LENGTH), place).doFinal(sealed, NONCE_LENGTH, sealed.size - NONCE_LENGTH))
    } catch (_: GeneralSecurityException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    }

    private companion object {
        const val NAME = "clipcascade held note v1"
    }
}
