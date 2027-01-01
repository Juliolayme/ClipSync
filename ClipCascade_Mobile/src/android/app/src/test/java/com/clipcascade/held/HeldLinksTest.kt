package com.clipcascade.held

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.Source
import com.clipcascade.files.TestDevices.Memory
import com.clipcascade.files.TestDevices.Shelf
import com.clipcascade.files.number
import com.clipcascade.files.text
import com.clipcascade.held.TestHeldServer.Fault
import com.clipcascade.held.TestHeldServer.Login
import com.clipcascade.keys.Letters
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.random.Random
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** Links for people without an account, both kinds, from the phone that makes them: docs/v1/HELD.md, section 6. */
class HeldLinksTest {
    private val quick = HeldLimits(rest = 50, wait = 1_500, busy = 20, again = 100, report = 0)
    private val server = TestHeldServer()
    private val phones = ArrayList<Phone>()

    @After fun closeAll() = phones.forEach { it.held.close() }

    /** Without encryption, because links need none. */
    private inner class Phone(
        name: String, val login: Login = Login(Letters.of(FileCrypto.randomBytes(16)), name, "android").also(server.logins::add),
        override val linkVault: TestVault = TestVault(), override var taken: String = "",
    ) : HeldFiles.Host {
        val shelf = Shelf()
        @Volatile var wait: Long? = 0
        val held = HeldFiles(this, null, { server.requests(login) }, quick)

        init { phones.add(this) }

        fun comeOn(hasLinks: Boolean = true) = apply {
            login.isConnected = true
            login.tell = held::look
            held.connected(server.room(hasLinks))
            until("the server was asked") { held.links() !is JsonNull }
        }

        fun again() = Phone("again", login, linkVault, taken).also { held.close() }.comeOn()

        override fun receivesIn() = wait
        override fun storage() = shelf.storage()
        override fun deviceName() = login.name
        override fun changed() {}
        override fun busy(on: Boolean) {}

        fun state() = held.links() as JsonObject
        fun rows(kind: String) = (state()[kind] as JsonArray).map { it as JsonObject }
        fun transfer() = held.transfers().last()
        fun waits() = until("it waits") { held.transfers().lastOrNull()?.text("phase") == "paused" }
        fun ends(wanted: String) {
            until("the end") { held.transfers().lastOrNull()?.text("outcome") != null }
            assertEquals(wanted, transfer().text("outcome"))
        }

        /** A link that others can use. Answers its id. */
        fun link(vararg files: Source, folder: String? = null, downloads: Int = 0): String {
            val id = held.makeLink(files.toList(), folder, 86_400, downloads)
            until("the link is there") { held.transfers().any { it.text("id") == id && it.text("outcome") == "done" } }
            return id
        }

        fun inbox(mostBytes: Long = 1L shl 30): String {
            val answers = LinkedBlockingQueue<Pair<String?, String?>>()
            held.makeInbox(86_400, mostBytes) { id, reason -> answers.put(id to reason) }
            val (id, reason) = answers.poll(10, TimeUnit.SECONDS)!!
            assertNull(reason)
            return id!!
        }

        fun request(): JsonObject {
            until("somebody has sent something") { rows("requests").isNotEmpty() }
            return rows("requests").single()
        }
    }

