package com.clipcascade.keys

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.TAG_LENGTH
import java.nio.ByteBuffer
import java.security.GeneralSecurityException
import javax.crypto.Cipher

/** What a sealed packet holds. */
internal enum class Kind(val number: Int) {
    TEXT(1), IMAGE(2), FILES(3), SIGNAL(16);

    companion object {
        fun of(word: String) = entries.find { it.name.equals(word, ignoreCase = true) }
    }
}

/** A packet that is left out. [why] is a word of the test vectors: form, kind, otherKey, own, notForUs, old or changed. */
internal class Dropped(val why: String) : Exception(why)

/**
 * One connection of a device of an account with its own key, docs/v1/KEYS.md, section 5: what the device calls itself
 * on it, the numbers it has given out and those it has accepted. They begin and end together.
 */
internal class SealedLine(key: ByteArray, name: ByteArray = FileCrypto.randomBytes(NAME_LENGTH)) {
    private val sealKey = FileCrypto.hkdf(key, null, "clipcascade v2 sealed")
    private val keyId = AccountKeys.keyId(key)
    private val own = name.copyOf()
    private var sent = 0L
    private val accepted = HashMap<String, Long>()

    /** For the other devices. */
    val name: String = Letters.of(own)

    /** The table of numbers is never shortened, so then it takes a new connection. */
    val isFull: Boolean @Synchronized get() = accepted.size >= MOST_SENDERS

    /** A packet on its way out. [front] and [nonce] stand before what [cipher] gives. */
    class Sealing(val front: ByteArray, val nonce: ByteArray, val cipher: Cipher)

    /**
     * Takes the next number. Whoever calls this hands the packet to the connection before anybody else may take
     * another one, so that the numbers leave in order. A packet that is given up leaves a gap, which is fine.
     */
    @Synchronized fun startSealing(
        kind: Kind, receivers: List<ByteArray>, nonce: ByteArray = FileCrypto.randomBytes(NONCE_LENGTH), number: Long? = null,
    ): Sealing {
        require(receivers.size in 1..MOST_RECEIVERS && receivers.all { it.size == NAME_LENGTH }) { "Bad receivers" }
        val front = ByteBuffer.allocate(FIXED + NAME_LENGTH * receivers.size)
            .put(VERSION).put(kind.number.toByte()).put(keyId).put(own)
            .putLong(number ?: ++sent) // Not a default value: those are worked out before the lock is taken.
            .putShort(receivers.size.toShort())
        receivers.forEach(front::put)
        return Sealing(front.array(), nonce, gcm(Cipher.ENCRYPT_MODE, sealKey, nonce, AAD + front.array()))
    }

    fun seal(kind: Kind, receivers: List<ByteArray>, plain: ByteArray): ByteArray =
        startSealing(kind, receivers).run { front + nonce + cipher.doFinal(plain) }

    /** A packet that has passed all checks but the last. [start]: where its content begins, which the tag follows. */
    class Opening(val sender: String, val number: Long, val start: Int, val cipher: Cipher)

    /** [head] is the packet, or enough of its beginning, [length] how long all of it is. Throws [Dropped]. */
    @Synchronized fun startOpening(head: ByteArray, length: Int, kind: Kind?): Opening {
        if (head.size < FIXED || head[0] != VERSION) throw Dropped("form")
        val fields = ByteBuffer.wrap(head)
        val number = fields.getLong(NUMBER_AT)
        val count = fields.getShort(COUNT_AT).toInt() and 0xffff
        val front = FIXED + NAME_LENGTH * count
        if (count !in 1..MOST_RECEIVERS || number !in 1..MOST_NUMBER || length < front + NONCE_LENGTH + TAG_LENGTH ||
            head.size < front + NONCE_LENGTH) throw Dropped("form")
        if (kind == null || head[1].toInt() != kind.number) throw Dropped("kind")
        if (!head.copyOfRange(2, SENDER_AT).contentEquals(keyId)) throw Dropped("otherKey")
        val from = head.copyOfRange(SENDER_AT, NUMBER_AT)
        if (from.contentEquals(own)) throw Dropped("own")
        if ((FIXED until front step NAME_LENGTH).none { head.copyOfRange(it, it + NAME_LENGTH).contentEquals(own) }) throw Dropped("notForUs")
        val sender = Letters.of(from)
        if (number <= (accepted[sender] ?: 0)) throw Dropped("old")
        val nonce = head.copyOfRange(front, front + NONCE_LENGTH)
        return Opening(sender, number, front + NONCE_LENGTH, gcm(Cipher.DECRYPT_MODE, sealKey, nonce, AAD + head.copyOf(front)))
    }

    /** Once it has opened: another one of this sender may have come in between. Throws [Dropped]. */
    @Synchronized fun accept(opening: Opening) {
        if (opening.number <= (accepted[opening.sender] ?: 0)) throw Dropped("old")
        accepted[opening.sender] = opening.number
    }

    /** What is in the packet. Throws [Dropped]. */
    fun open(kind: Kind?, packet: ByteArray): ByteArray {
        val opening = startOpening(packet, packet.size, kind)
        val content = try {
            opening.cipher.doFinal(packet, opening.start, packet.size - opening.start)
        } catch (_: GeneralSecurityException) {
            throw Dropped("changed")
        }
        accept(opening)
        return content
    }

    companion object {
        const val NAME_LENGTH = 16
        const val MOST_RECEIVERS = 256
        const val MOST_SENDERS = 4096
        private const val VERSION: Byte = 2
        private const val MOST_NUMBER = (1L shl 53) - 1
        private const val SENDER_AT = 10
        private const val NUMBER_AT = 26
        private const val COUNT_AT = 34
        private const val FIXED = 36
        private val AAD = "clipcascade sealed v2".toByteArray()

        /** How much of a packet [startOpening] needs at most. */
        const val HEAD = FIXED + NAME_LENGTH * MOST_RECEIVERS + NONCE_LENGTH

        /** The name of another device, or null when it has none or it is malformed. */
        fun name(text: String?): ByteArray? = try {
            Letters.read(text, NAME_LENGTH)
        } catch (_: IllegalArgumentException) {
            null
        }
    }
}
