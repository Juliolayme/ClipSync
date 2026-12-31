package com.clipcascade.keys

import com.clipcascade.files.number
import com.clipcascade.files.text
import java.util.concurrent.CountDownLatch
import kotlin.concurrent.thread
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Section 5 of docs/v1/KEYS.md against docs/v1/keys_vectors.json. */
class SealedLineTest {
    private val key = bytes(vectors.text("accountKey"))
    private val receiver = bytes(vectors.text("receiver"))

    private fun JsonObject.receivers() = (this["receivers"] as JsonArray).map { bytes((it as JsonPrimitive).content) }
    private fun why(action: () -> Unit) = assertThrows(Dropped::class.java) { action() }.why

    @Test fun packetsAreSealedAsInTheVectors() {
        for (one in vectors.list("good")) {
            val sender = SealedLine(key, bytes(one.text("sender")))
            val sealing = sender.startSealing(Kind.of(one.text("kind")!!)!!, one.receivers(), bytes(one.text("nonce")), one.number("number")!!)
            val packet = sealing.front + sealing.nonce + sealing.cipher.doFinal(bytes(one.text("plain")))
            assertArrayEquals(one.text("name"), bytes(one.text("sealed")), packet)
        }
    }

    @Test fun goodPacketsOpenOnce() {
        for (one in vectors.list("good")) {
            val line = SealedLine(key, receiver)
            val kind = Kind.of(one.text("kind")!!)
            assertArrayEquals(one.text("name"), bytes(one.text("plain")), line.open(kind, bytes(one.text("sealed"))))
            assertEquals("old", why { line.open(kind, bytes(one.text("sealed"))) })
        }
    }

    @Test fun badPacketsAreDroppedForTheReasonInTheVectors() {
        for (one in vectors.list("bad")) {
            // "from before this device connected anew": there it has another name than the receiver of the others.
            val line = SealedLine(key, receiver)
            val last = one.number("last")!!
            val sender = bytes("AQIDBAUGBwgJCgsMDQ4PEA")
            if (last > 0) line.accept(SealedLine.Opening(Letters.of(sender), last, 0, javax.crypto.Cipher.getInstance("AES/GCM/NoPadding")))
            val name = one.text("name")
            val anew = if (one.text("why") == "notForUs") SealedLine(key, ByteArray(16) { 9 }) else line
            assertEquals(name, one.text("why"), why { anew.open(Kind.of(one.text("as")!!), bytes(one.text("sealed"))) })
        }
    }

    @Test fun twoDevicesAndThreeConnections() {
        val one = SealedLine(key)
        val two = SealedLine(key)
        val names = listOf(SealedLine.name(two.name)!!)
        val first = one.seal(Kind.TEXT, names, "a".toByteArray())
        val second = one.seal(Kind.TEXT, names, "b".toByteArray())
        assertEquals("b", two.open(Kind.TEXT, second).decodeToString())
        // An older text never replaces a newer one of the same sender.
        assertEquals("old", why { two.open(Kind.TEXT, first) })
        assertEquals("notForUs", why { SealedLine(key).open(Kind.TEXT, second) })
        assertEquals("own", why { one.open(Kind.TEXT, one.seal(Kind.TEXT, listOf(SealedLine.name(one.name)!!), ByteArray(0))) })
        assertEquals("otherKey", why { SealedLine(ByteArray(32), SealedLine.name(two.name)!!).open(Kind.TEXT, second) })
        assertEquals("kind", why { two.open(null, one.seal(Kind.TEXT, names, ByteArray(0))) })
        // One with a gap in front, because the one before was given up.
        one.startSealing(Kind.TEXT, names)
        assertEquals("c", two.open(Kind.TEXT, one.seal(Kind.TEXT, names, "c".toByteArray())).decodeToString())
        assertNotEquals(one.name, SealedLine(key).name)
    }

    @Test fun aPacketThatDidNotOpenTakesNoNumber() {
        val one = SealedLine(key)
        val two = SealedLine(key)
        val packet = one.seal(Kind.SIGNAL, listOf(SealedLine.name(two.name)!!), "x".toByteArray())
        val changed = packet.copyOf().also { it[it.size - 1] = (it[it.size - 1].toInt() xor 1).toByte() }
        assertEquals("changed", why { two.open(Kind.SIGNAL, changed) })
        assertEquals("x", two.open(Kind.SIGNAL, packet).decodeToString())
    }

    @Test fun ofTwoThatOpenAtTheSameTimeTheOlderOneIsDropped() {
        val one = SealedLine(key)
        val two = SealedLine(key)
        val packets = List(2) { one.seal(Kind.TEXT, listOf(SealedLine.name(two.name)!!), ByteArray(4)) }
        val openings = packets.map { two.startOpening(it.copyOf(SealedLine.HEAD.coerceAtMost(it.size)), it.size, Kind.TEXT) }
        two.accept(openings[1])
        assertEquals("old", why { two.accept(openings[0]) })
        assertEquals("old", why { two.accept(openings[1]) })
    }

    @Test fun numbersAreGivenOutOnceAlsoToManyAtATime() {
        val one = SealedLine(key)
        val two = SealedLine(key)
        val names = listOf(SealedLine.name(two.name)!!)
        val packets = java.util.concurrent.ConcurrentLinkedQueue<ByteArray>()
        val go = CountDownLatch(1)
        List(8) { thread { go.await(); repeat(50) { packets.add(one.seal(Kind.TEXT, names, ByteArray(1))) } } }
            .also { go.countDown() }.forEach { it.join() }
        assertEquals(400, packets.map { it.copyOfRange(26, 34).toList() }.toSet().size)
    }

    @Test fun theTableIsNeverShortened() {
        val line = SealedLine(key)
        val names = listOf(SealedLine.name(line.name)!!)
        repeat(SealedLine.MOST_SENDERS - 1) { line.open(Kind.TEXT, SealedLine(key).seal(Kind.TEXT, names, ByteArray(1))) }
        assertFalse(line.isFull)
        line.open(Kind.TEXT, SealedLine(key).seal(Kind.TEXT, names, ByteArray(1)))
        assertTrue(line.isFull)
    }

    @Test fun namesOfOtherDevices() {
        assertArrayEquals(receiver, SealedLine.name(vectors.text("receiver")))
        for (bad in listOf(null, "", "AAEC", "ISIjJCUmJygpKissLS4vMB", "ISIjJCUmJygpKissLS4vMA==", "ISIjJCUmJygpKissLS4v+A")) {
            assertNull(bad, SealedLine.name(bad))
        }
    }

    @Test fun badReceiversTakeNoPacket() {
        for (bad in listOf(emptyList(), listOf(ByteArray(15)), List(257) { ByteArray(16) })) {
            assertThrows(IllegalArgumentException::class.java) { SealedLine(key).startSealing(Kind.TEXT, bad) }
        }
    }
}
