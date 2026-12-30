package com.clipcascade.files

import java.io.File
import java.io.FileInputStream
import java.net.URI
import java.net.http.HttpClient
import java.net.http.WebSocket
import java.nio.ByteBuffer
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
// the server (AndroidFileSharing.kt), the folders (AndroidFolders.kt) and the disk (AndroidStorage.kt).
// Started by phone_check.py, which writes one command as JSON into each line and reads one line as the answer.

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

private class Phone(private val options: JsonObject) : FileEngine.Host {
    private val client = HttpClient.newBuilder().proxy(HttpClient.Builder.NO_PROXY).build()
    private val line = Executors.newSingleThreadScheduledExecutor()
    private val shared = options.text("key")?.let { Base64.getDecoder().decode(it) }
    private val addresses = (options["addresses"] as JsonArray).map { (it as JsonPrimitive).content }
    val engine = FileEngine(this, shared, network = Network(addresses = { addresses }))
    private var connection: Connection? = null
    private var hasNetwork = true

    override fun mayReceive() = true
    override fun storage() = Disk(File(options.text("folder")!!))
    override fun changed(state: JsonObject) = Unit
    override fun busy(on: Boolean) = Unit

    fun connect() {
        line.execute {
            if (connection == null && hasNetwork) connection = Connection().also { it.open() }
        }
    }

    /** What AndroidFileSharing does when Android says that the network is gone or that there is one. */
    fun network(isThere: Boolean) = line.submit {
        hasNetwork = isThere
        engine.networkChanged()
        if (!engine.holdsServer()) connection?.let { it.forget(); it.drop() }
        if (isThere) connect()
    }.get()

    private inner class Connection : WebSocket.Listener, Signal {
        private var socket: WebSocket? = null
        private var last: CompletableFuture<*> = CompletableFuture.completedFuture(null)
        private val queued = AtomicLong()
        private val text = StringBuilder()
        private var frame = ByteArray(0)

        fun open() {
            client.newWebSocketBuilder().header("Cookie", options.text("cookie"))
                .buildAsync(URI(options.text("server")!!.replaceFirst("http", "ws") + "/filesharing"), this)
                .whenComplete { _, error -> if (error != null) ended() }
        }

        override fun onOpen(webSocket: WebSocket) {
            socket = webSocket
            line.execute { if (connection === this) engine.connected(this, options.text("name")!!, options.number("limit")!!) }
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
        }

        fun drop() = socket?.abort()
    }

    fun send(to: String, file: File) {
        val device = (engine.state()["devices"] as JsonArray).map { it as JsonObject }.first { it.text("name") == to }.text("id")!!
        if (file.isFile) return engine.send(device, listOf(Picked(file, FileNames.outgoing(file.name))))
        val content = FolderCount { folder ->
            File(folder).listFiles()!!.map { FolderEntry(it.path, it.name, it.isDirectory, it.length()) }
        }.of(file.path, file.name)
        engine.sendFolders(device, content.name, 1, content.files.map { Picked(File(it.id), it.path) })
    }
}

fun main() {
    val options = parseObject(readln())
    val phone = Phone(options)
    phone.connect()
    while (true) {
        val command = parseObject(readlnOrNull() ?: exitProcess(0))
        val answer = try {
            when (command.text("do")) {
                "state" -> phone.engine.state()
                "send" -> phone.send(command.text("to")!!, File(command.text("path")!!)).let { JsonPrimitive(true) }
                "cancel" -> phone.engine.cancel(command.text("id")!!).let { JsonPrimitive(true) }
                "network" -> phone.network(command.text("is") == "there").let { JsonPrimitive(true) }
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
