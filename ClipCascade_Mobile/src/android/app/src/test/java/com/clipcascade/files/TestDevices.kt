package com.clipcascade.files

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.nio.ByteBuffer
import java.util.Collections
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.random.Random
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail

/** Devices in this process: they meet over TCP on this computer and over a server in memory. */
abstract class TestDevices {
    protected val key = ByteArray(32) { it.toByte() }
    internal val quick = Limits(
        answer = 1_500, direct = 700, listen = 1_500, proof = 300, idle = 1_500, pause = 50, tick = 50, back = 1_000, warn = 1_000,
        ask = 100, wait = 6_000, notice = 0,
    )
    internal val hub = Hub()
    private val phones = ArrayList<Phone>()

    @After fun closeAll() = phones.forEach { it.engine.close() }

    /** The server: passes messages and frames on, like the real one, and lets a test change them. */
    internal class Hub {
        var limit = -1L

        /** Whether it passes on what the apps can do. An older one does not. */
        var words = false

        /** Last changes to a message that is not encrypted. */
        var changeBody: (JsonObject) -> JsonObject = { it }
        val clients = Collections.synchronizedList(ArrayList<Client>())
        val messages = Collections.synchronizedList(ArrayList<String>())
        var changeFrame: (Int, ByteArray) -> List<ByteArray> = { _, frame -> listOf(frame) }
        var dropMessage: (JsonObject) -> Boolean = { false }
        private val frames = java.util.concurrent.atomic.AtomicInteger()

        inner class Client(val receiver: FileEngine) : Signal {
            val id: String = UUID.randomUUID().toString()
            var name = ""
            var features = ""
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
                        features = frame.text("features").orEmpty()
                        deliver("""{"type":"WELCOME","id":"$id"}""")
                        clients.add(this)
                        announce()
                    }
                    "MESSAGE" -> {
                        if (dropMessage(frame)) return true
                        val target = clients.find { it.id == frame.text("to") }
                        if (target == null) deliver("""{"type":"GONE","id":"${frame.text("to")}"}""")
                        else target.deliver(buildJsonObject {
                            put("type", "MESSAGE"); put("from", id); put("body", changeBody(frame["body"] as JsonObject))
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
                    clients.forEach { add(buildJsonObject { put("id", it.id); put("name", it.name); put("kind", "android"); if (words) put("features", it.features) }) }
                })
            }.toString()
            clients.forEach { it.deliver(all) }
        }
    }

    internal class Memory(val content: ByteArray, override val name: String, override val size: Long = content.size.toLong()) : Source {
        @Volatile var released = false
        override fun open(): InputStream = object : ByteArrayInputStream(content) {
            // Small pieces, as some apps deliver them.
            override fun read(target: ByteArray, offset: Int, length: Int) = super.read(target, offset, minOf(length, 10_000))
        }
        override fun release() { released = true }
    }

    internal inner class Phone(
        private val name: String, key: ByteArray?, limits: Limits = quick, direct: Boolean = true, connects: Boolean = direct,
        val receives: Boolean = true, val free: Long? = null,
    ) : FileEngine.Host {
        val saved = Collections.synchronizedMap(LinkedHashMap<String, ByteArray>())
        val parts = Collections.synchronizedSet(HashSet<Any>())
        @Volatile var state = JsonObject(emptyMap())
        @Volatile var busy = false
        @Volatile var writing: (Int) -> Unit = {}
        @Volatile var keeping: (String) -> Unit = {}

        /** Whether it can be reached and reach others without the server. */
        @Volatile var direct = direct
        @Volatile var connects = connects
        val network = Network({ if (this.direct) listOf("127.0.0.1") else emptyList() }, { this.connects })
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
        /** The network is gone, and the phone notices at once. */
        fun loseNetwork() {
            client.leave()
            engine.networkChanged()
        }

        override fun storage() = object : Storage {
            init { problem?.let { throw it } }
            private val tops = HashMap<String, String>()
            override val folder = "folder"
            override fun freeBytes() = free
            override fun folderOf(top: String) = "folder/${tops[top]}"
            override fun reserve(folders: List<String>) = folders.forEach { top ->
                var free = top
                var number = 0
                while (saved.keys.any { it.startsWith("$free/") }) free = FileNames.numbered(top, ++number)
                tops[top] = free
            }
            override fun create(path: String): Part = object : Part {
                val name = if (FilePaths.isInFolder(path)) tops.getValue(FilePaths.top(path)) + path.substring(path.indexOf('/')) else path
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
                    keeping(free)
                }
                override fun discard() { parts.remove(this) }
            }
        }

        fun transfers() = (engine.state()["transfers"] as JsonArray).map { it as JsonObject }
        fun phases() = transfers().map { it.text("phase") }
        fun outcomes() = transfers().map { it.text("outcome") }
        fun others() = (engine.state()["devices"] as JsonArray).map { (it as JsonObject).text("name") }
        fun send(to: Phone, vararg files: Source) {
            until("${to.client.id} is known") { others().isNotEmpty() }
            engine.send(to.client.id, files.toList())
        }
    }

    protected fun until(what: String, seconds: Int = 20, condition: () -> Boolean) {
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds.toLong())
        while (!condition()) {
            if (System.nanoTime() > end) fail("Never happened: $what\n" + phones.joinToString("\n") { it.engine.state().toString() })
            Thread.sleep(10)
        }
    }

    internal fun Phone.ends(outcome: String, index: Int = 0) {
        until("$outcome of transfer $index") { outcomes().getOrNull(index) != null }
        assertEquals("transfer $index of ${phones.map { it.engine.state() }}", outcome, outcomes()[index])
        until("everything is closed") { !busy && parts.isEmpty() }
    }

    protected fun bytes(size: Int, seed: Int = size) = Random(seed).nextBytes(size)
}
