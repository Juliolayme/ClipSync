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
import com.clipcascade.share.ShareCrypto
import java.security.GeneralSecurityException
import javax.crypto.Cipher
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** What the receiver needs before the content, docs/v1/HELD.md, section 2. All but [key] is only for showing. What a stranger says has to be true all the same, see [Unpacker]. */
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

/** Seals notes with one [key]. [place] says what the note belongs to, and takes part in it. */
internal open class NoteSeal(private val key: ByteArray, private val place: ByteArray) {
    fun seal(note: HeldNote, nonce: ByteArray = FileCrypto.randomBytes(NONCE_LENGTH)): ByteArray =
        nonce + gcm(Cipher.ENCRYPT_MODE, key, nonce, place).doFinal(note.toJson())

    /** Null when it belongs to something else, or was made with another key. */
    fun open(sealed: ByteArray): HeldNote? = try {
        require(sealed.size > NONCE_LENGTH + TAG_LENGTH) { "Too short" }
        HeldNote.read(gcm(Cipher.DECRYPT_MODE, key, sealed.copyOf(NONCE_LENGTH), place).doFinal(sealed, NONCE_LENGTH, sealed.size - NONCE_LENGTH))
    } catch (_: GeneralSecurityException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    }

    protected companion object {
        fun id(id: String) = Letters.read(id, HeldEntry.ID_LENGTH)
    }
}

/** The note of a parcel for the device [to] of the same account. The account's key seals it. */
internal class DeviceNote(accountKey: ByteArray, id: String, to: String) :
    NoteSeal(FileCrypto.hkdf(accountKey, null, NAME), NAME.toByteArray() + id(id) + 0 + to.toByteArray()) {
    private companion object {
        const val NAME = "clipcascade held note v1"
    }
}

/** The note of a parcel for whoever has the link with [secret]. */
internal class LinkNote(secret: ByteArray, id: String) : NoteSeal(FileCrypto.hkdf(secret, null, NAME), NAME.toByteArray() + id(id)) {
    private companion object {
        const val NAME = "clipcascade link v1"
    }
}

/** The note of a parcel that came through a receive link: [visitor] is the key that stands before it, [shared] what both arrive at. */
internal class InboxNote(shared: ByteArray, visitor: ByteArray, owner: ByteArray, id: String, inbox: String) :
    NoteSeal(FileCrypto.hkdf(shared, null, NAME.toByteArray() + visitor + owner), NAME.toByteArray() + id(id) + id(inbox)) {
    companion object {
        private const val NAME = "clipcascade inbox v1"

        /** Null when it was not made for this link. */
        fun open(owner: ShareCrypto.KeyPair, id: String, inbox: String, note: ByteArray): HeldNote? {
            if (note.size <= ShareCrypto.PUBLIC_KEY_LENGTH) return null
            val visitor = note.copyOf(ShareCrypto.PUBLIC_KEY_LENGTH)
            return try {
                InboxNote(owner.agree(visitor), visitor, owner.publicKey, id, inbox).open(note.copyOfRange(visitor.size, note.size))
            } catch (_: GeneralSecurityException) {
                null
            }
        }
    }
}
