package com.clipcascade.held

import com.clipcascade.files.Failure
import com.clipcascade.files.FileCrypto
import com.clipcascade.files.Outcome
import com.clipcascade.files.Part
import com.clipcascade.files.Source
import com.clipcascade.files.Storage
import com.clipcascade.files.TestDevices.Memory
import com.clipcascade.files.TestDevices.Shelf
import com.clipcascade.files.number
import com.clipcascade.files.text
import com.clipcascade.held.TestHeldServer.Fault
import com.clipcascade.held.TestHeldServer.Login
import com.clipcascade.keys.Letters
import java.io.InputStream
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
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

/** Files for a device that is off, and from the time when this one was: docs/v1/HELD.md, section 5. */
class HeldFilesTest {
    private val quick = HeldLimits(rest = 50, wait = 1_500, busy = 20, again = 100, report = 0)
    private val account = ByteArray(32) { it.toByte() }
    private val server = TestHeldServer()
    private val phones = ArrayList<Phone>()

    @After fun closeAll() = phones.forEach { it.held.close() }

    private inner class Phone(
        name: String, key: ByteArray? = account, limits: HeldLimits = quick,
        val login: Login = Login(Letters.of(FileCrypto.randomBytes(16)), name, "android").also(server.logins::add), private val remembers: Phone? = null,
    ) : HeldFiles.Host {
        val shelf: Shelf = remembers?.shelf ?: Shelf()
        @Volatile var wait: Long? = 0
        @Volatile var isBusy = false
        @Volatile var saves: (() -> Storage)? = null
        override var taken: String = remembers?.taken.orEmpty()
        override val linkVault = TestVault()
        val held = HeldFiles(this, key, { server.requests(login) }, limits)

        init { phones.add(this) }

        fun comeOn(room: HeldRoom? = server.room()) = apply {
            login.isConnected = true
            login.tell = held::look
            held.connected(room)
            until("the server was asked") { held.state() !is JsonNull }
        }

        fun goOff() {
            login.isConnected = false
            login.tell = {}
            held.disconnected()
        }

        override fun receivesIn() = wait
        override fun storage() = saves?.invoke() ?: shelf.storage()
        override fun deviceName() = login.name
        override fun changed() {}
        override fun busy(on: Boolean) { isBusy = on }

        fun send(to: Phone, vararg files: Source, folder: String? = null) = held.send(to.login.id, files.toList(), folder)
        fun one() = held.transfers().single()
        fun phase(wanted: String) = until(wanted) { held.transfers().lastOrNull()?.let { it.text("phase") == wanted && it.text("outcome") == null } == true }
        fun ends(wanted: String) {
            until("the end") { held.transfers().lastOrNull()?.text("outcome") != null }
            assertEquals(wanted, held.transfers().last().text("outcome"))
            until("everything is closed") { !isBusy && shelf.parts.isEmpty() }
        }
        fun away() = ((held.state() as JsonObject)["devices"] as JsonArray).map { (it as JsonObject).text("name") }
        fun problem() = (held.state() as JsonObject).text("problem")
    }

