package com.clipcascade.files

import com.clipcascade.held.HeldFiles
import com.clipcascade.held.HeldRequest
import com.clipcascade.held.HeldRequests
import java.io.File
import java.io.FileInputStream
import java.io.IOException
import java.io.InputStream
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpRequest.BodyPublishers
import java.net.http.HttpResponse.BodyHandlers
import java.net.http.WebSocket
import java.nio.ByteBuffer
import java.time.Duration
import java.util.Base64
import java.util.UUID
import java.util.concurrent.CompletableFuture
import java.util.concurrent.CompletionStage
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import kotlin.system.exitProcess
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

// The phone's own code for sending files, on this machine. Only what needs Android is replaced: the connection to
// the server (AndroidFileSharing.kt), requests to it (AndroidHeldRequests.kt), the folders (AndroidFolders.kt) and the
// disk (AndroidStorage.kt). Started by phone_program.py, which writes one command as JSON into each line and reads one line as the answer.

private class Disk(private val directory: File) : Storage {
    private val tops = HashMap<String, File>()
    override val folder: String = directory.path
    override fun freeBytes() = directory.usableSpace
    override fun folderOf(top: String): String = tops.getValue(top).path

    private fun <T> saving(action: () -> T): T = try { action() } catch (error: Exception) { throw Failure(Outcome.NOT_SAVED, error) }

    private fun free(parent: File, name: String, take: (File) -> Boolean): File {
        var number = 0
        while (true) File(parent, if (number == 0) name else FileNames.numbered(name, number)).let { if (take(it)) return it else number++ }
    }

    override fun reserve(folders: List<String>) = saving { folders.forEach { top -> tops[top] = free(directory, top, File::mkdir) } }

    override fun removeEmptyFolders() = tops.values.forEach { top -> top.walkBottomUp().filter(File::isDirectory).forEach { it.delete() } }

    override fun create(path: String): Part = saving {
        val part = File(directory, ".clipcascade-${UUID.randomUUID()}.part")
        val output = part.outputStream()
        object : Part {
            override fun write(bytes: ByteArray, offset: Int, length: Int) = saving { output.write(bytes, offset, length) }
            override fun keep() = saving {
                output.close()
                val parent = if (FilePaths.isInFolder(path)) File(tops.getValue(FilePaths.top(path)), path.substringAfter('/')).parentFile else directory
                parent.mkdirs()
                check(part.renameTo(free(parent, path.substringAfterLast('/')) { !it.exists() }))
            }
            override fun discard() {
                output.close()
                part.delete()
            }
        }
    }
}

private class Picked(private val file: File, override val name: String) : Source {
    override val size = file.length()
    override fun open() = FileInputStream(file)
    override fun version() = file.lastModified().takeIf { it > 0 }?.toString()
}

/** What stays on the phone when the app ends. */
private class Kept {
    @Volatile var taken = ""
    @Volatile var mayReceive = true
}

private class Phone(private val options: JsonObject, private val kept: Kept) : FileEngine.Host {
    private val client = HttpClient.newBuilder().proxy(HttpClient.Builder.NO_PROXY).version(HttpClient.Version.HTTP_1_1).build()
    private val line = Executors.newSingleThreadScheduledExecutor()
    private val server = options.text("server")!!
    private val shared = key("key")
    private val accountKey = key("accountKey")
    private val addresses = (options["addresses"] as JsonArray).map { (it as JsonPrimitive).content }
    private val engine = FileEngine(this, shared, network = Network(addresses = { addresses }), accountKey = accountKey)
    private val held = HeldFiles(HeldHost(), accountKey ?: shared, { Requests() })
    private var connection: Connection? = null
    private var hasNetwork = true

    private fun key(name: String) = options.text(name)?.let { Base64.getDecoder().decode(it) }

    override fun mayReceive() = kept.mayReceive
    override fun lookAtHeld() = held.look()
    override fun storage() = Disk(File(options.text("folder")!!))
    override fun changed(state: JsonObject) = Unit
    override fun busy(on: Boolean) = Unit

    private inner class HeldHost : HeldFiles.Host {
        override fun receivesIn() = if (mayReceive()) 0L else null
        override fun storage() = this@Phone.storage()
        override fun deviceName() = options.text("name")!!
        override var taken: String by kept::taken
        override fun changed() = Unit
        override fun busy(on: Boolean) = Unit
    }

    private fun request(path: String) = HttpRequest.newBuilder(URI(server + path)).header("Cookie", options.text("cookie"))

