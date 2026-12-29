package com.clipcascade.files

import java.io.BufferedInputStream
import java.io.Closeable
import java.io.DataInputStream
import java.io.EOFException
import java.io.IOException
import java.io.InputStream
import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.nio.ByteBuffer
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.Executor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.Semaphore
import java.util.concurrent.TimeUnit

/** Where this device can be reached and where it may connect to. Tests replace both. */
internal class Network(
    val addresses: () -> List<String> = { ownAddresses() },
    val isNearby: (InetAddress) -> Boolean = { isPrivateAddress(it) },
) {
    companion object {
        private const val MAX_ADDRESSES = 8
        private val ipv4 = Regex("(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})")
        private val ipv6 = Regex("[0-9a-fA-F:.]*:[0-9a-fA-F:.]*")

        /** Never asks a name server: only written-out addresses count. */
        fun parse(address: String): InetAddress? {
            val parts = ipv4.matchEntire(address)?.groupValues?.drop(1)?.map(String::toInt)
            return when {
                parts != null -> if (parts.all { it <= 255 }) InetAddress.getByAddress(parts.map(Int::toByte).toByteArray()) else null
                ipv6.matches(address) -> try { InetAddress.getByName(address) } catch (_: IOException) { null }
                else -> null
            }
        }

        fun isPrivateAddress(address: InetAddress): Boolean {
            val bytes = address.address.map { it.toInt() and 0xff }
            return when (address) {
                is Inet4Address -> address.isSiteLocalAddress || address.isLinkLocalAddress ||
                    (bytes[0] == 100 && bytes[1] in 64..127)
                is Inet6Address -> address.isLinkLocalAddress || bytes[0] in 0xfc..0xfd
                else -> false
            }
        }

        /** Only those the other device may use. IPv6 link-local ones mean nothing on another device. */
        private fun ownAddresses(): List<String> = try {
            NetworkInterface.getNetworkInterfaces().asSequence()
                .filter { it.isUp && !it.isLoopback }
                .flatMap { it.inetAddresses.asSequence() }
                .filter { isPrivateAddress(it) && !(it is Inet6Address && it.isLinkLocalAddress) }
                .sortedBy { it is Inet6Address }
                .mapNotNull { it.hostAddress?.substringBefore('%') }
                .distinct().take(MAX_ADDRESSES).toList()
        } catch (_: IOException) {
            emptyList()
        }
    }
}

/** Carries sealed records to the other device and back. */
internal interface Carrier : Closeable {
    val way: String

    /** Data that may be under way before the other device confirms it. */
    val window: Long

    fun send(record: ByteArray)

    /** Waits for the next record. Throws when the connection is gone. */
    fun receive(): ByteArray

    /** Bytes that still wait on this device. */
    fun waiting(): Long = 0
}

internal class TcpCarrier(private val socket: Socket) : Carrier {
    override val way = "tcp"
    override val window = 4L * 1024 * 1024
    private val input = DataInputStream(BufferedInputStream(socket.getInputStream(), 64 * 1024))
    private val output = socket.getOutputStream()

    override fun send(record: ByteArray) {
        output.write(ByteBuffer.allocate(4 + record.size).putInt(record.size).put(record).array())
    }

    override fun receive(): ByteArray {
        val length = input.readInt()
        if (length !in 1 + TAG_LENGTH..1 + CHUNK + TAG_LENGTH) throw Failure(Outcome.DAMAGED)
        return ByteArray(length).also(input::readFully)
    }

    fun uses(other: Socket) = socket === other

    override fun close() = socket.close()
}

/** Through the server. Each binary message is one record behind two ids. */
internal class RelayCarrier(private val signal: Signal, private val peer: UUID, private val transfer: UUID) : Carrier {
    override val way = "relay"

    // Less than allowed: what waits in the WebSocket delays its answers to the server.
    override val window = 2L * 1024 * 1024
    private val arrived = LinkedBlockingQueue<ByteArray>()
    private var buffered = 0
    @Volatile private var closed = false

    override fun send(record: ByteArray) {
        val frame = ByteBuffer.allocate(HEADER + record.size).put(peer.bytes()).put(transfer.bytes()).put(record).array()
        if (closed || !signal.send(frame)) throw IOException("The server connection is closed")
    }

    override fun receive(): ByteArray {
        val record = arrived.take()
        if (record === END) {
            arrived.put(END)
            throw EOFException("The server connection is closed")
        }
        synchronized(this) { buffered -= record.size }
        return record
    }

    override fun waiting() = signal.waiting()

