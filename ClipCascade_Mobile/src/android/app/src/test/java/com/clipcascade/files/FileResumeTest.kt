package com.clipcascade.files

import java.io.ByteArrayInputStream
import java.io.InputStream
import java.nio.ByteBuffer
import java.util.Base64
import java.util.UUID
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/** Transfers that go on after the line broke, between two devices that both know how. */
class FileResumeTest : TestDevices() {
    @Before fun aNewServer() { hub.words = true }

    private val files = listOf(
        Memory(bytes(700_001), "a.bin"), Memory(ByteArray(0), "trống.txt"), Memory(bytes(CHUNK), "một phần.bin"),
        Memory(bytes(3), "ba.txt"), Memory(bytes(300_000), "b.bin"),
    )
    private val total = files.sumOf { it.size }

    private fun Phone.hasAll(files: List<Memory> = this@FileResumeTest.files) {
        assertEquals(files.map { it.name }, saved.keys.toList())
        files.zip(saved.values).forEach { (file, found) -> assertArrayEquals(file.name, file.content, found) }
    }

    private fun Phone.forgetAll() {
        saved.clear()
        transfers().forEach { engine.dismiss(it.text("id")!!) }
    }

    private fun Phone.moved() = transfers().lastOrNull()?.number("moved") ?: 0

    private fun later(wait: Long = 0, action: () -> Unit) = Thread { Thread.sleep(wait); action() }.start()