    private fun until(what: String, seconds: Int = 20, condition: () -> Boolean) {
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds.toLong())
        while (!condition()) {
            if (System.nanoTime() > end) fail("Never happened: $what\n" + phones.joinToString("\n") { "${it.login.name} ${it.held.links()} ${it.held.transfers()}" })
            Thread.sleep(5)
        }
    }

    private fun bytes(size: Int) = Random(size).nextBytes(size)
    private fun parcels() = synchronized(server.parcels) { server.parcels.values.toList() }
    private fun asked(phone: Phone) = until("the server was asked again") { server.asked.clear(); phone.held.look(); Thread.sleep(30); "GET /held" in server.asked }

    /* Download links */

    @Test fun somebodyWithTheLinkGetsTheFiles() {
        val here = Phone("Máy của Lan").comeOn()
        val files = listOf(Memory(bytes(3_500_000), "Phim gia đình.mp4"), Memory(bytes(0), "trống.txt"), Memory(bytes(700), "ghi chú.txt"))
        val id = here.link(*files.toTypedArray(), downloads = 5)
        val address = here.held.linkAddress(id)!!
        assertTrue(address, Regex("https://clip\\.example\\.org/get#1,$id,[A-Za-z0-9_-]{43}").matches(address))
        assertEquals("link", here.transfer().text("kind"))
        assertTrue(files.all { it.released })

        val shelf = Shelf()
        val note = server.Visitor(address).load(shelf)
        assertEquals(listOf("Phim gia đình.mp4", "Máy của Lan"), listOf(note.name, note.from))
        assertEquals(files.map { it.name }, shelf.saved.keys.toList())
        for ((file, saved) in files.zip(shelf.saved.values)) assertArrayEquals(file.content, saved)

        asked(here)
        val row = here.rows("links").single()
        assertEquals(listOf("Phim gia đình.mp4", null), listOf(row.text("name"), row.text("end")))
        assertEquals(listOf(3L, 3_500_700L, 4L), listOf("files", "bytes", "left").map(row::number))
        assertTrue(row.number("until")!! - System.currentTimeMillis() in 86_300_000..86_500_000)
    }

    @Test fun aFolderGoesByItsName() {
        val here = Phone("here").comeOn()
        val id = here.link(*(1..40).map { Memory(bytes(it * 100), "Ảnh/Ngày ${it % 3}/$it.jpg") }.toTypedArray(), folder = "Ảnh")
        val shelf = Shelf()
        val note = server.Visitor(here.held.linkAddress(id)!!).load(shelf)
        assertEquals(listOf("Ảnh", 40, 1), listOf(note.name, note.count, note.folders))
        assertEquals(40, shelf.saved.size)
    }

    @Test fun neitherTheServerNorTheScreensGetTheSecret() {
        val here = Phone("here").comeOn()
        val id = here.link(Memory("nội dung".toByteArray(), "bí mật.txt"))
        val secret = here.held.linkAddress(id)!!.substringAfterLast(',')
        val inbox = here.inbox()
        val seen = parcels().single().asked.toString() + parcels().single().content.readText()
        for (word in listOf("bí mật", "nội dung", secret)) assertFalse(word, word in seen)
        val own = here.linkVault.text!!.substringAfter(inbox).substringAfter("\"secret\":\"").substringBefore('"')
        val shown = "${here.held.links()} ${here.held.transfers()} ${here.held.state()}"
        for (word in listOf(secret, own)) assertFalse(word in shown)
        assertFalse(own in here.held.linkAddress(inbox)!!)
    }

    @Test fun cancelledNothingStays() {
        val here = Phone("here").comeOn()
        server.fault = { if ("/records/1" in it.path) Fault.BEFORE else null }
        val id = here.held.makeLink(listOf(Memory(bytes(5_000_000), "a")), null, 3600, 0)
        here.waits()
        assertTrue(here.rows("links").isEmpty())
        here.held.cancel(id)
        here.ends("cancelled")
        until("it is forgotten") { parcels().isEmpty() && here.held.linkAddress(id) == null }
    }

    /** The answer to that comes when there is a network again. */
    @Test fun cancelledWithoutANetwork() {
        val here = Phone("here").comeOn()
        server.fault = { if ("/records/1" in it.path || it.method == "DELETE") Fault.BEFORE else null }
        val id = here.held.makeLink(listOf(Memory(bytes(5_000_000), "a")), null, 3600, 0)
        here.waits()
        here.held.cancel(id)
        here.ends("cancelled")
        server.fault = { null }
        until("it is forgotten") { parcels().isEmpty() && here.held.linkAddress(id) == null }
    }

    @Test fun linksOutliveTheAppAndHalfAnUploadDoesNot() {
        val here = Phone("here").comeOn()
        val id = here.link(Memory(bytes(10), "a"))
        val address = here.held.linkAddress(id)
        server.fault = { if ("/records/1" in it.path || it.method == "DELETE") Fault.BEFORE else null }
        val half = here.held.makeLink(listOf(Memory(bytes(5_000_000), "b")), null, 3600, 0)
        here.waits()
        val again = here.again()
        assertEquals(address, again.held.linkAddress(id))
        server.fault = { null }
        until("the half one is gone") { parcels().map { it.id } == listOf(id) && again.held.linkAddress(half) == null }
        assertEquals(listOf("a"), again.rows("links").map { it.text("name") })
    }

    /** All was there, and the app ended before it heard so. */
    @Test fun aLinkThatTheAppDidNotSeeFinishIsOne() {
        val here = Phone("here").comeOn()
        val id = here.link(Memory(bytes(10), "a"))
        here.linkVault.text = here.linkVault.text!!.replace("\"ready\":true", "\"ready\":false")
        val again = here.again()
        assertEquals(listOf(id), again.rows("links").map { it.text("id") })
        assertTrue(server.parcels.containsKey(id))
    }

    @Test fun howALinkEndedIsSaidOnce() {
        for ((state, end) in mapOf("usedUp" to "usedUp", "expired" to "expired", null to "gone")) {
            val here = Phone("here").comeOn()
            val id = here.link(Memory(bytes(10), "a"))
            if (state == null) synchronized(server.parcels) { server.parcels.remove(id) } else server.end(server.parcels[id]!!, state)
            here.held.look()
            until("it is said") { here.rows("links").singleOrNull()?.text("end") == end }
            assertEquals("a", here.rows("links").single().text("name"))
            // Also after a restart, as long as nobody has read it.
            val again = here.again()
            assertEquals(end, again.rows("links").single().text("end"))
            again.held.linksSeen()
            until("it goes") { again.rows("links").isEmpty() && parcels().isEmpty() }
            assertNull(again.held.linkAddress(id))
        }
    }

    @Test fun anotherDeviceKnowsNoNameAndCanDeleteIt() {
        val here = Phone("here").comeOn()
        val there = Phone("there").comeOn()
        val id = here.link(Memory(bytes(10_000), "a"))
        there.held.look()
        until("it is listed") { there.rows("links").isNotEmpty() }
        val row = there.rows("links").single()
        assertEquals("false", "${row["own"]}")
        assertNull(row.text("name"))
        assertEquals(parcels().single().plainBytes, row.number("bytes"))
        assertNull(there.held.linkAddress(id))
        there.held.removeLink(id)
        until("it is gone") { parcels().isEmpty() && there.rows("links").isEmpty() }
        here.held.look()
        until("the maker hears of it") { here.rows("links").single().text("end") == "gone" }
        // The end of a link is only news where it was made.
        val other = here.link(Memory(bytes(10), "b"))
        server.end(server.parcels[other]!!, "expired")
        asked(there)
        assertTrue(there.rows("links").isEmpty())
        assertTrue(server.parcels.containsKey(other))
    }

    @Test fun deletingWaitsForTheServer() {
        val here = Phone("here").comeOn()
        val id = here.link(Memory(bytes(10), "a"))
        asked(here)
        server.fault = { if (it.method == "DELETE") Fault.BEFORE else null }
        here.held.removeLink(id)
        Thread.sleep(150)
        assertEquals("true", "${here.rows("links").single()["removing"]}")
        server.fault = { null }
        until("it is gone") { here.rows("links").isEmpty() && parcels().isEmpty() }
    }

    @Test fun allOfThemAtOnce() {
        val here = Phone("here").comeOn()
        val there = Phone("there").comeOn()
        here.link(Memory(bytes(10), "a"))
        there.link(Memory(bytes(10), "b"))
        here.inbox()
        there.inbox()
        here.link(Memory(bytes(10), "c"))
        asked(here)
        here.held.removeAllLinks()
        until("all are gone") { parcels().isEmpty() && server.inboxes.isEmpty() }
        until("here too") { here.rows("links").isEmpty() && here.rows("inboxes").isEmpty() }
    }

    @Test fun whatCannotBeKeptMakesNoLink() {
        val here = Phone("here").comeOn()
        here.linkVault.broken = true
        here.held.makeLink(listOf(Memory(bytes(10), "a")), null, 3600, 0)
        here.ends("linkNotKept")
        assertFalse(server.asked.any { it == "POST /held" })
    }

    @Test fun aServerThatMovesTakesItsLinksAlong() {
        val here = Phone("here").comeOn()
        val id = here.link(Memory(bytes(10), "a"))
        here.linkVault.server = "https://new.example.org"
        asked(here)
        assertTrue(here.held.linkAddress(id)!!.startsWith("https://new.example.org/get#1,"))
        assertNull(here.rows("links").single().text("end"))
        assertTrue("https://new.example.org" in here.linkVault.text!!)
    }

    @Test fun linksOfAnotherAccountAreLeftAlone() {
        val here = Phone("here").comeOn()
        val id = here.link(Memory(bytes(10), "a"))
        val parcel = synchronized(server.parcels) { server.parcels.remove(id)!! }
        here.linkVault.user = "binh"
        val other = here.again()
        assertTrue(other.rows("links").isEmpty())
        other.linkVault.user = "an"
        synchronized(server.parcels) { server.parcels[id] = parcel }
        assertNull(other.again().rows("links").single().text("end"))
    }

    /* Receive links */

    @Test fun nothingFromAStrangerIsFetchedBeforeAYes() {
        val here = Phone("here").comeOn()
        val address = here.held.linkAddress(here.inbox())!!
        assertTrue(address, Regex("https://clip\\.example\\.org/give#1,[A-Za-z0-9_-]{22},[A-Za-z0-9_-]{87}").matches(address))
        val files = listOf(Memory(bytes(3_000_000), "Hợp đồng.pdf"), Memory(bytes(5), "a.txt"))
        val id = server.Visitor(address).send("Chị\u202e Hoa", *files.toTypedArray())
        val request = here.request()
        assertEquals(listOf(id, "Chị Hoa", "Hợp đồng.pdf"), listOf("id", "from", "name").map(request::text))
        assertEquals(listOf(2L, server.parcels[id]!!.plainBytes), listOf("files", "bytes").map(request::number))
        assertEquals(1L, here.rows("inboxes").single().number("waiting"))
        asked(here)
        assertFalse(server.asked.any { "/records/" in it })
        assertTrue(here.held.transfers().isEmpty())

        here.held.accept(id)
        here.ends("done")
        assertEquals(listOf("inbox", "Chị Hoa"), listOf("kind", "device").map(here.transfer()::text))
        for (file in files) assertArrayEquals(file.content, here.shelf.saved[file.name])
        assertTrue(here.rows("requests").isEmpty())
        until("the server hears it") { server.parcels[id]!!.state == "saved" }
    }

    @Test fun aNoIsToldAndNothingComes() {
        val here = Phone("here").comeOn()
        val id = server.Visitor(here.held.linkAddress(here.inbox())!!).send("", Memory(bytes(10), "a"))
        here.held.decline(here.request().text("id")!!)
        until("the server hears it") { server.parcels[id]!!.state == "declined" }
        assertTrue(here.rows("requests").isEmpty() && here.shelf.saved.isEmpty())
        // Should the server give it out again, nobody is asked twice.
        server.parcels[id]!!.state = "ready"
        val again = here.again()
        until("it is told again") { server.parcels[id]!!.state == "declined" }
        assertTrue(again.rows("requests").isEmpty())
    }

    @Test fun madeUpNotesShowNothing() {
        val here = Phone("here").comeOn()
        val visitor = server.Visitor(here.held.linkAddress(here.inbox())!!)
        val id = visitor.send("x", Memory(bytes(10), "a")) { _, _ -> ByteArray(200) }
        until("it is refused") { server.parcels[id]!!.state == "unreadable" }
        assertTrue(here.rows("requests").isEmpty())
        visitor.send("Hoa", Memory(bytes(10), "b"))
        assertEquals("b", here.request().text("name"))
    }

    /** What a visitor says about the size is shown nowhere, and nothing is saved when it is not true. */
    @Test fun aLieAboutTheSize() {
        val here = Phone("here").comeOn()
        val visitor = server.Visitor(here.held.linkAddress(here.inbox())!!)
        var wrote = false
        here.shelf.writing = { wrote = true }
        for ((count, bytes) in listOf(9 to 2_000_000L, 1 to 5L)) {
            val id = visitor.send("x", Memory(bytes(2_000_000), "a")) { own, note ->
                own.seal(HeldNote(note.key, note.name, count, 0, bytes, note.from))
            }
            until("somebody is asked") { here.rows("requests").singleOrNull()?.text("id") == id }
            assertEquals(server.parcels[id]!!.plainBytes, here.request().number("bytes"))
            here.held.accept(id)
            until("it is refused") { server.parcels[id]!!.state == "damaged" }
            assertEquals("damaged", here.transfer().text("outcome"))
        }
        assertFalse(wrote)
        assertTrue(here.shelf.saved.isEmpty())
    }

    @Test fun aTapCountsDuringAPause() {
        val here = Phone("here").comeOn()
        val address = here.held.linkAddress(here.inbox())!!
        here.wait = null
        val id = server.Visitor(address).send("x", Memory(bytes(2_000_000), "a"))
        here.held.accept(here.request().text("id")!!)
        until("it arrives") { server.parcels[id]!!.state == "saved" }
        assertEquals(setOf("a"), here.shelf.saved.keys)
    }

    @Test fun withoutRoomThePersonIsAskedAgain() {
        val here = Phone("here").comeOn()
        val id = server.Visitor(here.held.linkAddress(here.inbox())!!).send("x", Memory(bytes(2_000_000), "a"))
        here.request()
        here.shelf.free = 17_000_000
        here.held.accept(id)
        here.ends("heldNoSpace")
        assertEquals(id, here.request().text("id"))
        here.shelf.free = null
        here.held.accept(id)
        until("it arrives") { here.shelf.saved.isNotEmpty() }
        assertEquals(1, here.held.transfers().size)
    }

    @Test fun aBreakAndTheEndOfTheApp() {
        val here = Phone("here").comeOn()
        val content = bytes(6_000_000)
        val id = server.Visitor(here.held.linkAddress(here.inbox())!!).send("x", Memory(content, "a"))
        here.request()
        server.fault = { if (it.method == "GET" && "/records/3" in it.path) Fault.BEFORE else null }
        here.held.accept(id)
        here.waits()
        val again = here.again()
        // Nobody has said yes to this app yet.
        assertEquals(id, again.request().text("id"))
        again.held.accept(id)
        again.waits()
        server.fault = { null }
        again.ends("done")
        assertArrayEquals(content, again.shelf.saved["a"])
    }

    @Test fun onlyTheDeviceThatMadeItIsAsked() {
        val here = Phone("here").comeOn()
        val there = Phone("there").comeOn()
        val inbox = here.inbox()
        server.Visitor(here.held.linkAddress(inbox)!!).send("x", Memory(bytes(10), "a"))
        there.held.look()
        until("it is listed") { there.rows("inboxes").singleOrNull()?.number("waiting") == 1L }
        assertEquals("false", "${there.rows("inboxes").single()["own"]}")
        assertTrue(there.rows("requests").isEmpty())
        assertNull(there.held.linkAddress(inbox))
        there.held.removeLink(inbox)
        until("all of it is gone") { server.inboxes.isEmpty() && parcels().isEmpty() }
        here.held.look()
        until("nobody is asked any more") { here.rows("requests").isEmpty() && here.rows("inboxes").single().text("end") == "gone" }
    }

    @Test fun whyThereIsNoReceiveLink() {
        val here = Phone("here").comeOn()
        val answers = LinkedBlockingQueue<Pair<String?, String?>>()
        here.held.makeInbox(3600, here.state().number("most")!! + 1) { id, reason -> answers.put(id to reason) }
        assertEquals(null to "tooLarge", answers.poll(10, TimeUnit.SECONDS))
        server.fault = { if (it.path == "/inboxes") Fault.BEFORE else null }
        here.held.makeInbox(3600, 1) { id, reason -> answers.put(id to reason) }
        assertEquals(null to "offline", answers.poll(10, TimeUnit.SECONDS))
        // Only the answer was lost.
        server.fault = { if (it.path == "/inboxes") Fault.AFTER else null }
        here.held.makeInbox(3600, 1) { id, reason -> answers.put(id to reason) }
        assertEquals(null to "offline", answers.poll(10, TimeUnit.SECONDS))
        until("it is shown") { here.rows("inboxes").size == 1 }
        assertTrue(here.held.linkAddress(server.inboxes.keys.single())!!.contains("/give#1,"))
        until("nothing else is kept") { here.linkVault.text!!.split("\"secret\"").size == 2 }
    }

    @Test fun signedOutOnlyReceiveLinksAreForgotten() {
        val here = Phone("here").comeOn()
        val link = here.link(Memory(bytes(10), "a"))
        val inbox = here.inbox()
        here.held.signedOut()
        assertNull(here.held.linkAddress(inbox))
        assertTrue(here.held.linkAddress(link) != null)
    }

    /* When there can be none */

    @Test fun whyThereAreNoLinks() {
        val here = Phone("here").comeOn()
        assertNull(here.state().text("problem"))
        assertEquals("links", here.comeOn(hasLinks = false).state().text("problem"))
        here.comeOn()
        here.linkVault.server = "http://192.168.1.10:8080"
        assertEquals("plain", here.state().text("problem"))
        for (local in listOf("http://localhost:8080", "http://127.0.0.1", "http://[::1]:8080/clip")) {
            here.linkVault.server = local
            assertNull(local, here.state().text("problem"))
            assertEquals(local, "true", "${here.state()["local"]}")
        }
        here.linkVault.server = "http://localhost.example.org"
        assertEquals("plain", here.state().text("problem"))
        here.held.connected(HeldRoom(0, 0, 0, true))
        assertEquals("off", here.state().text("problem"))
        here.held.connected(null)
        assertEquals("server", here.state().text("problem"))
    }

    @Test fun switchedOffMeanwhileIsNamed() {
        val here = Phone("here").comeOn()
        server.instead = { if (it.method == "POST" && it.path == "/held") 403 to """{"reason":"off"}""" else null }
        here.held.makeLink(listOf(Memory(bytes(10), "a")), null, 3600, 0)
        here.ends("heldOff")
        until("nothing is kept") { "\"secret\"" !in here.linkVault.text!! }
    }

    @Test fun whatIsTooLargeForALinkIsSaidWithItsLimit() {
        server.linkBytes = 1_000
        val here = Phone("here").comeOn()
        here.held.makeLink(listOf(Memory(bytes(2_000), "a")), null, 3600, 0)
        here.ends("heldTooLarge")
        assertEquals(1_000L, here.transfer().number("limit"))
        assertEquals(listOf(server.accountBytes, server.inboxBytes), listOf("limit", "most").map(here.state()::number))
    }
}
