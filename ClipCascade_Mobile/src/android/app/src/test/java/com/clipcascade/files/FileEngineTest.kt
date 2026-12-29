package com.clipcascade.files

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.ServerSocket
import java.net.Socket
import java.nio.ByteBuffer
import java.util.Base64
import java.util.Collections
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.random.Random
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** Whole transfers between two devices in this process: over TCP on this computer and over a server in memory. */
class FileEngineTest {
    private val key = ByteArray(32) { it.toByte() }
    private val quick = Limits(answer = 1_500, direct = 700, listen = 1_500, proof = 300, idle = 1_500, pause = 50, tick = 50, back = 1_000, warn = 1_000)
    private val hub = Hub()
    private val phones = ArrayList<Phone>()

    @After fun closeAll() = phones.forEach { it.engine.close() }

    /** The server: passes messages and frames on, like the real one, and lets a test change them. */
    private class Hub {
        var limit = -1L
        val clients = Collections.synchronizedList(ArrayList<Client>())
        val messages = Collections.synchronizedList(ArrayList<String>())
        var changeFrame: (Int, ByteArray) -> List<ByteArray> = { _, frame -> listOf(frame) }
        var dropMessage: (JsonObject) -> Boolean = { false }
        private val frames = java.util.concurrent.atomic.AtomicInteger()

        inner class Client(val receiver: FileEngine) : Signal {
            val id: String = UUID.randomUUID().toString()
            var name = ""
            @Volatile var open = true
            private val line = Executors.newSingleThreadExecutor { Thread(it).apply { isDaemon = true } }

            fun deliver(text: String) = line.execute { receiver.received(this, text) }
            fun deliver(frame: ByteArray) = line.execute { receiver.received(this, frame) }
            override fun waiting() = 0L

            override fun send(text: String): Boolean {
                if (!open) return false
                assertTrue("a text frame has at most 64 KiB", text.toByteArray().size <= MAX_TEXT_FRAME)
                messages.add(text)
                val frame = parseObject(text)
                when (frame.text("type")) {
                    "HELLO" -> {
                        name = frame.text("name")!!
                        deliver("""{"type":"WELCOME","id":"$id"}""")
                        clients.add(this)
                        announce()
                    }
                    "MESSAGE" -> {
                        if (dropMessage(frame)) return true
                        val target = clients.find { it.id == frame.text("to") }
                        if (target == null) deliver("""{"type":"GONE","id":"${frame.text("to")}"}""")
                        else target.deliver(buildJsonObject {
                            put("type", "MESSAGE"); put("from", id); put("body", frame["body"]!!)
                        }.toString())
                    }
                }
                return true
            }

            override fun send(frame: ByteArray): Boolean {
                if (!open) return false
                assertTrue(frame.size <= 300 * 1024)
                val target = clients.find { it.id == ByteBuffer.wrap(frame).uuid().toString() } ?: return true
                for (changed in changeFrame(frames.getAndIncrement(), frame)) {
                    target.deliver(uuid(id)!!.bytes() + changed.copyOfRange(16, changed.size))
                }
                return true
            }

            fun leave() {
                open = false
                clients.remove(this)
                receiver.disconnected(this)
                announce()
            }
        }

        fun announce() = synchronized(clients) {
            val all = buildJsonObject {
                put("type", "DEVICES")
                put("devices", buildJsonArray {
                    clients.forEach { add(buildJsonObject { put("id", it.id); put("name", it.name); put("kind", "android") }) }
                })
            }.toString()
            clients.forEach { it.deliver(all) }
        }
    }

    private class Memory(val content: ByteArray, override val name: String, override val size: Long = content.size.toLong()) : Source {
        @Volatile var released = false
        override fun open(): InputStream = object : ByteArrayInputStream(content) {
            // Small pieces, as some apps deliver them.
            override fun read(target: ByteArray, offset: Int, length: Int) = super.read(target, offset, minOf(length, 10_000))
        }
        override fun release() { released = true }
    }