    private inner class Requests : HeldRequests {
        @Volatile private var end: () -> Unit = {}

        override fun <T> ask(request: HeldRequest, read: (Int, InputStream) -> T): T {
            val body = request.body?.let { parts ->
                if (parts.isEmpty()) BodyPublishers.noBody()
                else BodyPublishers.fromPublisher(BodyPublishers.ofByteArrays(parts), parts.sumOf { it.size.toLong() })
            } ?: BodyPublishers.noBody()
            val asked = request(request.path).method(request.method, body).timeout(Duration.ofSeconds(130))
            if (request.body != null) asked.header("Content-Type", if (request.isContent) "application/octet-stream" else "application/json")
            request.token?.let { asked.header("X-CSRF-TOKEN", it) }
            val answer = client.sendAsync(asked.build(), BodyHandlers.ofInputStream())
            end = { answer.cancel(true) }
            val response = try { answer.get() } catch (error: Exception) { throw IOException(error) }
            return response.body().use { content ->
                end = content::close
                read(response.statusCode(), content)
            }
        }

        override fun cancel() = end()
    }

    private fun say(what: String) = System.err.println("PHONE ${java.time.Instant.now()} $what")

    private fun guarded(what: String, run: () -> Unit) = Runnable {
        try { run() } catch (error: Throwable) { say("$what threw"); error.printStackTrace() }
    }

    fun connect() {
        line.execute(guarded("connect") {
            say("connect: ${connection == null} $hasNetwork")
            if (connection == null && hasNetwork) connection = Connection().also { it.open() }
        })
    }

    /** What AndroidFileSharing does when Android says that the network is gone or that there is one. */
    fun network(isThere: Boolean) = line.submit {
        hasNetwork = isThere
        engine.networkChanged()
        held.networkChanged()
        if (!engine.holdsServer()) connection?.let { it.forget(); it.drop() }
        if (isThere) connect()
    }.get()

    private inner class Connection : WebSocket.Listener, Signal {
        private var socket: WebSocket? = null
        private var last: CompletableFuture<*> = CompletableFuture.completedFuture(null)
        private val queued = AtomicLong()
        private val text = StringBuilder()
        private var frame = ByteArray(0)
        @Volatile var lastFrame = ""
        private lateinit var offer: JsonObject

        fun open() {
            try {
                val answer = client.send(request("/file-sharing").timeout(Duration.ofSeconds(20)).build(), BodyHandlers.ofString())
                say("asked: ${answer.statusCode()} ${answer.body().take(300)}")
                if (answer.statusCode() == 302) { // The sign-in page.
                    System.err.println("The server asks the phone to sign in")
                    engine.signedOut()
                    held.signedOut()
                    return ended() // The app asks again too, only later.
                }
                offer = parseObject(answer.body())
            } catch (error: Exception) {
                say("asked: $error")
                return ended()
            }
            client.newWebSocketBuilder().header("Cookie", options.text("cookie"))
                .buildAsync(URI(server.replaceFirst("http", "ws") + "/filesharing"), this)
                .whenComplete { _, error -> say("opened: $error"); if (error != null) ended() }
        }

        override fun onOpen(webSocket: WebSocket) {
            socket = webSocket
            line.execute(guarded("open") {
                if (connection === this) {
                    engine.connected(this, options.text("name")!!, offer.number("relayLimitBytes")!!)
                    held.connected((offer["held"] as? JsonObject)?.number("accountBytes"))
                }
                say("said hello: ${connection === this}")
            })
            webSocket.request(1)
        }

        @Synchronized private fun queue(size: Int, send: (WebSocket) -> CompletableFuture<*>): Boolean {
            val socket = socket ?: return false
            // OkHttp does the same.
            if (socket.isOutputClosed || queued.get() + size > 16 * 1024 * 1024) return false
            queued.addAndGet(size.toLong())
            last = last.handle { _, _ -> }.thenCompose { send(socket) }.whenComplete { _, error ->
                queued.addAndGet(-size.toLong())
                if (error != null) ended()
            }
            return true
        }

        override fun send(text: String) = queue(text.length) { it.sendText(text, true) }
        override fun send(frame: ByteArray) = queue(frame.size) { it.sendBinary(ByteBuffer.wrap(frame), true) }
        override fun waiting() = queued.get()

        override fun onText(webSocket: WebSocket, data: CharSequence, isLast: Boolean): CompletionStage<*>? {
            text.append(data)
            if (isLast) {
                if (text.length < 2000 && !text.contains("PIECE")) say("got ${text.take(200)}")
                engine.received(this, text.toString())
                text.setLength(0)
            }
            webSocket.request(1)
            return null
        }

        override fun onBinary(webSocket: WebSocket, data: ByteBuffer, isLast: Boolean): CompletionStage<*>? {
            frame += ByteArray(data.remaining()).also(data::get)
            lastFrame = "${java.time.Instant.now()} ${frame.size} $isLast"
            if (isLast) {
                engine.received(this, frame)
                frame = ByteArray(0)
            }
            lastFrame += " done"
            webSocket.request(1)
            return null
        }

        override fun onClose(webSocket: WebSocket, code: Int, reason: String): CompletionStage<*>? = null.also { ended() }
        override fun onError(webSocket: WebSocket, error: Throwable) = ended()

        private fun ended() = line.execute(guarded("ended") {
            say("ended: ${connection === this}")
            if (connection === this) {
                forget()
                line.schedule(::connect, 1, TimeUnit.SECONDS)
            }
        })

        fun forget() {
            connection = null
            engine.disconnected(this)
            held.disconnected()
        }

        fun drop() = socket?.abort()
    }