    @Test fun theDirectLineBreaksAnywhere() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        val places = listOf(0L, 1, 30, 40, 1000) + (1..24).map { it * (total + 1000) / 24 } + (0..8).map { total + 150L + it * 25 }
        for (place in places) {
            Wires(listOf(place))
            here.send(there, *files.toTypedArray())
            here.ends("done")
            there.ends("done")
            there.hasAll()
            for (phone in listOf(here, there)) assertEquals(total, phone.moved())
            listOf(here, there).forEach { it.forgetAll() }
        }
    }

    @Test fun itBreaksAgainAndAgainAndNothingIsSentTwice() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        val large = Memory(bytes(9_000_000), "lớn.bin")
        // Five breaks: twice in a row right away, then further on.
        val wires = Wires(listOf(2_000_000, 0, 20, 1_500_000, 3_000_000))
        here.send(there, large)
        here.ends("done")
        there.hasAll(listOf(large))
        assertEquals(6, wires.lines.get())
        // At most what was under way when it broke.
        assertTrue("${wires.passed.get()} bytes", wires.passed.get() < 9_000_000 + 4 * 4_500_000)
    }

    @Test fun aSilentLineIsGivenUpAndAnotherOneIsMade() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        Wires(listOf(600_000), silent = true)
        here.send(there, *files.toTypedArray())
        here.ends("done")
        there.ends("done")
        there.hasAll()
    }

    @Test fun aNewIdOfTheOtherDeviceMakesASilentLineSuspicious() {
        val patient = Limits(answer = 1_500, direct = 700, pause = 50, tick = 50, ask = 200, notice = 0)
        val here = Phone("here", null, patient)
        val there = Phone("there", null, patient)
        Wires(listOf(600_000), silent = true)
        here.send(there, *files.toTypedArray())
        until("it hangs") { there.moved() > 0 && here.transfers().single().number("speed") == 0L }
        Thread.sleep(500)
        assertEquals("it could still be slow", listOf("moving"), here.phases())
        there.client.leave()
        there.comeBack()
        val started = System.nanoTime()
        here.ends("done")
        assertTrue(System.nanoTime() - started < 5_000_000_000)
        there.hasAll()
    }

    private fun throughTheServer(leave: (Phone, Phone, Int) -> Unit) {
        // Nothing can be reached directly, so there is no need to wait for it.
        val limits = Limits(answer = 1_500, direct = 60, pause = 20, tick = 50, back = 1_000, ask = 100, wait = 6_000, notice = 0)
        val here = Phone("here", key, limits, direct = false)
        val there = Phone("there", key, limits, direct = false)
        // 5 starts and ends, 7 pieces, the end, and the answers between them.
        for (place in 0..21) {
            val frames = AtomicInteger()
            hub.changeFrame = { _, frame ->
                if (frames.getAndIncrement() == place) {
                    // Not from inside of the server.
                    val done = java.util.concurrent.CountDownLatch(1)
                    later { leave(here, there, place); done.countDown() }
                    done.await()
                    emptyList()
                } else listOf(frame)
            }
            here.send(there, *files.toTypedArray())
            here.ends("done")
            there.ends("done")
            there.hasAll()
            listOf(here, there).forEach { it.forgetAll() }
            until("both are there") { here.others().size == 1 && there.others().size == 1 }
        }
    }

    @Test fun theServerLosesTheSender() = throughTheServer { here, _, _ -> here.client.leave(); here.comeBack() }
    @Test fun theServerLosesTheReceiver() = throughTheServer { _, there, _ -> there.client.leave(); there.comeBack() }
    @Test fun theServerStartsAgain() = throughTheServer { here, there, _ ->
        listOf(here, there).forEach { it.client.leave() }
        listOf(here, there).forEach { it.comeBack() }
    }

    @Test fun fromDirectToTheServerAndBack() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        val large = Memory(bytes(24_000_000), "lớn.bin")
        there.writing = { Thread.sleep(4) }
        here.send(there, large)
        until("some of it") { there.moved() > 1_000_000 }
        assertEquals("tcp", there.transfers().single().text("way"))
        // From the Wi-Fi at home to mobile data.
        here.connects = false; here.direct = false
        there.connects = false
        here.loseNetwork()
        until("both wait") { here.phases() == listOf("paused") && there.phases() == listOf("paused") }
        assertEquals(10L, here.transfers().single().number("secondsLeft"))
        here.comeBack()
        until("it goes on through the server") { there.transfers().single().text("way") == "relay" && there.phases() == listOf("moving") }
        val before = there.moved()
        until("some more") { there.moved() > before + 1_000_000 }
        // And home again.
        here.connects = true; here.direct = true
        there.connects = true
        here.loseNetwork()
        here.comeBack()
        here.ends("done")
        there.hasAll(listOf(large))
        assertEquals("tcp", here.transfers().single().text("way"))
    }

    @Test fun theLastWordIsLost() {
        val here = Phone("here", key, direct = false)
        val there = Phone("there", key, direct = false)
        // Everything is saved; only the sender does not hear it.
        hub.changeFrame = { _, frame ->
            val lastWord = frame.size == RelayCarrier.HEADER + 1 + TAG_LENGTH && ByteBuffer.wrap(frame).uuid().toString() == here.client.id
            if (lastWord) emptyList() else listOf(frame)
        }
        here.send(there, *files.toTypedArray())
        there.ends("done")
        here.client.leave()
        until("it waits") { here.phases() == listOf("paused") }
        here.comeBack()
        here.ends("done")
        assertEquals(5L, here.transfers().single().number("finishedFiles"))
        assertEquals(1, there.transfers().size)
        there.hasAll()
    }

    /** A large file of which some has arrived, and a line that is gone. */
    private fun broken(key: ByteArray?, limits: Limits = quick, file: Source = Memory(bytes(9_000_000), "a")): Pair<Phone, Phone> {
        val here = Phone("here", key, limits)
        val there = Phone("there", key, limits)
        there.writing = { Thread.sleep(5) }
        here.send(there, file)
        until("some of it") { there.moved() > 1_000_000 }
        here.loseNetwork()
        until("both wait") { here.phases() == listOf("paused") && there.phases() == listOf("paused") }
        there.writing = {}
        return here to there
    }

    /* Signed out */

    @Test fun aDeviceThatIsSignedOutEndsEverythingWithIt() {
        for (direct in listOf(true, false)) for (sends in listOf(true, false)) {
            val here = Phone("here", key, direct = direct)
            val there = Phone("there", key, direct = direct)
            val from = if (sends) here else there
            val to = if (sends) there else here
            to.writing = { Thread.sleep(5) }
            from.send(to, Memory(bytes(9_000_000), "a"))
            from.send(to, Memory(bytes(3), "waits"))
            until("some of it") { to.moved() > 1_000_000 }
            hub.signOut(there)
            here.ends("signedOutThere")
            there.ends("signedOut")
            assertTrue("nothing waits for it", here.outcomes().all { it == "signedOutThere" } && there.outcomes().all { it == "signedOut" })
            assertTrue("nothing half is left", to.saved.isEmpty())
            here.client.leave()
        }
    }

    @Test fun aDeviceThatHasAnotherIdSinceIsMeantToo() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        there.writing = { Thread.sleep(5) }
        here.send(there, Memory(bytes(9_000_000), "a"))
        until("some of it") { there.moved() > 1_000_000 }
        there.client.leave()
        there.comeBack()
        until("the new id is known") { there.client.id in here.engine.ids() }
        hub.signOut(there)
        here.ends("signedOutThere")
        there.ends("signedOut")
    }

    @Test fun anotherDeviceWithTheSameNameIsNotMeant() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        val other = Phone("there", key)
        until("both are there") { here.others().size == 2 }
        there.writing = { Thread.sleep(5) }
        here.send(there, Memory(bytes(3_000_000), "a"))
        until("some of it") { there.moved() > 1_000_000 }
        hub.signOut(other)
        here.ends("done")
        there.ends("done")
    }

    @Test fun whoComesBackAsAnotherAppHasForgotten() {
        val (here, there) = broken(key)
        // The receiver was closed and opened again.
        there.engine.close()
        assertTrue(there.parts.isEmpty())
        there.client.leave()
        val again = Phone("there", key)
        here.comeBack()
        here.ends("failedThere")
        assertTrue(again.saved.isEmpty())
    }

    @Test fun aSenderThatStartedAgainIsNotKeptWaiting() {
        val (_, there) = broken(null)
        val again = Phone("here", null)
        again.send(there, Memory(bytes(10), "mới"))
        again.ends("done")
        assertEquals(listOf("lost", "done"), there.outcomes())
        assertEquals(listOf("mới"), there.saved.keys.toList())
        assertTrue(there.parts.isEmpty())
    }

    @Test fun cancelledWhileItWaits() {
        for (key in listOf(key, null)) for (senderCancels in listOf(true, false)) {
            val (here, there) = broken(key)
            val (first, second) = if (senderCancels) here to there else there to here
            first.engine.cancel(first.transfers().single().text("id")!!)
            first.ends("cancelled")
            assertEquals(listOf<String?>(null), second.outcomes())
            here.comeBack()
            second.ends("cancelledThere")
            assertTrue(there.saved.isEmpty() && there.parts.isEmpty())
            hub.clients.toList().forEach { it.leave() }
        }
    }

    @Test fun afterALongTimeItEnds() {
        val (here, there) = broken(key, Limits(answer = 1_500, direct = 700, pause = 50, tick = 50, ask = 100, wait = 1_000, notice = 0))
        here.ends("notBack")
        there.ends("notBack")
        assertTrue(there.saved.isEmpty())
        // The slot is free for the next one.
        here.comeBack()
        here.send(there, Memory(bytes(10), "sau"))
        here.ends("done", 1)
    }

    @Test fun eachPauseHasItsOwnTime() {
        val (here, there) = broken(key, Limits(answer = 1_500, direct = 700, pause = 50, tick = 50, ask = 100, wait = 2_000, notice = 0), Memory(bytes(40_000_000), "a"))
        there.writing = { Thread.sleep(5) }
        repeat(3) {
            Thread.sleep(1_000)
            val before = there.moved()
            here.comeBack()
            until("it goes on") { there.moved() > before && here.moved() > before }
            here.loseNetwork()
            until("both wait again") { here.phases() == listOf("paused") && there.phases() == listOf("paused") }
        }
        here.comeBack()
        there.writing = {}
        here.ends("done")
    }

    @Test fun closingWhileItWaits() {
        val (here, there) = broken(key)
        here.engine.close()
        there.engine.close()
        assertEquals(listOf("stopped", "stopped"), here.outcomes() + there.outcomes())
        assertTrue(there.parts.isEmpty() && !here.busy && !there.busy)
    }

    /* Strangers */

    private fun Phone.say(to: Phone, body: JsonObject) = client.send(buildJsonObject {
        put("type", "MESSAGE"); put("to", to.client.id); put("body", body)
    }.toString())

    private fun body(message: String): JsonObject = parseObject(message)["body"] as JsonObject

    private fun question(transfer: UUID, session: UUID, proof: ByteArray) =
        Body.Resume(transfer, session, proof, listOf("127.0.0.1"), 0).toJson()

    @Test fun withoutTheSecretNobodyIsHeard() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        val stranger = Phone("stranger", null)
        there.writing = { Thread.sleep(5) }
        here.send(there, Memory(bytes(9_000_000), "a"))
        until("some of it") { there.moved() > 1_000_000 }
        val offer = body(hub.messages.first { it.contains("\"offer\"") })
        val transfer = uuid(offer.text("transfer"))!!
        val secret = Base64.getDecoder().decode(offer.text("secret"))
        val session = UUID.randomUUID()
        val good = FileCrypto.resumeProof(secret, transfer, session)
        val bad = listOf(
            question(transfer, session, ByteArray(32)), question(transfer, session, ByteArray(0)),
            question(transfer, session, FileCrypto.resumeProof(ByteArray(32), transfer, session)),
            question(transfer, UUID.randomUUID(), good), question(transfer, session, FileCrypto.connectProof(secret, transfer, 1)),
            // The keys of the first connection are used up.
            question(transfer, transfer, FileCrypto.resumeProof(secret, transfer, transfer)),
        )
        bad.forEach { stranger.say(there, it) }
        // Nor does an answer count that nobody asked for.
        stranger.say(here, Body.Resumed(transfer, session, ByteArray(32), 1, 0, emptyList(), 0, true).toJson())
        Thread.sleep(200)
        assertEquals(listOf("moving", "moving"), here.phases() + there.phases())
        assertEquals(0, hub.messages.count { it.contains("\"resumed\"") && it.contains(stranger.client.id) })
        // One that nobody knows is answered, whatever it proves.
        stranger.say(there, question(UUID.randomUUID(), session, good))
        until("an answer") { hub.messages.any { it.contains(stranger.client.id) && it.contains("\"cancel\"") } }
        there.writing = {}
        here.ends("done")
    }

    @Test fun anAnswerThatIsNotProvenIsIgnored() {
        val (here, there) = broken(null)
        val changed = AtomicInteger()
        // The server lies about the place.
        hub.changeBody = { body ->
            if (body.text("op") == "resumed" && changed.getAndIncrement() < 3) JsonObject(body + ("offset" to JsonPrimitive(0))) else body
        }
        here.comeBack()
        here.ends("done")
        assertTrue(changed.get() > 3)
        assertEquals(1, there.saved.size)
    }

    @Test fun aSessionIsGoodOnce() {
        val (here, there) = broken(null)
        here.comeBack()
        there.writing = { Thread.sleep(5) }
        until("it goes on") { there.phases() == listOf("moving") && there.moved() > 2_000_000 }
        val old = hub.messages.last { it.contains("\"resume\"") }
        val answers = hub.messages.count { it.contains("\"resumed\"") }
        here.say(there, body(old))
        Thread.sleep(150)
        assertEquals(listOf("moving"), there.phases())
        assertEquals(answers, hub.messages.count { it.contains("\"resumed\"") })
        // After a break the next question has another one.
        here.loseNetwork()
        here.comeBack()
        there.writing = {}
        here.ends("done")
        val sessions = hub.messages.filter { it.contains("\"resume\"") }.map { body(it).text("as") }
        // One of them is the copy from above.
        assertEquals(sessions.size - 1, sessions.toSet().size)
        assertTrue(offerId() !in sessions)
        // Asked again when it is all over: the same answer, and nothing starts.
        val last = body(hub.messages.last { it.contains("\"resume\"") })
        here.say(there, last)
        until("done") { hub.messages.any { it.contains("\"done\":true") } }
        assertEquals(1, there.transfers().size)
    }

    private fun offerId() = body(hub.messages.first { it.contains("\"offer\"") }).text("transfer")

    /* The files */

    private open class Changing(content: ByteArray, @Volatile var version: String?) : Source {
        @Volatile var content = content
        override val name = "a"
        override val size = content.size.toLong()
        var opened = 0
        override fun version() = version
        override fun open(): InputStream { opened++; return ByteArrayInputStream(content) }
    }

    @Test fun aFileThatChangedMeanwhileIsNotFinished() {
        val file = Changing(bytes(9_000_000), "yesterday")
        val (here, there) = broken(key, file = file)
        file.version = "today"
        here.comeBack()
        here.ends("changed")
        there.ends("failedThere")
        assertTrue(there.saved.isEmpty())
        hub.clients.toList().forEach { it.leave() }

        // Without a word about it the hash still tells.
        val quiet = Changing(bytes(9_000_000), null)
        val (one, other) = broken(key, file = quiet)
        quiet.content = bytes(9_000_000, 1)
        one.comeBack()
        other.ends("damaged")
        one.ends("failedThere")
        assertTrue(other.saved.isEmpty())
    }

    @Test fun theHashIsMadeAgainWhenItIsNotKnownAnyMore() {
        // Small files behind a large one: the other device may still be in the large one.
        val here = Phone("here", null)
        val there = Phone("there", null)
        val files = listOf(Memory(bytes(2_000_000), "lớn"), Memory(bytes(200_000), "vừa"), Memory(bytes(10), "nhỏ"))
        there.writing = { if (it > 1_000_000) Thread.sleep(400) }
        here.send(there, *files.toTypedArray())
        until("all is under way") { here.transfers().single().number("finishedFiles") == 3L }
        there.writing = {}
        there.engine.networkChanged()
        here.ends("done")
        there.hasAll(files)
    }

    /* The server's limit */

    @Test fun whatIsLeftCountsForTheServer() {
        hub.limit = 5_000_000
        val here = Phone("here", null)
        val there = Phone("there", null)
        val large = Memory(bytes(12_000_000), "a")
        there.writing = { Thread.sleep(5) }
        here.send(there, large)
        until("some of it") { there.moved() > 2_000_000 }
        listOf(here, there).forEach { it.connects = false; it.direct = false }
        here.engine.networkChanged()
        until("it asked, and there was no way") { hub.messages.count { it.contains("\"resumed\"") } >= 2 }
        assertEquals(listOf("paused"), here.phases())
        assertTrue(hub.messages.none { it.contains("\"relay\"") })
        // In reach again for a while, and gone with less than the limit left.
        listOf(here, there).forEach { it.connects = true; it.direct = true }
        until("more of it") { there.moved() > 8_000_000 }
        listOf(here, there).forEach { it.connects = false; it.direct = false }
        here.engine.networkChanged()
        there.writing = {}
        here.ends("done")
        assertEquals("relay", here.transfers().single().text("way"))
        there.hasAll(listOf(large))
    }

    /** The server passes nothing more on from its [frame]th record on. */
    private fun Phone.isRefusedFrom(frame: Int, before: (ByteArray) -> Unit = {}) {
        val frames = AtomicInteger()
        hub.changeFrame = { _, record ->
            val number = frames.incrementAndGet()
            if (number < frame) before(record)
            if (number == frame) {
                val session = ByteBuffer.wrap(record).run { getLong(); getLong(); uuid() }
                client.deliver("""{"type":"RELAY_REFUSED","transfer":"$session","limitBytes":5,"usedUp":"day"}""")
            }
            if (number >= frame) emptyList() else listOf(record)
        }
    }

    @Test fun theLimitOfTheServerIsSaidAtOnce() {
        val here = Phone("here", null, direct = false)
        val there = Phone("there", null, direct = false)
        here.isRefusedFrom(5)
        here.send(there, *files.toTypedArray())
        here.ends("unreachable")
        there.ends("failedThere")
    }

    @Test fun aServerThatIsUsedUpIsLeftAlone() {
        val here = Phone("here", null, direct = false)
        val there = Phone("there", null, direct = false)
        val broken = java.util.concurrent.atomic.AtomicBoolean()
        // Going on, not at the start.
        here.isRefusedFrom(8) { if (hub.messages.count { it.contains("\"relay\"") } == 1 && broken.compareAndSet(false, true)) later { here.engine.networkChanged() } }
        here.send(there, *files.toTypedArray())
        until("both wait") {
            hub.messages.count { it.contains("\"relay\"") } == 2 && here.phases() == listOf("paused") && there.phases() == listOf("paused")
        }
        Thread.sleep(1_000)
        assertEquals("not once more", 2, hub.messages.count { it.contains("\"relay\"") })
        assertEquals(listOf(null, null), here.outcomes() + there.outcomes())
        // On the same Wi-Fi it goes on.
        listOf(here, there).forEach { it.connects = true; it.direct = true }
        here.ends("done")
        there.hasAll()
    }

    @Test fun aWayIsGoodForOneConnection() {
        val here = Phone("here", null, direct = false)
        val there = Phone("there", null, direct = false)
        val large = Memory(bytes(3_000_000), "a")
        val (sent, answers) = List(2) { java.util.concurrent.CopyOnWriteArrayList<ByteArray>() }
        hub.changeFrame = { _, frame ->
            (if (ByteBuffer.wrap(frame).uuid().toString() == there.client.id) sent else answers).add(frame)
            listOf(frame)
        }
        there.writing = { Thread.sleep(20) }
        here.send(there, large)
        until("some of it") { answers.isNotEmpty() }
        val server = here.client
        here.loseNetwork()
        until("it waits") { there.phases() == listOf("paused") }
        // The server says everything once more. A second answer with the same keys would give them away.
        val before = answers.size
        val from = uuid(server.id)!!.bytes()
        there.client.deliver("""{"type":"MESSAGE","from":"${server.id}","body":${body(hub.messages.last { it.contains("\"relay\"") })}}""")
        sent.forEach { there.client.deliver(from + it.copyOfRange(16, it.size)) }
        Thread.sleep(500)
        assertEquals(before, answers.size)
        assertEquals(listOf("paused"), there.phases())
        there.writing = {}
        here.comeBack()
        here.ends("done")
        there.hasAll(listOf(large))
    }

    @Test fun readingTheStartAgainMayTakeLonger() {
        // Nobody can tell whether it is still the same, and the storage is slow.
        val slow = object : Changing(bytes(9_000_000), null) {
            @Volatile var pause = 0L
            override fun open() = object : ByteArrayInputStream(content) {
                override fun read(target: ByteArray, offset: Int, length: Int) = super.read(target, offset, length).also { Thread.sleep(pause) }
            }
        }
        val (here, there) = broken(key, Limits(answer = 1_500, direct = 700, pause = 50, tick = 50, idle = 600, ask = 100, wait = 6_000, notice = 0), slow)
        slow.pause = 1_500 / (there.moved() / CHUNK)
        here.comeBack()
        here.ends("done")
        there.hasAll(listOf(Memory(slow.content, "a")))
    }

    /** With the usual half minute of silence, so that nothing gets well by waiting. */
    private val patient = Limits(answer = 1_500, direct = 600, pause = 50, tick = 50, back = 1_000, ask = 100, wait = 60_000, notice = 0)

    private fun after(op: String, action: () -> Unit) {
        val isFirst = java.util.concurrent.atomic.AtomicBoolean(true)
        hub.dropMessage = { frame ->
            // Only once the other device has it, and not from inside of the server.
            if ((frame["body"] as JsonObject).text("op") == op && isFirst.getAndSet(false)) later(100, action)
            false
        }
    }

    @Test fun anotherIdWhileTheyLookForALine() {
        val here = Phone("here", null, patient, direct = false)
        val there = Phone("there", null, patient, direct = false)
        val large = Memory(bytes(3_000_000), "a")
        for (isNoticed in listOf(true, false)) for (phone in listOf(here, there)) {
            there.writing = { Thread.sleep(20) }
            here.send(there, large)
            until("some of it") { there.moved() > 0 }
            // The second change comes while the sender still tries to reach the other one directly.
            after("resumed") { phone.changeNetwork(isNoticed) }
            phone.changeNetwork()
            there.writing = {}
            here.ends("done")
            there.ends("done")
            there.hasAll(listOf(large))
            hub.clients.removeAll { !it.open }
            hub.announce()
            listOf(here, there).forEach { it.forgetAll() }
            until("both are there") { here.others().size == 1 && there.others().size == 1 }
        }
    }

    @Test fun aLineFromTheOldNetworkIsNotUsed() {
        val (here, there) = broken(null, patient)
        val isFirst = java.util.concurrent.atomic.AtomicBoolean(true)
        listOf(here, there).forEach { it.connects = true; it.direct = true }
        // The connection would be made, but what it goes over is gone.
        here.connecting = { if (isFirst.getAndSet(false)) here.engine.networkChanged() }
        here.comeBack()
        here.ends("done")
        there.ends("done")
        assertTrue(hub.messages.count { it.contains("\"resumed\"") } >= 2)
    }

    @Test fun manyQuickChangesOfTheNetwork() {
        val random = kotlin.random.Random(298)
        val (here, there) = listOf("here", "there").map { Phone(it, null, patient) }
        val large = Memory(bytes(3_000_000), "a")
        repeat(16) { round ->
            there.writing = { Thread.sleep(20) }
            here.send(there, large)
            until("some of it") { there.moved() > 0 }
            val phone = if (random.nextBoolean()) here else there
            repeat(random.nextInt(2, 6)) {
                val isNear = random.nextBoolean()
                listOf(here, there).forEach { it.connects = isNear; it.direct = isNear }
                phone.changeNetwork(random.nextBoolean())
                Thread.sleep(random.nextLong(0, 200))
            }
            here.ends("done")
            there.ends("done")
            assertArrayEquals("round $round", large.content, there.saved.values.single())
            hub.clients.removeAll { !it.open }
            hub.announce()
            listOf(here, there).forEach { it.forgetAll() }
            until("both are there") { here.others().size == 1 && there.others().size == 1 }
        }
    }

    /* Who is who */

    @Test fun theOldIdMayStayInTheListForAWhile() {
        val (here, there) = broken(key)
        // The server has not noticed yet that the receiver's old connection is dead.
        val dead = there.client
        dead.open = false
        there.engine.disconnected(dead)
        there.comeBack()
        here.comeBack()
        here.send(there, Memory(bytes(10), "sau"))
        here.ends("done")
        assertEquals(1, there.outcomes().count { it == "done" })
    }

    @Test fun whatWaitsBehindItGoesToTheSameDevice() {
        val (here, there) = broken(key)
        val old = there.client.id
        here.engine.send(old, listOf(Memory(bytes(10), "b")))
        there.client.leave()
        // Another one with the same name was there in between.
        val twin = Phone("there", key)
        there.comeBack()
        here.comeBack()
        here.ends("done")
        here.ends("done", 1)
        assertEquals(listOf("a", "b"), there.saved.keys.toList())
        assertTrue(twin.saved.isEmpty())
        assertNotEquals(old, there.client.id)
    }

    @Test fun manyBreaksAtRandom() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        val random = kotlin.random.Random(7)
        repeat(12) { round ->
            Wires(List(random.nextInt(1, 6)) { random.nextLong(0, 900_000) })
            here.send(there, *files.toTypedArray())
            val stop = java.util.concurrent.atomic.AtomicBoolean()
            // Before that it is no transfer yet that could go on.
            until("it moves") { here.phases().last() == "moving" || here.outcomes().last() != null }
            val trouble = Thread {
                while (!stop.get()) {
                    Thread.sleep(random.nextLong(5, 60))
                    val phone = if (random.nextBoolean()) here else there
                    if (random.nextBoolean()) phone.engine.networkChanged() else { phone.client.leave(); phone.comeBack() }
                    Thread.sleep(200)
                }
            }
            if (round % 2 == 1) trouble.start() else stop.set(true)
            here.ends("done")
            stop.set(true)
            trouble.join()
            there.ends("done")
            there.hasAll()
            listOf(here, there).forEach { it.forgetAll() }
            until("both are there") { here.others().size == 1 && there.others().size == 1 }
        }
    }
}
