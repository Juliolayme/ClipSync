package com.clipcascade.find

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import java.io.IOException
import java.net.DatagramPacket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.nio.ByteBuffer
import java.nio.channels.DatagramChannel
import java.nio.channels.Selector
import java.nio.channels.SelectionKey
import java.util.Base64
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** One of the phone's own addresses at home, with the size of its network. */
internal data class HomeNetwork(val address: Inet4Address, val prefix: Int) {
    private fun bits(of: InetAddress) = ByteBuffer.wrap(of.address).int
    private val mask get() = -1 shl 32 - prefix

    operator fun contains(other: InetAddress) = other is Inet4Address && (bits(address) xor bits(other)) and mask == 0

    val broadcast: InetAddress
        get() = InetAddress.getByAddress(ByteBuffer.allocate(4).putInt(bits(address) or mask.inv()).array())

    companion object {
        private const val MAX_NETWORKS = 8

        fun isHome(address: InetAddress) = address is Inet4Address && address.isSiteLocalAddress

        /** Without those of mobile data and VPNs, whose names the caller knows. Nobody at home hears a question there. */
        fun current(without: Set<String> = emptySet()): List<HomeNetwork> = try {
            NetworkInterface.getNetworkInterfaces().asSequence()
                .filter { it.isUp && !it.isLoopback && !it.isPointToPoint && it.name !in without }
                .flatMap { it.interfaceAddresses.asSequence() }
                .mapNotNull { own -> (own.address as? Inet4Address)?.let { HomeNetwork(it, own.networkPrefixLength.toInt()) } }
                .filter { isHome(it.address) && it.prefix in 8..30 }
                .distinct().take(MAX_NETWORKS).toList()
        } catch (_: IOException) {
            emptyList()
        } catch (_: NullPointerException) {
            emptyList() // Some phones, while a network goes away.
        }
    }
}

internal data class FoundServer(val name: String, val id: String, val url: String)

/** Looks for servers in the networks the phone is in, see docs/v1/GROUP3.md, "The question". Tests replace what is outside. */
internal class ServerSearch(
    private val networks: () -> List<HomeNetwork>,
    private val port: Int = PORT,
    private val everybody: InetAddress = InetAddress.getByAddress(byteArrayOf(-1, -1, -1, -1)),
    private val listenMs: Long = 2000,
    private val isHome: (InetAddress) -> Boolean = HomeNetwork::isHome,
) {
    /** Tells every new answer as it comes, for about two seconds. Never throws: finding nothing is normal. */
    fun look(found: (FoundServer) -> Unit) {
        val nonce = newNonce()
        val question = question(nonce)
        val seen = HashSet<FoundServer>()
        val lines = HashMap<HomeNetwork, DatagramChannel>()
        try {
            Selector.open().use { selector ->
                try {
                    for (network in networks()) {
                        try {
                            val line = DatagramChannel.open()
                            lines[network] = line
                            line.socket().broadcast = true
                            // So that the question leaves through this network, and the answers come back here.
                            line.socket().bind(InetSocketAddress(network.address, 0))
                            line.configureBlocking(false)
                            line.register(selector, SelectionKey.OP_READ, network)
                        } catch (_: IOException) {
                            lines.remove(network)?.close()
                        }
                    }
                    if (lines.isNotEmpty()) listen(selector, lines, question, nonce, seen, found)
                } finally {
                    lines.values.forEach { it.close() }
                }
            }
        } catch (_: IOException) {
            // No network, or Android does not allow it.
        } catch (_: SecurityException) {
        }
    }

    private fun listen(
        selector: Selector, lines: Map<HomeNetwork, DatagramChannel>, question: ByteArray, nonce: String,
        seen: MutableSet<FoundServer>, found: (FoundServer) -> Unit,
    ) {
        val started = System.nanoTime()
        val waves = ASK_AT.map { it * listenMs / 2000 }.toMutableList()
        while (true) {
            val now = (System.nanoTime() - started) / 1_000_000
            if (now >= listenMs) return
            if (waves.isNotEmpty() && now >= waves[0]) {
                waves.removeAt(0)
                for ((network, line) in lines) for (target in listOf(network.broadcast, everybody)) {
                    try {
                        line.send(ByteBuffer.wrap(question), InetSocketAddress(target, port))
                    } catch (_: IOException) {
                        // This network does not take it, or has just gone.
                    }
                }
            }
            selector.select(maxOf(1, minOf(waves.firstOrNull() ?: listenMs, listenMs) - now))
            for (key in selector.selectedKeys()) {
                val buffer = ByteBuffer.allocate(MAX_ANSWER + 1)
                val sender = try {
                    (key.channel() as DatagramChannel).receive(buffer) as? InetSocketAddress
                } catch (_: IOException) {
                    null
                }
                val address = sender?.address ?: continue
                if (buffer.position() > MAX_ANSWER || !isHome(address) || address !in key.attachment() as HomeNetwork) continue
                val answer = readAnswer(String(buffer.array(), 0, buffer.position(), Charsets.UTF_8), nonce) ?: continue
                val server = FoundServer(answer.name, answer.id,
                    "${if (answer.https) "https" else "http"}://${address.hostAddress}:${answer.port}")
                if (!seen.add(server)) continue
                found(server)
                if (seen.size >= MAX_ANSWERS) return
            }
            selector.selectedKeys().clear()
        }
    }

    internal data class Answer(val name: String, val id: String, val port: Int, val https: Boolean)

    companion object {
        const val PORT = 8765
        const val MAX_ANSWERS = 32
        private const val MAX_ANSWER = 1024
        private const val MAX_NAME = 40
        private const val QUESTION_LENGTH = 256
        private val ASK_AT = listOf(0L, 500L, 1200L)
        private val ID = Regex("[A-Za-z0-9_-]{43}")

        // A name is somebody's own word. These could hide a part of it or turn it around.
        private val NOT_SHOWN = Regex("[\\x{0}-\\x{1f}\\x{7f}-\\x{9f}\\x{200b}-\\x{200f}\\x{2028}-\\x{202e}\\x{2060}-\\x{2069}\\x{feff}]")

        fun newNonce(): String = Base64.getUrlEncoder().withoutPadding().encodeToString(FileCrypto.randomBytes(16))

        fun question(nonce: String): ByteArray {
            val start = "{\"q\":\"clipcascade\",\"v\":1,\"n\":\"$nonce\",\"pad\":\""
            return start.padEnd(QUESTION_LENGTH - 2, '.').plus("\"}").toByteArray()
        }

        /** Null for anything that is no answer to this question. */
        fun readAnswer(text: String, nonce: String): Answer? {
            val said = try {
                parseObject(text)
            } catch (_: IllegalArgumentException) {
                return null
            }
            if (said.text("a") != "clipcascade" || said.text("n") != nonce || said.bare("v") != "1") return null
            val name = said.text("name") ?: return null
            val id = said.text("id")?.takeIf(ID::matches) ?: return null
            val port = said.bare("port")?.toIntOrNull()?.takeIf { it in 1..65535 } ?: return null
            val https = said.bare("https")?.toBooleanStrictOrNull() ?: return null
            return Answer(name.replace(NOT_SHOWN, "").trim().take(MAX_NAME).trim(), id, port, https)
        }

        /** What stands there without quotation marks. */
        private fun JsonObject.bare(key: String) = (this[key] as? JsonPrimitive)?.takeIf { !it.isString }?.content
    }
}