    /** Called for each frame from the server. A device that does not wait for progress is cut off. */
    fun deliver(record: ByteArray) {
        if (closed || record.size !in 1 + TAG_LENGTH..1 + CHUNK + TAG_LENGTH) return close()
        synchronized(this) { buffered += record.size }
        if (buffered > MAX_BUFFER) close() else arrived.put(record)
    }

    override fun close() {
        closed = true
        arrived.put(END)
    }

    companion object {
        const val HEADER = 32
        private const val MAX_BUFFER = 8 * 1024 * 1024
        private val END = ByteArray(0)
    }
}

/**
 * Lets two devices find each other: listens, connects to every address, and
 * passes on only connections whose other end knows the secret of the transfer.
 */
internal class Meeting(
    private val role: Int, private val transfer: UUID, private val secret: ByteArray,
    private val limits: Limits, private val network: Network, private val workers: Executor,
    private val onProven: (TcpCarrier) -> Unit,
) : Closeable {
    private val server: ServerSocket? = try { ServerSocket(0) } catch (_: IOException) { null }
    private val sockets = HashSet<Socket>()
    private var closed = false
    val port = server?.localPort ?: 0

    init {
        if (server != null) run { listen(server) }
    }

    private fun listen(server: ServerSocket) {
        val places = Semaphore(MAX_STRANGERS)
        while (true) {
            val socket = try { server.accept() } catch (_: IOException) { return }
            if (!places.tryAcquire()) {
                socket.close()
                continue
            }
            attempt(socket) {
                try { answer(socket) } finally { places.release() }
            }
        }
    }

    fun connect(addresses: List<String>, port: Int) {
        if (port < 1024) return
        for (address in addresses.mapNotNull(Network::parse).filter(network.isNearby).distinct()) {
            val socket = Socket()
            attempt(socket) {
                socket.connect(InetSocketAddress(address, port), limits.direct.toInt())
                introduce(socket)
            }
        }
    }

    /** Runs beside the others; whatever goes wrong ends this one connection only. */
    private fun attempt(socket: Socket, prove: () -> Unit) {
        synchronized(this) {
            if (closed) return socket.close()
            sockets.add(socket)
        }
        run {
            try {
                prove()
                socket.soTimeout = 0
                socket.tcpNoDelay = true
                val carrier = TcpCarrier(socket)
                if (synchronized(this) { !closed }) onProven(carrier)
            } catch (_: IOException) {
                synchronized(this) { sockets.remove(socket) }
                socket.close()
            }
        }
    }

    private fun run(task: () -> Unit) = try {
        workers.execute(task)
    } catch (_: RejectedExecutionException) {
        close() // the engine has just been closed
    }

    private fun introduce(socket: Socket) {
        socket.getOutputStream().write(
            MAGIC + transfer.bytes() + byteArrayOf(role.toByte()) + FileCrypto.connectProof(secret, transfer, role)
        )
        check(read(socket, PROOF_LENGTH), FileCrypto.acceptProof(secret, transfer, role))
    }

    private fun answer(socket: Socket) {
        val other = if (role == FileCrypto.SENDER) FileCrypto.RECEIVER else FileCrypto.SENDER
        val expected = MAGIC + transfer.bytes() + byteArrayOf(other.toByte()) + FileCrypto.connectProof(secret, transfer, other)
        check(read(socket, expected.size), expected)
        socket.getOutputStream().write(FileCrypto.acceptProof(secret, transfer, other))
    }

    private fun check(found: ByteArray, expected: ByteArray) {
        if (!MessageDigest.isEqual(found, expected)) throw IOException("Not the other device")
    }

    /** One deadline for all of it, however slowly the bytes come. */
    private fun read(socket: Socket, count: Int): ByteArray {
        val deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(limits.proof)
        val input: InputStream = socket.getInputStream()
        val bytes = ByteArray(count)
        var done = 0
        while (done < count) {
            val left = TimeUnit.NANOSECONDS.toMillis(deadline - System.nanoTime())
            if (left <= 0) throw SocketTimeoutException("No proof in time")
            socket.soTimeout = left.toInt()
            val read = input.read(bytes, done, count - done)
            if (read < 0) throw EOFException()
            done += read
        }
        return bytes
    }

    /** Connections that are already made stay. */
    fun stopListening() {
        server?.close()
    }

    /** Ends everything but the chosen connection. */
    fun choose(carrier: TcpCarrier?) {
        val others = synchronized(this) {
            closed = true
            sockets.filterNot { carrier?.uses(it) == true }.also { sockets.clear() }
        }
        stopListening()
        others.forEach { runCatching { it.close() } }
    }

    override fun close() = choose(null)

    private companion object {
        val MAGIC = "CCFS1".toByteArray()
        const val PROOF_LENGTH = 32
        const val MAX_STRANGERS = 16
    }
}
