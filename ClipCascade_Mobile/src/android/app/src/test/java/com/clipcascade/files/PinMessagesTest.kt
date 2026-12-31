package com.clipcascade.files

import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** Messages about pinned items on their way between two devices: docs/v1/PINS.md, section 3. */
class PinMessagesTest : TestDevices() {
    private val own = ByteArray(32) { (it * 7).toByte() }
    private val message = parseObject("""{"op":"pins","state":[["tAjG_ypugLoECIqYptsnRKHDrpygvGxixcvVW2wcp_GU",1,3,5]],"ask":true}""")

    @Before fun aNewServer() { hub.words = true }

    private fun bodies() = hub.messages.map(::parseObject).filter { it.text("type") == "MESSAGE" }.map { it["body"] as JsonObject }
    private fun together(here: Phone, there: Phone) = until("both") { here.others().size == 1 && there.others().size == 1 }

    @Test fun theyArriveSealedInBothKindsOfAccounts() {
        for (accountKey in listOf(null, own)) {
            val here = Phone("here", if (accountKey == null) key else null, accountKey = accountKey)
            val there = Phone("there", if (accountKey == null) key else null, accountKey = accountKey)
            together(here, there)
            assertTrue(here.engine.sendPins(there.client.id, message))
            until("the message") { there.pins.size == 1 }
            assertEquals(here.client.id to message, there.pins[0])
            assertEquals(setOf(if (accountKey == null) "sealed" else "sealed2"), bodies().last().keys)
            hub.clients.toList().forEach { it.leave() }
        }
    }

    @Test fun aPartOfFullSizeFitsIntoAFrame() {
        val here = Phone("here", null, accountKey = own)
        val there = Phone("there", null, accountKey = own)
        together(here, there)
        val part = parseObject("""{"op":"pins","part":"i${"A".repeat(43)}","at":10470000,"size":10485760,"sum":"${"A".repeat(43)}","age":315360000,"data":"${"A".repeat(40_000)}"}""")
        assertTrue(here.engine.sendPins(there.client.id, part)) // The hub checks the size.
        until("the part") { there.pins.size == 1 }
    }

    @Test fun nothingIsSaidOrHeardInTheClear() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        together(here, there)
        assertFalse(here.engine.sendPins(there.client.id, message))
        assertFalse(hub.messages.any { "pins" in it })
        here.client.send("""{"type":"MESSAGE","to":"${there.client.id}","body":$message}""")
        until("it was passed on") { bodies().size == 1 }
        Thread.sleep(100)
        assertTrue(there.pins.isEmpty())
    }

    @Test fun aDeviceWithoutTheWordHearsNothing() {
        hub.words = false
        val here = Phone("here", null, accountKey = own)
        val there = Phone("there", null, accountKey = own)
        together(here, there)
        assertFalse(here.engine.sendPins(there.client.id, message))
        assertFalse(here.engine.sendPins("nobody", message))
        assertTrue(bodies().isEmpty())
    }
}