    /** What AndroidFileSharing shows. */
    fun state(): JsonObject {
        val state = engine.state()
        return JsonObject(state + mapOf("held" to held.state(), "transfers" to JsonArray(state["transfers"] as JsonArray + held.transfers())))
    }

    private fun idOf(name: String, devices: Any?) = (devices as JsonArray).map { it as JsonObject }.first { it.text("name") == name }.text("id")!!

    /** Files, or one folder. [isOff]: to a device for which the server keeps them. */
    fun send(to: String, files: List<File>, isOff: Boolean) {
        val device = if (isOff) idOf(to, (held.state() as JsonObject)["devices"]) else idOf(to, engine.state()["devices"])
        val file = files.first()
        if (file.isFile) {
            val picked = files.map { Picked(it, FileNames.outgoing(it.name)) }
            return if (isOff) held.send(device, picked) else engine.send(device, picked)
        }
        val content = FolderCount { folder ->
            File(folder).listFiles()!!.map { FolderEntry(it.path, it.name, it.isDirectory, it.length()) }
        }.of(file.path, file.name)
        val picked = content.files.map { Picked(File(it.id), it.path) }
        if (isOff) held.send(device, picked, content.name) else engine.sendFolders(device, content.name, 1, picked)
    }

    fun lastFrame() = connection?.lastFrame

    fun look() = held.look()

    fun cancel(id: String) {
        engine.cancel(id)
        held.cancel(id)
    }

    /** What AndroidFileSharing does when sync stops. */
    fun stop() {
        line.shutdownNow()
        line.awaitTermination(3, TimeUnit.SECONDS)
        held.close()
        engine.close()
        connection?.drop()
    }
}

fun main() {
    val options = parseObject(readln())
    val kept = Kept()
    var phone = Phone(options, kept)
    phone.connect()
    while (true) {
        val command = parseObject(readlnOrNull() ?: exitProcess(0))
        val answer = try {
            when (command.text("do")) {
                "state" -> phone.state()
                "send" -> {
                    val files = (command["paths"] as JsonArray).map { File((it as JsonPrimitive).content) }
                    phone.send(command.text("to")!!, files, command.text("where") == "off").let { JsonPrimitive(true) }
                }
                "look" -> phone.look().let { JsonPrimitive(true) }
                "cancel" -> phone.cancel(command.text("id")!!).let { JsonPrimitive(true) }
                "receive" -> JsonPrimitive(true).also {
                    kept.mayReceive = command.text("is") == "on"
                    phone.look()
                }
                "off" -> phone.stop().let { JsonPrimitive(true) }
                "on" -> JsonPrimitive(true).also { phone = Phone(options, kept).also { it.connect() } }
                "network" -> phone.network(command.text("is") == "there").let { JsonPrimitive(true) }
                "threads" -> JsonPrimitive("LAST ${phone.lastFrame()}\n" + Thread.getAllStackTraces().entries
                    .joinToString("\n") { "${it.key.name} ${it.key.state}\n  ${it.value.take(30).joinToString("\n  ")}" })
                else -> error("unknown command")
            }
        } catch (error: Exception) {
            JsonObject(mapOf("error" to JsonPrimitive(error.stackTraceToString())))
        }
        println(answer)
    }
}
