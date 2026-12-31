package com.clipcascade.files

import org.junit.Assert.assertEquals
import org.junit.Test

/** What the connection for files says about files that the server keeps: docs/v1/HELD.md, section 4. */
class HeldSignalsTest : TestDevices() {
    @Test fun onlyASealedLoginTakesParcels() {
        Phone("clear", null)
        Phone("older", key)
        Phone("own key", null, accountKey = ByteArray(32))
        assertEquals(listOf("resume folders", "resume folders pins held", "resume folders pins held"), hub.clients.map { it.features })
    }

    @Test fun theServerIsAskedWhenItSaysSoAndWithEachListOfDevices() {
        val here = Phone("here", key)
        until("the list with itself") { here.looks.get() == 1 }
        val there = Phone("there", key)
        until("another device") { here.looks.get() == 2 }
        here.client.deliver("""{"type":"HELD"}""")
        until("something new") { here.looks.get() == 3 }
        there.client.leave()
        until("it is off now") { here.looks.get() == 4 }
    }
}