    private fun until(what: String, seconds: Int = 20, condition: () -> Boolean) {
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds.toLong())
        while (!condition()) {
            if (System.nanoTime() > end) fail("Never happened: $what\n" + phones.joinToString("\n") { "${it.login.name} ${it.held.state()} ${it.held.transfers()}" })
            Thread.sleep(5)
        }
    }

    private fun bytes(size: Int) = Random(size).nextBytes(size)
    private fun parcel() = synchronized(server.parcels) { server.parcels.values.single() }
    private fun isGone() = synchronized(server.parcels) { server.parcels.isEmpty() }

    /** Two devices, of which only the first is on. */
    private fun two(): Pair<Phone, Phone> {
        val there = Phone("Máy của Lan")
        return Phone("here").comeOn() to there
    }

    @Test fun filesWaitForADeviceThatIsOff() {
        val (here, there) = two()
        assertEquals(listOf("Máy của Lan"), here.away())
        val files = listOf(Memory(bytes(3_500_000), "Phim gia đình.mp4"), Memory(bytes(0), "trống.txt"), Memory(bytes(700), "Trống.TXT"))
        here.send(there, *files.toTypedArray())
        here.phase("held")
        assertEquals(24L, here.one().number("hoursLeft"))
        assertEquals("Máy của Lan", here.one().text("device"))
        assertEquals(3L, here.one().number("finishedFiles"))
        until("the files are given back") { files.all { it.released } && !here.isBusy }
        assertTrue(there.shelf.saved.isEmpty())

        there.comeOn()
        there.ends("done")
        until("it is told") { here.one().text("outcome") == "done" }
        assertEquals(listOf("Phim gia đình.mp4", "trống.txt", "Trống (1).TXT"), there.shelf.saved.keys.toList())
        for ((file, saved) in files.zip(there.shelf.saved.values)) assertArrayEquals(file.content, saved)
        val shown = there.one()
        assertEquals("here", shown.text("device"))
        assertEquals("held", shown.text("way"))
        assertEquals(shown.number("total"), shown.number("moved"))
        until("the server need not keep the end") { isGone() }
        // The end stays on the screens until somebody hides it.
        here.held.look()
        Thread.sleep(100)
        here.ends("done")
        here.held.dismiss(here.one().text("id")!!)
        assertTrue(here.held.transfers().isEmpty())
    }

    @Test fun aFolderArrivesAsOne() {
        val (here, there) = two()
        there.shelf.saved["Ảnh/old.jpg"] = ByteArray(1)
        val files = (1..40).map { Memory(bytes(it * 5000), "Ảnh/Ngày ${it % 3}/$it.jpg") }
        here.send(there, *files.toTypedArray(), folder = "Ảnh")
        here.phase("held")
        there.comeOn()
        there.ends("done")
        assertEquals("folder/Ảnh (1)", there.one().text("folder"))
        assertEquals(1L, there.one().number("folders"))
        for (file in files) assertArrayEquals(file.content, there.shelf.saved[file.name.replaceFirst("Ảnh", "Ảnh (1)")])
    }

    @Test fun theServerSeesNoNames() {
        val (here, there) = two()
        here.send(there, Memory("nội dung".toByteArray(), "bí mật.txt"))
        here.phase("held")
        val seen = parcel().asked.toString() + parcel().content.readText()
        for (word in listOf("bí mật", "nội dung", "here")) assertFalse(word, word in seen)
    }

    @Test fun severalComeOneAfterTheOther() {
        val (here, there) = two()
        repeat(5) { here.send(there, Memory(bytes(1_200_000 + it), "$it")) }
        until("all wait") { here.held.transfers().count { it.text("phase") == "held" } == 5 }
        there.comeOn()
        until("all arrive") { there.held.transfers().count { it.text("outcome") == "done" } == 5 }
        assertEquals(listOf("0", "1", "2", "3", "4"), there.shelf.saved.keys.toList())
    }

    /* Broken lines */

    @Test fun sendingSurvivesEveryKindOfBreak() {
        for (kind in Fault.entries) {
            val (here, there) = two()
            val count = AtomicInteger()
            // Every third request about the parcel, whatever it is.
            server.fault = { if (it.path.startsWith("/held") && it.method != "GET" && count.incrementAndGet() % 3 == 1) kind else null }
            val file = Memory(bytes(9_000_000), "a")
            here.send(there, file)
            here.phase("held")
            server.fault = { null }
            there.comeOn()
            there.ends("done")
            assertArrayEquals(file.content, there.shelf.saved["a"])
            until("the end") { isGone() }
        }
    }

    @Test fun receivingGoesOnWithTheRecordThatIsMissing() {
        for (kind in Fault.entries) {
            val (here, there) = two()
            val file = Memory(bytes(9_000_000), "a")
            here.send(there, file)
            here.phase("held")
            val count = AtomicInteger()
            server.fault = { if ("/records/" in it.path && count.incrementAndGet() % 2 == 1) kind else null }
            server.asked.clear()
            there.comeOn()
            there.ends("done")
            assertArrayEquals(file.content, there.shelf.saved.values.single())
            assertTrue(server.asked.any { "/records/3" in it || "/records/2" in it })
            server.fault = { null }
            until("the end") { isGone() }
        }
    }

    @Test fun withoutANetworkForTooLongItEnds() {
        val (here, there) = two()
        val file = Memory(bytes(5_000_000), "a")
        server.fault = { if ("/records/1" in it.path || it.path == "/held" && it.method == "GET") Fault.BEFORE else null }
        here.send(there, file)
        here.phase("paused")
        assertEquals(60L, here.one().number("secondsLeft"))
        here.ends("heldNotSent")
        assertTrue(file.released)
        until("the server is told all the same") { isGone() }
    }

    /** Or a proxy that lets none through. None of such a request counts, so the same size again would never do. */
    @Test fun aLineThatLargeRequestsDoNotSurvive() {
        val (here, there) = two()
        val file = Memory(bytes(12_000_000), "a")
        server.fault = { if (it.method == "PUT" && it.body!!.size > 3) Fault.BEFORE else null }
        here.send(there, file)
        here.phase("held")
        there.comeOn()
        there.ends("done")
        assertArrayEquals(file.content, there.shelf.saved["a"])
    }

    /** However many want to know, a server without an answer is asked once, and less and less often. */
    @Test fun aServerThatDoesNotAnswerIsLeftInPeace() {
        val here = Phone("here").comeOn()
        server.instead = { if (it.path == "/held") 502 to "<html>Bad gateway" else null }
        server.asked.clear()
        repeat(20) {
            here.held.look()
            Thread.sleep(20)
        }
        Thread.sleep(400)
        server.asked.clear()
        Thread.sleep(1_600)
        assertTrue(server.asked.toString(), server.asked.count { it == "GET /held" } in 1..3)
        server.instead = { null }
        server.asked.clear()
        until("it is asked again") { "GET /held" in server.asked }
    }

    @Test fun theServerHasLessThanItSaid() {
        val (here, there) = two()
        val file = Memory(bytes(6_000_000), "a")
        val isDone = AtomicInteger()
        server.fault = { request ->
            if (request.method == "PUT" && request.path.endsWith("/3") && isDone.getAndIncrement() == 0) {
                parcel().received = 1
                Fault.BEFORE
            } else null
        }
        here.send(there, file)
        here.phase("held")
        there.comeOn()
        there.ends("done")
        assertArrayEquals(file.content, there.shelf.saved["a"])
    }

    @Test fun aServerWithTooMuchToDoIsAskedAgain() {
        val (here, there) = two()
        val count = AtomicInteger()
        server.instead = { if (it.path.startsWith("/held") && count.incrementAndGet() % 3 == 1) 429 to """{"reason":"busy"}""" else null }
        here.send(there, Memory(bytes(4_000_000), "a"))
        here.phase("held")
        there.comeOn()
        there.ends("done")
        until("the end") { isGone() }
    }

    @Test fun aPageOnTheWaySaysNothing() {
        val (here, there) = two()
        val count = AtomicInteger()
        server.instead = { if (it.path.startsWith("/held") && count.incrementAndGet() % 3 == 1) 502 to "<html>Bad gateway" else null }
        here.send(there, Memory(bytes(4_000_000), "a"))
        here.phase("held")
        there.comeOn()
        there.ends("done")
    }

    /* The end of it */

    @Test fun everyEndIsTold() {
        for ((state, outcome) in mapOf(
            "expired" to "heldExpired", "signedOut" to "heldSignedOut", "unreadable" to "heldOtherKey", "damaged" to "heldDamaged",
            "declined" to "cancelledThere",
        )) {
            val (here, there) = two()
            here.send(there, Memory(bytes(10), "a"))
            here.phase("held")
            server.end(parcel(), state)
            here.ends(outcome)
            assertEquals(0L, here.one().number("finishedFiles"))
            until("the server need not keep it") { isGone() }
        }
    }

    @Test fun everyRefusalIsTold() {
        for ((answer, outcome) in mapOf(
            """404 {"reason":"noDevice"}""" to "heldSignedOut", """409 {"reason":"cannotTake"}""" to "heldCannotTake",
            """413 {"reason":"tooLarge"}""" to "heldTooLarge", """429 {"reason":"full","usedBytes":5}""" to "heldFull",
            """429 {"reason":"tooMany"}""" to "heldTooMany", """507 {"reason":"serverFull"}""" to "heldServerFull",
            """429 {"reason":"usedUp","until":"day"}""" to "heldDay", """429 {"reason":"usedUp","until":"month"}""" to "heldMonth",
            """403 {"reason":"off"}""" to "heldOff",
        )) {
            for (method in listOf("POST", "PUT")) {
                val (here, there) = two()
                server.instead = { if (it.method == method && !it.path.endsWith("/taken")) answer.take(3).toInt() to answer.drop(4) else null }
                here.send(there, Memory(bytes(10), "a"))
                here.ends(outcome)
                if ("full" in answer) assertEquals(5L, here.one().number("used"))
                assertEquals(server.accountBytes, here.one().number("limit"))
                until("nothing stays there") { isGone() }
                server.instead = { null }
            }
        }
    }

    @Test fun aFileThatChangedEndsIt() {
        val (here, there) = two()
        here.send(there, Memory(bytes(2_000_000), "a", size = 3_000_000))
        here.ends("changed")
        until("nothing stays there") { isGone() }
    }

    @Test fun whatTheServerLostIsSaid() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        synchronized(server.parcels) { server.parcels.clear() }
        here.held.look()
        here.ends("heldLost")
    }

    @Test fun aServerThatWasSwitchedOffKeepsNothing() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        here.goOff()
        here.comeOn(HeldRoom(0, 0, 0, false))
        here.ends("heldLost")
    }

    /** It knows of nothing, so it cannot say that something is gone. */
    @Test fun anOlderServerThatWasPutBackChangesNothing() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        here.goOff()
        here.comeOn(null)
        until("the older server is known") { here.problem() == "server" }
        Thread.sleep(100)
        assertNull(here.one().text("outcome"))
        here.goOff()
        here.comeOn()
        Thread.sleep(100)
        assertEquals("ready", parcel().state)
        there.comeOn()
        here.ends("done")
    }

    @Test fun oneThatIsOnAndDoesNotTakeItIsNotCalledOff() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        assertEquals("false", "${here.one()["isThere"]}")
        there.wait = null
        there.comeOn()
        here.held.look()
        until("it is on") { "${here.one()["isThere"]}" == "true" }
    }

    @Test fun itEndsWhileItIsStillSent() {
        for ((state, outcome) in mapOf("signedOut" to "heldSignedOut", null to "heldLost")) {
            val (here, there) = two()
            server.fault = { request ->
                if (request.method == "PUT" && request.path.endsWith("/1")) {
                    if (state == null) synchronized(server.parcels) { server.parcels.clear() } else server.end(parcel(), state)
                }
                null
            }
            here.send(there, Memory(bytes(5_000_000), "a"))
            here.ends(outcome)
            until("nothing stays there") { isGone() }
        }
    }

    @Test fun theLastWordWasLost() {
        val (here, there) = two()
        there.comeOn() // Takes it before the sender asks again.
        val count = AtomicInteger()
        server.fault = { if (it.path.endsWith("/ready") && count.getAndIncrement() == 0) Fault.AFTER else null }
        here.send(there, Memory(bytes(10), "a"))
        there.ends("done")
        here.ends("done")
    }

    /* Cancelling */

    @Test fun cancelledWhileItIsSent() {
        val (here, there) = two()
        server.fault = { if ("/records/1" in it.path) Fault.BEFORE else null }
        here.send(there, Memory(bytes(5_000_000), "a"))
        here.send(there, Memory(bytes(1), "b"))
        here.phase("waiting")
        until("it waits") { here.held.transfers()[0].text("phase") == "paused" }
        here.held.cancel(here.held.transfers()[0].text("id")!!)
        assertEquals("cancelled", here.held.transfers()[0].text("outcome"))
        here.phase("held")
        assertEquals("b", here.held.transfers()[1].text("name"))
        assertEquals(1, synchronized(server.parcels) { server.parcels.size })
    }

    @Test fun cancelledWhileItWaitsOnTheServer() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        here.goOff()
        here.held.cancel(here.one().text("id")!!)
        here.phase("cancelling")
        // Nothing can be said about it before the server has answered.
        here.comeOn()
        here.ends("cancelled")
        assertTrue(isGone())
    }

    @Test fun cancelledTooLate() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        here.goOff()
        there.comeOn()
        there.ends("done")
        here.held.cancel(here.one().text("id")!!)
        here.comeOn()
        here.ends("done")
    }

    @Test fun cancelledWhereItArrives() {
        val (here, there) = two()
        here.send(there, Memory(bytes(6_000_000), "a"))
        here.phase("held")
        server.fault = { if (it.method == "GET" && "/records/3" in it.path) Fault.BEFORE else null }
        there.comeOn()
        there.phase("paused")
        there.held.cancel(there.one().text("id")!!)
        there.ends("cancelled")
        here.ends("cancelledThere")
        assertTrue(there.shelf.saved.isEmpty())
    }

    @Test fun takenBackWhileItArrives() {
        val (here, there) = two()
        here.send(there, Memory(bytes(6_000_000), "a"))
        here.phase("held")
        server.fault = { if (it.method == "GET" && "/records/3" in it.path) Fault.BEFORE else null }
        there.comeOn()
        there.phase("paused")
        here.held.cancel(here.one().text("id")!!)
        here.ends("cancelled")
        there.ends("heldGone")
    }

    /* When nothing may come */

    @Test fun nothingComesWhileSyncIsPaused() {
        val (here, there) = two()
        val file = Memory(bytes(6_000_000), "a")
        here.send(there, file)
        here.phase("held")
        there.wait = null
        there.comeOn()
        Thread.sleep(100)
        assertTrue(there.held.transfers().isEmpty())
        assertFalse(server.asked.any { it.startsWith("GET /held/") })
        // In the middle as well. It goes on by itself when a pause has an end.
        there.shelf.writing = { if (it > 2_000_000) there.wait = if (there.wait == 0L) 300 else there.wait }
        there.wait = 0
        there.held.look()
        there.phase("blocked")
        until("nothing is busy") { !there.isBusy }
        there.shelf.writing = {}
        Thread.sleep(100)
        there.wait = 0
        there.ends("done")
        assertArrayEquals(file.content, there.shelf.saved["a"])
    }

    @Test fun withoutRoomItStaysOnTheServer() {
        val (here, there) = two()
        here.send(there, Memory(bytes(3_000_000), "a"))
        here.phase("held")
        there.shelf.free = 19_000_000
        there.comeOn()
        there.ends("heldNoSpace")
        val first = there.one()
        for (again in listOf(there.held::look, { there.comeOn() })) {
            server.asked.clear()
            again()
            until("it was asked again") { "GET /held" in server.asked }
            Thread.sleep(50)
        }
        assertEquals("said once", first, there.one())
        assertEquals("ready", parcel().state)
        there.shelf.free = null
        there.comeOn()
        until("it arrives") { there.one().text("outcome") == "done" }
    }

    @Test fun filesDoNotWaitForLinksThatCannotBeRead() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        there.linkVault.locked = true
        there.comeOn()
        there.ends("done")
        until("the end") { isGone() }
        assertTrue(there.held.links() is JsonNull)
        // It may only need a moment, for example right after the phone has started.
        there.linkVault.locked = false
        until("the links are there") { there.held.links() !is JsonNull }
    }

    @Test fun trafficThatIsUsedUpIsSaidOnceAndLosesNothing() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        server.isUsedUp = true
        server.instead = { if ("/records/" in it.path) 429 to """{"reason":"usedUp","until":"day"}""" else null }
        there.comeOn()
        there.ends("heldDayHere")
        val first = there.one()
        server.asked.clear()
        there.comeOn()
        until("it was asked again") { "GET /held" in server.asked }
        Thread.sleep(50)
        assertEquals("said once", first, there.one())
        assertEquals("ready", parcel().state)
        server.isUsedUp = false
        server.instead = { null }
        there.comeOn()
        until("it arrives") { there.one().text("outcome") == "done" }
    }

    @Test fun aFolderThatCannotBeWrittenLosesNothing() {
        val (here, there) = two()
        here.send(there, Memory(bytes(3_000_000), "a"))
        here.phase("held")
        there.saves = { throw SecurityException("No access") }
        there.comeOn()
        there.ends("heldNotSaved")
        there.saves = null
        there.shelf.problem = Failure(Outcome.NOT_SAVED)
        there.comeOn()
        there.shelf.problem = null
        there.shelf.writing = { if (it > 1_000_000) throw Failure(Outcome.NO_SPACE) }
        there.comeOn()
        until("the other reason") { there.one().text("outcome") == "heldNoSpace" }
        there.shelf.writing = { if (it > 1_000_000) throw IllegalStateException("Something else") }
        there.comeOn()
        until("another one again") { there.one().text("outcome") == "heldNotSaved" }
        there.shelf.writing = {}
        there.comeOn()
        until("it arrives") { there.one().text("outcome") == "done" }
        assertEquals(1, there.shelf.saved.size)
    }

    /* What the server may do wrong */

    @Test fun aDamagedRecordIsFetchedOnceMore() {
        val (here, there) = two()
        val file = Memory(bytes(6_000_000), "a")
        here.send(there, file)
        here.phase("held")
        val times = AtomicInteger()
        server.changeRecord = { number, record -> if (number == 2L && times.getAndIncrement() == 0) record.copyOf().also { it[50] = (it[50] + 1).toByte() } else record }
        there.comeOn()
        there.ends("done")
        assertArrayEquals(file.content, there.shelf.saved["a"])
        assertEquals(2, times.get())
    }

    @Test fun aRecordThatStaysDamagedEndsIt() {
        val (here, there) = two()
        here.send(there, Memory(bytes(6_000_000), "a"))
        here.phase("held")
        server.changeRecord = { number, record -> if (number == 2L) ByteArray(record.size) else record }
        there.comeOn()
        there.ends("damaged")
        assertTrue(there.shelf.saved.isEmpty())
        here.ends("heldDamaged")
    }

    @Test fun aNoteForAnotherKeyShowsNothing() {
        val other = Phone("other", ByteArray(32))
        val here = Phone("here").comeOn()
        here.send(other, Memory(bytes(10), "a"))
        here.phase("held")
        other.comeOn()
        here.ends("heldOtherKey")
        assertTrue(other.held.transfers().isEmpty())
    }

    @Test fun nothingIsTakenTwice() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        val parcel = parcel()
        val content = parcel.content.readBytes()
        there.comeOn()
        there.ends("done")
        here.ends("done")
        until("the end") { isGone() }
        // The server gives it out again, also to the app after a restart.
        there.held.close()
        parcel.content.writeBytes(content)
        parcel.state = "ready"
        synchronized(server.parcels) { server.parcels[parcel.id] = parcel }
        server.asked.clear()
        val again = Phone("again", login = there.login, remembers = there).comeOn()
        until("it says so") { parcel.state == "saved" }
        assertTrue(again.held.transfers().isEmpty())
        assertFalse(server.asked.any { "/records/" in it })
    }

    @Test fun madeUpParcelsDoNotMakeItForgetWhatItHasTaken() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        val parcel = parcel()
        val content = parcel.content.readBytes()
        there.comeOn()
        there.ends("done")
        until("the end") { isGone() }
        val note = Letters.of(ByteArray(100))
        val madeUp = List(1000) { """{"id":"${Letters.of(FileCrypto.randomBytes(16))}","kind":"device","note":"$note","plainBytes":9,"secondsLeft":9}""" }
        server.asked.clear()
        server.instead = { if (it.method == "GET" && it.path == "/held") 200 to """{"forMe":[${madeUp.joinToString(",")}],"mine":[]}""" else null }
        there.held.look()
        until("all of them are refused") { server.asked.filterTo(HashSet()) { it.endsWith("/taken") }.size == madeUp.size }

        parcel.content.writeBytes(content)
        parcel.state = "ready"
        synchronized(server.parcels) { server.parcels[parcel.id] = parcel }
        server.asked.clear()
        server.instead = { null }
        there.held.look()
        until("it says so") { parcel.state == "saved" }
        assertFalse(server.asked.any { "/records/" in it })
    }

    @Test fun theEndIsToldAgainWhenNobodyHeardIt() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "a"))
        here.phase("held")
        server.fault = { if (it.path.endsWith("/taken")) Fault.BEFORE else null }
        there.comeOn()
        there.ends("done")
        assertEquals("ready", parcel().state)
        server.fault = { null }
        here.ends("done")
        assertEquals(1, there.shelf.saved.size)
    }

    /* Starting and stopping */

    @Test fun afterARestartItIsShownAgain() {
        val (here, there) = two()
        here.send(there, Memory(bytes(10), "Phim.mp4"), Memory(bytes(20), "b"))
        here.phase("held")
        here.held.close()
        assertTrue(here.held.transfers().isEmpty())
        parcel().secondsLeft = 7201
        val again = Phone("again", login = here.login, remembers = here).comeOn()
        again.phase("held")
        val shown = again.one()
        assertEquals(listOf("Phim.mp4", "Máy của Lan"), listOf(shown.text("name"), shown.text("device")))
        assertEquals(listOf(2L, 30L, 3L), listOf("files", "total", "hoursLeft").map(shown::number))
        there.comeOn()
        again.ends("done")
    }

    @Test fun whatWasOnlyHalfSentIsDeletedAtTheStart() {
        val (here, there) = two()
        // The app was killed in the middle.
        val body = """{"id":"${Letters.of(ByteArray(16))}","kind":"device","to":"${there.login.id}","note":"AAAA","plainBytes":50}"""
        server.requests(here.login).ask(HeldRequest("POST", "/held", listOf(body.toByteArray()), token = here.login.token)) { _, _ -> }
        here.held.look()
        until("it is gone") { isGone() }
        assertTrue(here.held.transfers().isEmpty())
    }

    @Test fun stoppingTakesBackWhatIsOnItsWay() {
        val (here, there) = two()
        server.fault = { if ("/records/1" in it.path) Fault.BEFORE else null }
        val file = Memory(bytes(5_000_000), "a")
        here.send(there, file)
        here.phase("paused")
        here.held.close()
        assertEquals("stopped", here.one().text("outcome"))
        assertTrue(file.released && isGone() && !here.isBusy)
        assertTrue(here.held.state() is JsonNull)
    }

    @Test fun stoppingWhileSomethingArrivesKeepsItOnTheServer() {
        val (here, there) = two()
        here.send(there, Memory(bytes(6_000_000), "a"))
        here.phase("held")
        server.fault = { if (it.method == "GET" && "/records/3" in it.path) Fault.BEFORE else null }
        there.comeOn()
        there.phase("paused")
        there.held.close()
        there.ends("stopped")
        assertEquals("ready", parcel().state)
        server.fault = { null }
        Phone("again", login = there.login, remembers = there).comeOn().ends("done")
        assertEquals(1, there.shelf.saved.size)
    }

    @Test fun signedOutEverythingEnds() {
        val (here, there) = two()
        here.send(there, Memory(bytes(6_000_000), "a"))
        here.phase("held")
        server.fault = { if ("/records/3" in it.path) Fault.BEFORE else null }
        there.comeOn()
        there.phase("paused")
        server.logins.remove(there.login)
        there.held.signedOut()
        there.ends("signedOut")
        here.held.signedOut()
        assertTrue(here.held.transfers().isEmpty())
    }

    /* What is said when it cannot be */

    @Test fun whyNothingCanWait() {
        Phone("off")
        val here = Phone("here")
        assertEquals(null, here.comeOn().problem())
        assertEquals("off", here.comeOn(HeldRoom(0, 0, 0, false)).also { it.held.look() }.problem())
        assertEquals("server", here.comeOn(null).problem())
        assertEquals(listOf("off"), here.away())
        assertEquals("encryption", Phone("clear", key = null).comeOn().problem())
        // Somebody who was signed out since the last answer.
        here.comeOn().held.send("nobody", listOf(Memory(ByteArray(1), "a")))
        here.ends("heldSignedOut")
    }

    @Test fun onlyAppsThatAreOffAreOffered() {
        for (kind in listOf("browser", "", "windows")) server.logins.add(Login(kind, kind, kind, held = false))
        server.logins.add(Login("on", "on", "mac").apply { isConnected = true })
        val here = Phone("here").comeOn()
        assertEquals(listOf("windows"), here.away())
        server.instead = { if (it.path == "/my-devices") 404 to "" else null }
        here.held.look()
        until("an older server has no list") { here.away().isEmpty() }
    }

    /** The last used one of a name and kind is most likely the one that comes back. */
    @Test fun oldLoginsOfTheSameMachineAreMarked() {
        fun login(name: String, kind: String, usedAt: Long) = Login("$name $kind $usedAt", name, kind, lastUsedAt = usedAt).also(server.logins::add)
        login("PC", "windows", 500)
        login("PC", "windows", 900)
        login("PC", "linux", 100)
        login("here", "android", 950)
        login("on", "mac", 10).isConnected = true
        login("on", "mac", 800)
        val here = Phone("here").comeOn()
        val devices = ((here.held.state() as JsonObject)["devices"] as JsonArray).map { it as JsonObject }
        assertEquals(
            listOf("here android 950 true", "PC windows 900 false", "on mac 800 true", "PC windows 500 true", "PC linux 100 false"),
            devices.map { "${it.text("id")} ${it["old"]}" },
        )
        // The clock of the server says 1000.
        assertTrue(System.currentTimeMillis() - 100 - devices[1].number("lastUsedAt")!! in 0..60_000)
    }

    /** With the memory that scripts/v1/android_core_tests.sh gives, a file that is kept in it would not fit. */
    @Test fun aLargeFileIsNeverInMemory() {
        val size = 600L shl 20
        class Endless : Source {
            override val name = "lớn.bin"
            override val size = size
            override fun open() = object : InputStream() {
                private var at = 0L
                override fun read() = if (at == size) -1 else (at++ % 251).toInt()
                override fun read(target: ByteArray, offset: Int, length: Int): Int {
                    if (at == size) return -1
                    val count = minOf(length.toLong(), size - at).toInt()
                    for (index in 0 until count) target[offset + index] = ((at + index) % 251).toByte()
                    at += count
                    return count
                }
            }
        }
        val (here, there) = two()
        var arrived = 0L
        var isRight = true
        there.saves = {
            object : Storage {
                override val folder = "folder"
                override fun freeBytes(): Long? = null
                override fun create(path: String) = object : Part {
                    override fun write(bytes: ByteArray, offset: Int, length: Int) {
                        for (index in 0 until length) if (bytes[offset + index] != ((arrived + index) % 251).toByte()) isRight = false
                        arrived += length
                    }
                    override fun keep() {}
                    override fun discard() {}
                }
            }
        }
        here.send(there, Endless())
        until("it is there", 120) { here.one().text("phase") == "held" }
        there.comeOn()
        until("it arrives", 120) { there.one().text("outcome") == "done" }
        assertTrue(isRight)
        assertEquals(size, arrived)
        // Eight at a time, once it is clear that the line is fast.
        assertTrue(server.asked.count { it.startsWith("PUT") } < 85)
    }
}
