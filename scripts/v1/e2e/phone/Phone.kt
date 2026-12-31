package com.clipcascade.files

import com.clipcascade.held.HeldFiles
import com.clipcascade.held.HeldLinks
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
private class Kept(options: JsonObject) : HeldLinks.Vault {
    @Volatile var taken = ""
    @Volatile var mayReceive = true
    private var links: String? = null

    override val server = options.text("server")!!
    override val user = options.text("user")!!
    override fun read() = links
    override fun write(text: String) { links = text }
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
        override val linkVault = kept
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

    fun connect() {
        line.execute {
            if (connection == null && hasNetwork) connection = Connection().also { it.open() }
        }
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
        private lateinit var offer: JsonObject

        fun open() {
            try {
                val answer = client.send(request("/file-sharing").timeout(Duration.ofSeconds(20)).build(), BodyHandlers.ofString())
                if (answer.statusCode() == 302) { // The sign-in page.
                    engine.signedOut()
                    held.signedOut()
                    return
                }
                offer = parseObject(answer.body())
            } catch (_: Exception) {
                return ended()
            }
            client.newWebSocketBuilder().header("Cookie", options.text("cookie"))
                .buildAsync(URI(server.replaceFirst("http", "ws") + "/filesharing"), this)
                .whenComplete { _, error -> if (error != null) ended() }
        }

        override fun onOpen(webSocket: WebSocket) {
            socket = webSocket
            line.execute {
                if (connection === this) {
                    engine.connected(this, options.text("name")!!, offer.number("relayLimitBytes")!!)
                    val room = offer["held"] as? JsonObject
                    held.connected(room?.number("accountBytes"), room?.get("links") == JsonPrimitive(true))
                    ping()
                }
            }
            webSocket.request(1)
        }

        /** Java's own client sometimes says nothing when a connection ends in the middle of a frame. The app's says it. */
        private fun ping() {
            if (connection !== this) return
            if (!queue(0) { it.sendPing(ByteBuffer.allocate(0)) }) return ended()
            line.schedule(::ping, 1, TimeUnit.SECONDS)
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
                engine.received(this, text.toString())
                text.setLength(0)
            }
            webSocket.request(1)
            return null
        }

        override fun onBinary(webSocket: WebSocket, data: ByteBuffer, isLast: Boolean): CompletionStage<*>? {
            frame += ByteArray(data.remaining()).also(data::get)
            if (isLast) {
                engine.received(this, frame)
                frame = ByteArray(0)
            }
            webSocket.request(1)
            return null
        }

        override fun onClose(webSocket: WebSocket, code: Int, reason: String): CompletionStage<*>? = null.also { ended() }
        override fun onError(webSocket: WebSocket, error: Throwable) = ended()

        private fun ended() = line.execute {
            if (connection === this) {
                forget()
                line.schedule(::connect, 1, TimeUnit.SECONDS)
            }
        }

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
        val transfers = JsonArray(state["transfers"] as JsonArray + held.transfers())
        return JsonObject(state + mapOf("held" to held.state(), "links" to held.links(), "transfers" to transfers))
    }

    private fun idOf(name: String, devices: Any?) = (devices as JsonArray).map { it as JsonObject }.first { it.text("name") == name }.text("id")!!

    /** Files, or one folder and its name. */
    private fun pick(files: List<File>): Pair<List<Picked>, String?> {
        val file = files.first()
        if (file.isFile) return files.map { Picked(it, FileNames.outgoing(it.name)) } to null
        val content = FolderCount { folder ->
            File(folder).listFiles()!!.map { FolderEntry(it.path, it.name, it.isDirectory, it.length()) }
        }.of(file.path, file.name)
        return content.files.map { Picked(File(it.id), it.path) } to content.name
    }

    /** [isOff]: to a device for which the server keeps them. */
    fun send(to: String, files: List<File>, isOff: Boolean) {
        val device = if (isOff) idOf(to, (held.state() as JsonObject)["devices"]) else idOf(to, engine.state()["devices"])
        val (picked, folder) = pick(files)
        when {
            isOff -> held.send(device, picked, folder)
            folder == null -> engine.send(device, picked)
            else -> engine.sendFolders(device, folder, 1, picked)
        }
    }

    fun makeLink(files: List<File>, seconds: Long, downloads: Int): String {
        val (picked, folder) = pick(files)
        return held.makeLink(picked, folder, seconds, downloads)
    }

    /** The id of the link with which others send files here. */
    fun makeInbox(seconds: Long, mostBytes: Long): String {
        val made = CompletableFuture<String>()
        held.makeInbox(seconds, mostBytes) { id, reason ->
            if (id != null) made.complete(id) else made.completeExceptionally(IllegalStateException(reason))
        }
        return made.get(30, TimeUnit.SECONDS)
    }

    fun linkAddress(id: String) = held.linkAddress(id)
    fun removeLink(id: String) = held.removeLink(id)
    fun removeAllLinks() = held.removeAllLinks()
    fun linksSeen() = held.linksSeen()
    fun accept(id: String) = held.accept(id)
    fun decline(id: String) = held.decline(id)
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
    var options = parseObject(readln())
    val kept = Kept(options)
    var phone = Phone(options, kept)
    phone.connect()
    while (true) {
        val command = parseObject(readlnOrNull() ?: exitProcess(0))
        fun files() = (command["paths"] as JsonArray).map { File((it as JsonPrimitive).content) }
        fun id() = command.text("id")!!
        fun done(action: () -> Unit) = JsonPrimitive(true).also { action() }
        val answer = try {
            when (command.text("do")) {
                "state" -> phone.state()
                "send" -> done { phone.send(command.text("to")!!, files(), command.text("where") == "off") }
                "look" -> done { phone.look() }
                "cancel" -> done { phone.cancel(id()) }
                "receive" -> done {
                    kept.mayReceive = command.text("is") == "on"
                    phone.look()
                }
                "link" -> JsonPrimitive(phone.makeLink(files(), command.number("seconds")!!, command.number("downloads")!!.toInt()))
                "inbox" -> JsonPrimitive(phone.makeInbox(command.number("seconds")!!, command.number("bytes")!!))
                "address" -> JsonPrimitive(phone.linkAddress(id()))
                "accept" -> done { phone.accept(id()) }
                "decline" -> done { phone.decline(id()) }
                "delete" -> done { phone.removeLink(id()) }
                "deleteAll" -> done { phone.removeAllLinks() }
                "seen" -> done { phone.linksSeen() }
                "off" -> done { phone.stop() }
                "on" -> done { // With the login in the command, when there is a new one.
                    options = JsonObject(options + (command - "do"))
                    phone = Phone(options, kept).also { it.connect() }
                }
                "network" -> done { phone.network(command.text("is") == "there") }
                "threads" -> JsonPrimitive(Thread.getAllStackTraces().entries.filter { "File" in it.key.name }
                    .joinToString("\n") { "${it.key.name}\n  ${it.value.take(12).joinToString("\n  ")}" })
                else -> error("unknown command")
            }
        } catch (error: Exception) {
            JsonObject(mapOf("error" to JsonPrimitive(error.stackTraceToString())))
        }
        println(answer)
    }
}