    private inner class Phone(
        private val name: String, key: ByteArray?, limits: Limits = quick, direct: Boolean = true, connects: Boolean = direct,
        val receives: Boolean = true, val free: Long? = null,
    ) : FileEngine.Host {
        val saved = Collections.synchronizedMap(LinkedHashMap<String, ByteArray>())
        val parts = Collections.synchronizedSet(HashSet<Any>())
        @Volatile var state = JsonObject(emptyMap())
        @Volatile var busy = false
        @Volatile var writing: (Int) -> Unit = {}
        val network = Network({ if (direct) listOf("127.0.0.1") else emptyList() }, { connects })
        val engine = FileEngine(this, key, limits, network)
        var client = hub.Client(engine)
        @Volatile var problem: Failure? = null

        init {
            phones.add(this)
            engine.connected(client, name, hub.limit)
        }

        /** With a new id, like after each new connection to the real server. */
        fun comeBack() {
            client = hub.Client(engine)
            engine.connected(client, name, hub.limit)
        }

        override fun mayReceive() = receives
        override fun changed(state: JsonObject) { this.state = state }
        override fun busy(on: Boolean) { busy = on }
        override fun storage() = object : Storage {
            init { problem?.let { throw it } }
            override val folder = "folder"
            override fun freeBytes() = free
            override fun create(name: String): Part = object : Part {
                val bytes = ByteArrayOutputStream()
                init { parts.add(this) }
                override fun write(bytes: ByteArray, offset: Int, length: Int) {
                    writing(this.bytes.size())
                    this.bytes.write(bytes, offset, length)
                }
                override fun keep() {
                    parts.remove(this)
                    var free = name
                    var number = 0
                    while (free in saved) free = FileNames.numbered(name, ++number)
                    saved[free] = bytes.toByteArray()
                }
                override fun discard() { parts.remove(this) }
            }
        }

        fun transfers() = (engine.state()["transfers"] as JsonArray).map { it as JsonObject }
        fun outcomes() = transfers().map { it.text("outcome") }
        fun others() = (engine.state()["devices"] as JsonArray).map { (it as JsonObject).text("name") }
        fun send(to: Phone, vararg files: Source) {
            until("${to.client.id} is known") { others().isNotEmpty() }
            engine.send(to.client.id, files.toList())
        }
    }

