package com.clipcascade.files

import java.util.UUID
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** Files between devices of an account with its own key: docs/v1/KEYS.md, section 5, "Messages about files". */
class FileAccountKeyTest : TestDevices() {
    private val own = ByteArray(32) { (it * 7).toByte() }

    @Before fun aNewServer() { hub.words = true }

    private fun phone(name: String, direct: Boolean = true, accountKey: ByteArray = own) =
        Phone(name, null, direct = direct, accountKey = accountKey)

    private fun bodies() = hub.messages.map(::parseObject).filter { it.text("type") == "MESSAGE" }.map { it["body"] as JsonObject }
    private fun Phone.saysTo(other: Phone, body: String) = client.send("""{"type":"MESSAGE","to":"${other.client.id}","body":$body}""")
    private fun Phone.warns() = engine.state().toString().contains("\"otherKey\":true")

    @Test fun bothWaysAndTheServerSeesNothing() {
        for (direct in listOf(true, false)) {
            val here = phone("here", direct)
            val there = phone("there", direct)
            val file = Memory(bytes(600_001), "Phim gia đình.mp4")
            for ((from, to) in listOf(here to there, there to here)) {
                from.send(to, file)
                from.ends("done", from.transfers().lastIndex)
                to.ends("done", to.transfers().lastIndex)
                assertArrayEquals(file.content, to.saved.values.last())
            }
            assertTrue(here.dropped.isEmpty() && there.dropped.isEmpty())
            hub.clients.toList().forEach { it.leave() }
        }
        assertTrue(bodies().isNotEmpty() && bodies().all { it.keys == setOf("sealed2") })
        assertFalse(hub.messages.joinToString().contains("Phim"))
    }

    @Test fun aLongOfferStillFitsIntoAFrame() {
        val here = phone("here")
        val there = phone("there")
        here.send(there, *Array(500) { Memory(ByteArray(1), "Ảnh chụp ở Đà Lạt với cả nhà ngày thứ $it của chuyến đi.jpg") })
        until("all of them") { there.saved.size == 500 }
    }

    @Test fun nothingReadableAndNothingInTheOlderFormIsTaken() {
        val here = phone("here")
        val there = phone("there")
        until("both") { here.others().size == 1 && there.others().size == 1 }
        val offer = Body.Offer(UUID.randomUUID(), ByteArray(32), listOf(OfferedFile("a", 1)), emptyList(), 0).toJson()
        here.saysTo(there, offer.toString())
        here.saysTo(there, FileCrypto.seal(FileCrypto.signalKey(own), here.client.id, there.client.id, offer).toString())
        here.saysTo(there, """{"sealed2":"not a packet"}""")
        here.saysTo(there, """{"op":"decline","transfer":null,"reason":"encryption"}""")
        until("all were looked at") { there.dropped.size == 4 }
        assertEquals(listOf("form", "form", "form", "form"), there.dropped.toList())
        assertTrue(there.transfers().isEmpty())
        // Nobody gets an answer to that.
        assertEquals(4, bodies().size)
    }

    @Test fun whatWasRecordedIsNoMessage() {
        val here = phone("here")
        val there = phone("there")
        here.send(there, Memory(bytes(1000), "a"))
        here.ends("done")
        there.ends("done")
        val offer = bodies().first().toString()
        here.saysTo(there, offer)
        until("it was looked at") { there.dropped.size == 1 }
        // After a new connection it has another name.
        there.client.leave()
        there.comeBack()
        until("it is back") { here.others().size == 1 }
        here.saysTo(there, offer)
        until("it was looked at again") { there.dropped.size == 2 }
        assertEquals(listOf("old", "notForUs"), there.dropped.toList())
        assertEquals(1, there.transfers().size)
    }

    @Test fun anotherKeyIsToldOnceForEachConnection() {
        val here = phone("here")
        val there = phone("there", accountKey = ByteArray(32))
        here.send(there, Memory(bytes(1), "a"))
        until("it is told") { there.warns() }
        here.ends("noAnswer")
        assertFalse(here.warns())
        assertTrue(there.dropped.all { it == "otherKey" })
        there.client.leave()
        there.comeBack()
        assertFalse(there.warns())
    }

    @Test fun aDeviceWithoutANameGetsNothing() {
        val here = phone("here")
        val older = Phone("older", key)
        until("both") { here.others().size == 1 }
        here.send(older, Memory(bytes(1), "a"))
        until("it ends") { here.outcomes().singleOrNull() != null }
        assertTrue(bodies().none { "sealed2" in it })
    }

    @Test fun eachConnectionHasItsOwnName() {
        val here = phone("here")
        val first = here.client.session
        here.client.leave()
        here.comeBack()
        assertEquals(22, first!!.length)
        assertNotEquals(first, here.client.session)
    }

    @Test fun aTransferGoesOnAfterBothHaveNewNames() {
        val here = phone("here")
        val there = phone("there")
        val large = Memory(bytes(9_000_000), "lớn.bin")
        val third = phone("third")
        there.writing = { if (it in 3_000_000..3_300_000 && there.client.open) here.loseNetwork() else Thread.sleep(1) }
        here.send(there, large)
        until("it waits") { here.phases() == listOf("paused") || here.phases() == listOf("moving") && !here.client.open }
        here.comeBack()
        there.writing = {}
        here.ends("done")
        there.ends("done")
        assertArrayEquals(large.content, there.saved.values.single())
        assertTrue(third.dropped.isEmpty())
    }
}