    private fun until(what: String, seconds: Int = 20, condition: () -> Boolean) {
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds.toLong())
        while (!condition()) {
            if (System.nanoTime() > end) fail("Never happened: $what\n" + phones.joinToString("\n") { it.engine.state().toString() })
            Thread.sleep(10)
        }
    }

    private fun Phone.ends(outcome: String, index: Int = 0) {
        until("$outcome of transfer $index") { outcomes().getOrNull(index) != null }
        assertEquals(outcome, outcomes()[index])
        until("everything is closed") { !busy && parts.isEmpty() }
    }

    private fun bytes(size: Int, seed: Int = size) = Random(seed).nextBytes(size)

    /* It works */

    private fun wholeTransfer(key: ByteArray?, direct: Boolean, way: String) {
        val here = Phone("here", key, direct = direct)
        val there = Phone("there", key, direct = direct)
        val files = listOf(
            Memory(bytes(9_000_001), "Phim gia đình.mp4"), Memory(ByteArray(0), "trống.txt"),
            Memory(bytes(CHUNK), "đúng một phần.bin"), Memory(bytes(3), "Phim gia đình.mp4"),
        )
        here.send(there, *files.toTypedArray())
        there.ends("done")
        here.ends("done")
        assertEquals(listOf("Phim gia đình.mp4", "trống.txt", "đúng một phần.bin", "Phim gia đình (1).mp4"), there.saved.keys.toList())
        files.zip(there.saved.values).forEach { (file, saved) -> assertArrayEquals(file.name, file.content, saved) }
        for (phone in listOf(here, there)) {
            val transfer = phone.transfers().single()
            assertEquals(way, transfer.text("way"))
            assertEquals(transfer.number("total"), transfer.number("moved"))
            assertEquals(4L, transfer.number("finishedFiles"))
        }
        assertTrue(files.all { it.released })
        val seen = hub.messages.joinToString()
        assertEquals("the server sees names only without encryption", key == null, seen.contains("Phim gia"))
    }

    @Test fun straightWithEncryption() = wholeTransfer(key, true, "tcp")
    @Test fun straightWithoutEncryption() = wholeTransfer(null, true, "tcp")
    @Test fun throughTheServerWithEncryption() = wholeTransfer(key, false, "relay")
    @Test fun throughTheServerWithoutEncryption() = wholeTransfer(null, false, "relay")

    @Test fun oneSideThatCanConnectIsEnough() {
        for (senderConnects in listOf(true, false)) {
            val here = Phone("here", key, connects = senderConnects)
            val there = Phone("there", key, connects = !senderConnects)
            here.send(there, Memory(bytes(1000), "a"))
            here.ends("done")
            assertEquals("tcp", here.transfers().single().text("way"))
            hub.clients.toList().forEach { it.leave() }
        }
    }

    @Test fun bothDirectionsAtOnceAndAQueue() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        here.send(there, Memory(bytes(5_000_000), "1"))
        here.send(there, Memory(bytes(200), "2"))
        there.send(here, Memory(bytes(4_000_000), "3"))
        here.send(there, Memory(bytes(300), "4"))
        until("all four") { here.outcomes().count { it == "done" } == 4 && there.outcomes().count { it == "done" } == 4 }
        assertEquals(listOf("1", "2", "4"), there.saved.keys.toList())
        assertEquals(listOf("3"), here.saved.keys.toList())
    }

    @Test fun moreFilesThanOneOfferHoldsGoInSeveral() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        here.send(there, *Array(700) { Memory(byteArrayOf(it.toByte()), "tệp số $it có tên khá dài để không vừa một lần gửi ${"x".repeat(90)}.txt") })
        until("all of them", 40) { here.transfers().size > 1 && here.outcomes().all { it == "done" } }
        until("all of them there") { there.saved.size == 700 }
    }

    @Test fun offersKeepBelowTheLimitOfTheServer() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        hub.dropMessage = { true }
        here.send(there, *Array(501) { Memory(byteArrayOf(1), "$it") })
        assertEquals(listOf(500L, 1L), here.transfers().map { it.number("files") })
    }

    /* Both people can stop it, and nothing half-done stays */

    @Test fun theSenderCancels() = cancelled(cancelHere = true, direct = true)
    @Test fun theReceiverCancels() = cancelled(cancelHere = false, direct = true)
    @Test fun theSenderCancelsThroughTheServer() = cancelled(cancelHere = true, direct = false)
    @Test fun theReceiverCancelsThroughTheServer() = cancelled(cancelHere = false, direct = false)

    private fun cancelled(cancelHere: Boolean, direct: Boolean) {
        val here = Phone("here", key, direct = direct)
        val there = Phone("there", key, direct = direct)
        there.writing = { Thread.sleep(20) }
        here.send(there, Memory(bytes(10), "nhỏ"), Memory(bytes(60_000_000), "lớn"))
        until("some of the second file") { (there.transfers().firstOrNull()?.number("moved") ?: 0) > 1_000_000 }
        val (first, second) = if (cancelHere) here to there else there to here
        first.engine.cancel(first.transfers().single().text("id")!!)
        first.ends("cancelled")
        second.ends("cancelledThere")
        assertEquals("the finished file stays, the other one leaves nothing", listOf("nhỏ"), there.saved.keys.toList())
        // The next one works.
        there.writing = {}
        here.send(there, Memory(bytes(10), "sau"))
        here.ends("done", 1)
    }

    @Test fun cancelledWhileItWaitsInTheQueue() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        there.writing = { Thread.sleep(20) }
        val waiting = Memory(bytes(5), "chờ")
        here.send(there, Memory(bytes(3_000_000), "a"))
        here.send(there, waiting)
        here.engine.cancel(here.transfers()[1].text("id")!!)
        assertEquals("cancelled", here.outcomes()[1])
        assertTrue(waiting.released)
        here.ends("done")
        assertEquals(listOf("a"), there.saved.keys.toList())
        here.engine.dismiss(here.transfers()[1].text("id")!!)
        assertEquals(1, here.transfers().size)
    }

    @Test fun cancelledRightAfterTheStart() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        repeat(30) { index ->
            here.send(there, Memory(bytes(5), "$index"))
            Thread.sleep(index % 5L)
            here.engine.cancel(here.transfers().last().text("id")!!)
            // Nobody waits for something that does not come any more.
            until("both are free", 2) { !here.busy && !there.busy }
        }
    }

    @Test fun closingEndsEverything() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        there.writing = { Thread.sleep(20) }
        here.send(there, Memory(bytes(60_000_000), "a"))
        here.send(there, Memory(bytes(6), "b"))
        until("it moves") { (there.transfers().firstOrNull()?.number("moved") ?: 0) > 0 }
        there.engine.close()
        assertTrue(there.parts.isEmpty() && there.saved.isEmpty() && !there.busy)
        assertEquals("stopped", (there.state["transfers"] as JsonArray).map { (it as JsonObject).text("outcome") }.single())
        here.ends("cancelledThere")
        here.engine.close()
        assertEquals(listOf("cancelledThere", "stopped"), here.outcomes())
        here.engine.send(there.client.id, listOf(Memory(bytes(1), "c")))
        assertFalse(here.busy)
    }

    /* Refused */

    @Test fun switchedOff() {
        val here = Phone("here", key)
        val there = Phone("there", key, receives = false)
        here.send(there, Memory(bytes(1), "a"))
        here.ends("offThere")
        assertTrue(there.transfers().isEmpty())
    }

    @Test fun notEnoughSpace() {
        val here = Phone("here", key)
        val there = Phone("there", key, free = 1000)
        here.send(there, Memory(bytes(2000), "a"))
        here.ends("noSpaceThere")
        there.ends("noSpace")
    }

    @Test fun spaceRunsOutOnTheWay() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        there.writing = { if (it > 1_000_000) throw Failure(Outcome.NO_SPACE) }
        here.send(there, Memory(bytes(30_000_000), "a"))
        here.ends("noSpaceThere")
        there.ends("noSpace")
        assertTrue(there.saved.isEmpty())
    }

    @Test fun busyWithAThirdDevice() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        val third = Phone("third", key)
        there.writing = { Thread.sleep(20) }
        here.send(there, Memory(bytes(20_000_000), "a"))
        until("it moves") { (there.transfers().firstOrNull()?.number("moved") ?: 0) > 0 }
        third.send(there, Memory(bytes(1), "b"))
        third.ends("busyThere")
        here.engine.cancel(here.transfers().single().text("id")!!)
    }

    @Test fun differentKeysAndEncryptionOnOneSideOnly() {
        for ((mine, theirs) in listOf(key to ByteArray(32), key to null, null to key)) {
            val here = Phone("here", mine)
            val there = Phone("there", theirs)
            here.send(there, Memory(bytes(1), "a"))
            here.ends("encryption")
            assertTrue(there.transfers().isEmpty())
            // Not told again at once, so this one gets no answer. Giving up sends a cancel, which counts too.
            here.send(there, Memory(bytes(1), "a"))
            here.ends("noAnswer", 1)
            Thread.sleep(quick.warn + 200)
            here.send(there, Memory(bytes(1), "a"))
            here.ends("encryption", 2)
            hub.clients.toList().forEach { it.leave() }
        }
    }

    @Test fun aSecondTryAFewSecondsLaterIsAnswered() = assertEquals(3_000L, Limits().warn)

    @Test fun aPlaceThatCannotBeWrittenIsNotBlamedOnTheFiles() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        there.problem = Failure(Outcome.NOT_SAVED)
        here.send(there, Memory(bytes(2000), "a"))
        here.ends("failedThere")
        there.ends("notSaved")
        assertFalse(hub.messages.any { it.contains("\"decline\"") })
        there.problem = Failure(Outcome.NO_SPACE)
        here.send(there, Memory(bytes(2000), "a"))
        here.ends("noSpaceThere", 1)
        there.ends("noSpace", 1)
        assertEquals(1, hub.messages.count { it.contains("\"decline\"") && it.contains("\"space\"") })
    }

    @Test fun nobodyAnswers() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        hub.dropMessage = { true }
        here.send(there, Memory(bytes(1), "a"))
        here.ends("noAnswer")
    }

    @Test fun theOtherDeviceIsGone() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        until("both") { here.others().size == 1 }
        val id = there.client.id
        there.client.leave()
        until("it is off the list") { here.others().isEmpty() }
        here.engine.send(id, listOf(Memory(bytes(1), "a")))
        here.ends("gone")
    }

    private fun Phone.phases() = transfers().map { it.text("phase") }

    @Test fun whatWaitsFollowsADeviceWithANewId() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        there.writing = { Thread.sleep(20) }
        here.send(there, Memory(bytes(3_000_000), "a"))
        here.send(there, Memory(bytes(10), "b"))
        until("it moves") { (there.transfers().firstOrNull()?.number("moved") ?: 0) > 0 }
        val chosen = there.client.id
        // The server starts again.
        listOf(here, there).forEach { it.client.leave() }
        listOf(here, there).forEach { it.comeBack() }
        here.ends("done")
        here.ends("done", 1)
        // Chosen on the screen just before.
        here.engine.send(chosen, listOf(Memory(bytes(10), "c")))
        here.ends("done", 2)
        assertEquals(listOf("a", "b", "c"), there.saved.keys.toList())
    }

    @Test fun aDeviceThatIsGoneMayComeBackWhileOthersGoFirst() {
        val here = Phone("here", key, limits = Limits(answer = 1_500, direct = 700, pause = 50, tick = 50))
        val there = Phone("there", key)
        val third = Phone("third", key)
        until("all") { here.others().size == 2 }
        there.client.leave()
        until("it is off the list") { here.others().size == 1 }
        here.engine.send(there.client.id, listOf(Memory(bytes(10), "a")))
        until("it waits") { here.phases() == listOf("away") }
        here.engine.send(third.client.id, listOf(Memory(bytes(10), "b")))
        here.ends("done", 1)
        assertEquals(null, here.outcomes()[0])
        there.comeBack()
        here.ends("done")
        assertEquals(listOf("a"), there.saved.keys.toList())
        assertEquals(listOf("b"), third.saved.keys.toList())
    }

    @Test fun nothingGoesToAnotherDeviceWithTheSameName() {
        val here = Phone("here", key)
        val one = Phone("twin", key)
        val other = Phone("twin", key)
        until("all") { here.others().size == 2 }
        val chosen = one.client.id
        one.client.leave()
        until("one is off the list") { here.others().size == 1 }
        here.engine.send(chosen, listOf(Memory(bytes(1), "a")))
        here.ends("gone")
        // Nor the other way round, now that the first one has a new id.
        val again = other.client.id
        one.comeBack()
        until("both are there") { here.others().size == 2 }
        other.client.leave()
        until("the other is off the list") { here.others().size == 1 }
        here.engine.send(again, listOf(Memory(bytes(1), "b")))
        here.ends("gone", 1)
        assertTrue(one.saved.isEmpty() && other.saved.isEmpty())
    }

    @Test fun brokenOffersGetAnAnswerOnce() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        until("both") { here.others().size == 1 }
        val transfer = UUID.randomUUID().toString()
        val offer = """{"type":"MESSAGE","to":"${there.client.id}","body":{"op":"offer","transfer":"$transfer","secret":"${
            Base64.getEncoder().encodeToString(ByteArray(32))}","files":[{"name":"../x","size":1}],"addresses":[],"port":0}}"""
        repeat(2) { here.client.send(offer) }
        until("an answer") { hub.messages.any { it.contains("\"decline\"") } }
        Thread.sleep(100)
        assertEquals(1, hub.messages.count { it.contains("\"decline\"") && it.contains("\"invalid\"") })
        assertTrue(there.transfers().isEmpty())
    }

    @Test fun anOfferIsTakenOnlyOnce() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        here.send(there, Memory(bytes(10), "a"))
        here.ends("done")
        there.ends("done")
        here.client.send(hub.messages.first { it.contains(there.client.id) && it.contains("sealed") })
        Thread.sleep(200)
        assertEquals(1, there.transfers().size)
    }

    /* The connection */

    @Test fun tooMuchForTheServerIsExplained() {
        for (limit in listOf(0L, 1000L)) {
            hub.limit = limit
            val here = Phone("here", key, direct = false)
            val there = Phone("there", key, direct = false)
            here.send(there, Memory(bytes(2000), "a"))
            here.ends("unreachable")
            there.ends("failedThere")
            hub.clients.toList().forEach { it.leave() }
        }
    }

    @Test fun theServerRefusesToCarryOn() {
        val here = Phone("here", key, direct = false)
        val there = Phone("there", key, direct = false)
        var refused = false
        hub.changeFrame = { _, frame ->
            if (!refused) {
                refused = true
                val transfer = ByteBuffer.wrap(frame).run { getLong(); getLong(); uuid() }
                here.client.deliver("""{"type":"RELAY_REFUSED","transfer":"$transfer","limitBytes":5}""")
            }
            emptyList()
        }
        here.send(there, Memory(bytes(2000), "a"))
        here.ends("unreachable")
    }

    @Test fun changedRepeatedAndMissingRecordsEndTheTransfer() {
        val changes = listOf<(ByteArray) -> List<ByteArray>>(
            { listOf(it.clone().also { copy -> copy[40] = (copy[40].toInt() xor 1).toByte() }) },
            { listOf(it, it) },
            { emptyList() },
        )
        for (change in changes) {
            val here = Phone("here", key, direct = false)
            val there = Phone("there", key, direct = false)
            var count = 0
            // The third frame of the sender: data in the middle of the file.
            hub.changeFrame = { _, frame ->
                if (ByteBuffer.wrap(frame).uuid().toString() == there.client.id && ++count == 3) change(frame) else listOf(frame)
            }
            here.send(there, Memory(bytes(3_000_000), "a"))
            there.ends("damaged")
            here.ends("failedThere")
            assertTrue(there.saved.isEmpty())
            hub.clients.toList().forEach { it.leave() }
        }
    }

    @Test fun nothingMovesAnyMore() {
        val here = Phone("here", key, direct = false)
        val there = Phone("there", key, direct = false)
        var count = 0
        hub.changeFrame = { _, frame -> if (++count > 4) emptyList() else listOf(frame) }
        hub.dropMessage = { count > 4 }
        here.send(there, Memory(bytes(9_000_000), "a"))
        here.ends("stalled")
        there.ends("stalled")
        assertTrue(there.saved.isEmpty())
    }

    @Test fun losingTheServerEndsOnlyWhatNeedsIt() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        there.writing = { Thread.sleep(5) }
        here.send(there, Memory(bytes(20_000_000), "a"))
        until("it moves") { (there.transfers().firstOrNull()?.number("moved") ?: 0) > 0 }
        here.client.leave()
        here.ends("done")
        there.ends("done")

        val far = Phone("far", key, direct = false)
        far.writing = { Thread.sleep(5) }
        there.send(far, Memory(bytes(20_000_000), "b"))
        until("it moves") { (far.transfers().firstOrNull()?.number("moved") ?: 0) > 0 }
        there.client.leave()
        there.ends("offline", 1)
        far.ends("lost")
    }

    @Test fun theReasonArrivesFromADeviceWithANewId() {
        val large = bytes(60_000_000)
        for (key in listOf(key, null)) {
            val here = Phone("here", key)
            val there = Phone("there", key)
            for ((index, first) in listOf(there, here).withIndex()) {
                there.writing = { Thread.sleep(20) }
                here.send(there, Memory(large, "a"))
                until("it moves") { (there.transfers().getOrNull(index)?.number("moved") ?: 0) > 0 }
                // First only the other device connects again, then both do.
                val again = if (index == 0) listOf(there) else listOf(here, there)
                again.forEach { it.client.leave() }
                until("the list is shorter") { listOf(here, there).all { it.others().isEmpty() } }
                again.forEach { it.comeBack() }
                until("both know each other") { listOf(here, there).all { it.others().size == 1 } }
                first.engine.cancel(first.transfers()[index].text("id")!!)
                first.ends("cancelled", index)
                (if (first === here) there else here).ends("cancelledThere", index)
            }
            hub.clients.toList().forEach { it.leave() }
        }
    }

    @Test fun aStrangerCannotEndATransfer() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        val third = Phone("third", null)
        there.writing = { Thread.sleep(20) }
        here.send(there, Memory(bytes(60_000_000), "a"))
        until("it moves") { (there.transfers().firstOrNull()?.number("moved") ?: 0) > 0 }
        val transfer = here.transfers().single().text("id")
        for (phone in listOf(here, there)) third.client.send(
            """{"type":"MESSAGE","to":"${phone.client.id}","body":{"op":"cancel","transfer":"$transfer","reason":"user"}}""")
        Thread.sleep(200)
        assertEquals(listOf(null, null), here.outcomes() + there.outcomes())
        here.engine.cancel(transfer!!)
        there.ends("cancelledThere")
    }

    @Test fun aDeviceThatLeavesEndsWhatGoesThroughTheServer() {
        val patient = Limits(answer = 1_500, direct = 700, pause = 50, tick = 50)
        val here = Phone("here", null, patient, direct = false)
        val there = Phone("there", null, patient, direct = false)
        here.send(there, Memory(bytes(10), "a"))
        there.ends("done")
        there.client.leave()
        here.ends("done")
        there.comeBack()

        until("it is back") { here.others().size == 1 }
        there.writing = { Thread.sleep(20) }
        here.send(there, Memory(bytes(60_000_000), "b"))
        until("it moves") { (there.transfers().getOrNull(1)?.number("moved") ?: 0) > 0 }
        there.client.leave()
        here.ends("lost", 1)
        there.ends("offline", 1)
        there.comeBack()

        // Before anything has arrived.
        until("it is back again") { here.others().size == 1 }
        val dropped = AtomicBoolean()
        hub.changeFrame = { _, _ -> dropped.set(true); emptyList() }
        here.send(there, Memory(bytes(10), "c"))
        until("the first frame is dropped", condition = dropped::get)
        here.client.leave()
        there.ends("lost", 2)
    }

    @Test fun strangersOnThePortGetNothing() {
        val secret = bytes(32)
        val transfer = UUID.randomUUID()
        val proven = Collections.synchronizedList(ArrayList<TcpCarrier>())
        val workers = Executors.newCachedThreadPool()
        val meeting = Meeting(FileCrypto.SENDER, transfer, secret, quick, Network({ emptyList() }, { true }), workers) { proven.add(it) }
        val magic = "CCFS1".toByteArray() + transfer.bytes()
        fun answer(hello: ByteArray): Int = Socket("127.0.0.1", meeting.port).use {
            it.soTimeout = 2_000
            it.getOutputStream().write(hello)
            try { it.getInputStream().readBytes().size } catch (_: IOException) { 0 }
        }
        val good = FileCrypto.connectProof(secret, transfer, FileCrypto.RECEIVER)
        assertEquals("wrong secret", 0, answer(magic + byteArrayOf(2) + FileCrypto.connectProof(bytes(32, 1), transfer, FileCrypto.RECEIVER)))
        assertEquals("own role", 0, answer(magic + byteArrayOf(1) + FileCrypto.connectProof(secret, transfer, FileCrypto.SENDER)))
        assertEquals("another greeting", 0, answer("GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nAccept: everything here\r\n\r\n".toByteArray()))
        assertEquals("only half of it, then silence", 0, answer(magic))
        assertTrue(proven.isEmpty())
        // It still listens for the right one.
        Socket("127.0.0.1", meeting.port).use {
            it.getOutputStream().write(magic + byteArrayOf(2) + good)
            val proof = ByteArray(32)
            java.io.DataInputStream(it.getInputStream()).readFully(proof)
            assertArrayEquals(FileCrypto.acceptProof(secret, transfer, FileCrypto.RECEIVER), proof)
            until("it is let in") { proven.size == 1 }
        }
        meeting.close()
        workers.shutdown()
        assertTrue(workers.awaitTermination(3, TimeUnit.SECONDS))
    }

    @Test fun anImpostorOnTheOtherSideIsNotUsed() {
        // Something else answers at the address of the other device.
        ServerSocket(0).use { server ->
            Thread { runCatching { while (true) server.accept().getOutputStream().write(ByteArray(32)) } }.apply { isDaemon = true }.start()
            val proven = ArrayList<TcpCarrier>()
            val workers = Executors.newCachedThreadPool()
            val meeting = Meeting(FileCrypto.SENDER, UUID.randomUUID(), bytes(32), quick, Network({ emptyList() }, { true }), workers) { proven.add(it) }
            meeting.connect(listOf("127.0.0.1"), server.localPort)
            Thread.sleep(400)
            meeting.close()
            assertTrue(proven.isEmpty())
            workers.shutdown()
            assertTrue(workers.awaitTermination(3, TimeUnit.SECONDS))
        }
    }

    /* The files */

    @Test fun filesThatChangeOrCannotBeRead() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        val cases = listOf(
            Memory(bytes(10), "shorter", size = 20) to "changed",
            Memory(bytes(20), "longer", size = 10) to "changed",
            object : Source {
                override val name = "gone"
                override val size = 5L
                override fun open(): InputStream = throw SecurityException("no longer allowed")
            } to "unreadable",
        )
        cases.forEachIndexed { index, (source, outcome) ->
            here.send(there, source)
            here.ends(outcome, index)
            there.ends("failedThere", index)
        }
        assertTrue(there.saved.isEmpty())
    }

    @Test fun aFileLargerThanTheMemory() {
        val size = Runtime.getRuntime().maxMemory() + 5
        val here = Phone("here", key)
        var kept = 0L
        val host = object : FileEngine.Host by here {
            override fun storage() = object : Storage {
                override val folder = "nowhere"
                override fun freeBytes(): Long? = null
                override fun create(name: String) = object : Part {
                    override fun write(bytes: ByteArray, offset: Int, length: Int) { kept += length }
                    override fun keep() {}
                    override fun discard() {}
                }
            }
        }
        val engine = FileEngine(host, key, quick, here.network)
        val sink = hub.Client(engine)
        engine.connected(sink, "sink", -1)
        until("both") { here.others().size == 1 }
        here.engine.send(sink.id, listOf(object : Source {
            override val name = "big"
            override val size = size
            override fun open() = object : InputStream() {
                var left = size
                override fun read() = if (left-- > 0) 7 else -1
                override fun read(target: ByteArray, offset: Int, length: Int): Int {
                    if (left <= 0) return -1
                    val count = minOf(left, length.toLong()).toInt()
                    left -= count
                    return count
                }
            }
        }))
        until("it is over", 100) { here.outcomes().singleOrNull() != null }
        assertEquals("done", here.outcomes().single())
        assertEquals(size, kept)
        engine.close()
    }

    @Test fun oddFramesFromTheServerAreIgnored() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        for (text in listOf("", "null", "[]", "{", "{}", """{"type":"DEVICES"}""", """{"type":"DEVICES","devices":[7,{"id":"x"},{}]}""",
            """{"type":"MESSAGE"}""", """{"type":"MESSAGE","from":"x","body":7}""", """{"type":"NEW"}""", """{"type":"GONE"}""",
            """{"type":"RELAY_REFUSED","transfer":7}""")) here.client.deliver(text)
        for (size in listOf(0, 5, 32, 33, 5000)) here.client.deliver(ByteArray(size))
        hub.announce()
        here.send(there, Memory(bytes(10), "a"))
        here.ends("done")
    }
}
