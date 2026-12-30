package com.clipcascade.find

import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import com.sun.net.httpserver.HttpServer
import java.io.File
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.util.Base64
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import kotlin.concurrent.thread
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** docs/v1/GROUP3.md on a home network made of 127.0.0.x: real questions, answers and web servers. */
class HomeServerTest {
    private val vectors = parseObject(File(System.getProperty("clipcascade.root")!!, "docs/v1/find_vectors.json").readText())
    private val opened = ArrayList<() -> Unit>()

    @After fun close() = opened.forEach { it() }

    private class Key {
        private val pair = KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }.generateKeyPair()
        val id = encode(MessageDigest.getInstance("SHA-256").digest(pair.public.encoded))
        fun proof(nonce: String, url: String): String {
            val signature = Signature.getInstance("SHA256withECDSA").run {
                initSign(pair.private); update("clipcascade server v1\n$nonce\n$url".toByteArray()); sign()
            }
            return """{"id":"$id","publicKey":"${encode(pair.public.encoded)}","signature":"${encode(signature)}"}"""
        }
    }

    /** What stands at an address: its web server, and what it says when somebody asks around. */
    private inner class Device(val address: String, port: Int = 0, val key: Key? = null, id: String? = key?.id, https: Boolean = false,
        identity: ((Device, String) -> String)? = null) {
        val asked = CopyOnWriteArrayList<String>()
        private val server = HttpServer.create(InetSocketAddress(address, port), 0)
        val url = "http://$address:${server.address.port}"
        var says: (String) -> List<String> = { nonce ->
            if (id == null) emptyList() else listOf("""{"a":"clipcascade","v":1,"n":"$nonce","name":"Máy của Lan","id":"$id","port":${server.address.port},"https":$https,"version":"3"}""")
        }

        init {
            server.executor = Executors.newCachedThreadPool { Thread(it).apply { isDaemon = true } }
            server.createContext("/") { exchange ->
                asked.add(exchange.requestURI.path + exchange.requestHeaders.getFirst("Cookie").orEmpty())
                val nonce = exchange.requestURI.query.orEmpty().removePrefix("n=")
                val body = (identity?.invoke(this, nonce) ?: key?.proof(nonce, url) ?: "<html>").toByteArray()
                exchange.sendResponseHeaders(200, body.size.toLong())
                exchange.responseBody.use { it.write(body) }
            }
            server.start()
            opened.add(::stop)
        }

        fun stop() = server.stop(0)
    }

    private val devices = CopyOnWriteArrayList<Device>()
    private var networks = listOf(HomeNetwork(ip("127.0.0.1"), 29))
    private var questions = 0
    private val ear by lazy {
        DatagramSocket(InetSocketAddress("127.0.0.1", 0)).also { socket ->
            opened.add(socket::close)
            thread(isDaemon = true) {
                try {
                    while (true) {
                        val packet = DatagramPacket(ByteArray(2048), 2048).also(socket::receive)
                        questions++
                        val nonce = parseObject(String(packet.data, 0, packet.length)).text("n")!!
                        for (device in devices) DatagramSocket(InetSocketAddress(device.address, 0)).use { mouth ->
                            device.says(nonce).map { it.toByteArray() }.forEach { mouth.send(DatagramPacket(it, it.size, packet.socketAddress)) }
                        }
                    }
                } catch (_: IOException) {
                }
            }
        }
    }
    private val search by lazy { ServerSearch({ networks }, ear.localPort, ip("127.0.0.1"), 500) { it.isLoopbackAddress } }

    private class Settings : HomeServer.Saved {
        val values = java.util.concurrent.ConcurrentHashMap<String, String>()
        override fun get(key: String) = values[key].orEmpty()
        override fun set(key: String, value: String) { values[key] = value }
    }

    private val settings = Settings()
    private val home by lazy {
        HomeServer(settings, search, homeHost = { url -> Regex("http://(127\\.0\\.0\\.\\d+)(:\\d+)?").matchEntire(url)?.groupValues?.get(1) })
    }

    @Test fun sharedVectors() {
        val nonce = vectors.text("nonce")!!
        for (case in vectors.getValue("proofs").jsonArray.map { it.jsonObject }) {
            val answer = case.getValue("answer").let { if (it is JsonNull) "null" else it.toString() }
            assertEquals(case.text("what"), case.getValue("proves").jsonPrimitive.boolean,
                ServerProof.provenId(answer, nonce, vectors.text("address")!!) == vectors.text("id"))
        }
        for (case in vectors.getValue("answers").jsonArray.map { it.jsonObject }) {
            val means = case["means"] as? JsonObject
            assertEquals(case.text("what"), means?.let {
                ServerSearch.Answer(it.text("name")!!, it.text("id")!!, it.getValue("port").jsonPrimitive.int, it.getValue("https").jsonPrimitive.boolean)
            }, ServerSearch.readAnswer(case.text("text")!!, nonce))
        }
        for ((url, can) in vectors.getValue("homeServers").jsonArray.map { it as JsonArray }.map { it[0] as JsonPrimitive to it[1] as JsonPrimitive }) {
            assertEquals(url.content, can.boolean, ServerProof.homeHost(url.content) != null)
        }
        assertEquals("192.168.1.20", ServerProof.homeHost("http://192.168.1.20:8080/"))
    }

    @Test fun theQuestionSaysNothingAboutWhoAsks() {
        val nonce = ServerSearch.newNonce()
        val question = ServerSearch.question(nonce)
        assertEquals(256, question.size)
        assertEquals(setOf("q", "v", "n", "pad"), parseObject(String(question)).keys)
        assertNotEquals(nonce, ServerSearch.newNonce())
    }

    @Test fun networksOfAnyKind() {
        val network = HomeNetwork(ip("192.168.1.77"), 26)
        assertEquals("192.168.1.127", network.broadcast.hostAddress)
        assertTrue(ip("192.168.1.64") in network && ip("192.168.1.63") !in network && ip("192.168.1.128") !in network)
        assertEquals("10.255.255.255", HomeNetwork(ip("10.1.2.3"), 8).broadcast.hostAddress)
        assertFalse(InetAddress.getByName("fd00::1") in network)
        HomeNetwork.current().forEach { assertTrue(it.toString(), HomeNetwork.isHome(it.address) && it.prefix in 8..30) }
    }

    /** The relay is the attack that matters: it lets the real server answer. */
    @Test fun offersOnlyServersThatProveThemselves() {
        val real = Device("127.0.0.2", key = Key())
        val other = Device("127.0.0.3", key = Key())
        val relay = Device("127.0.0.4", id = real.key!!.id) { _, nonce -> real.key.proof(nonce, real.url) }
        val liar = Device("127.0.0.5", id = real.key.id)
        val secure = Device("127.0.0.6", id = real.key.id, https = true)
        val outside = Device("127.0.0.9", key = Key())
        devices.addAll(listOf(liar, relay, other, secure, real, outside))
        settings["server_known"] = real.key.id
        val offers = home.nearby()
        assertEquals(HomeServer.Offer("Máy của Lan", real.url, true), offers.first())
        assertEquals(setOf(real.url, other.url, secure.url.replace("http", "https")), offers.map { it.url }.toSet())
        assertEquals(1, offers.count { it.known })
        assertTrue(relay.asked.isNotEmpty())
        devices.forEach { device -> assertTrue(device.asked.all { it == "/server-identity" }) }
        assertTrue("with https nothing is asked, the certificate comes first", secure.asked.isEmpty())
        networks = emptyList()
        assertTrue(home.nearby().isEmpty())
    }

    @Test fun aFloodEnds() {
        val flood = Device("127.0.0.2")
        flood.says = { nonce -> listOf("{", "[".repeat(900), "x".repeat(1500)) + (1..200).map {
            """{"a":"clipcascade","v":1,"n":"$nonce","name":"x","id":"${"i".repeat(43)}","port":$it,"https":true}"""
        } }
        devices.add(flood)
        var count = 0
        search.look { count++ }
        assertEquals(ServerSearch.MAX_ANSWERS, count)
    }

    @Test fun findsItAgainAndGuardsBothAddresses() {
        val key = Key()
        val old = Device("127.0.0.2", key = key)
        settings["server_url"] = old.url
        assertEquals("free", home.check())
        home.guard("127.0.0.2")
        assertTrue(old.asked.isEmpty())
        home.learn()
        assertEquals(key.id, settings["server_id"])
        assertEquals("proven", home.check())

        old.stop()
        assertEquals("unreachable", home.check())
        assertNull(home.findAgain())

        val stranger = Device("127.0.0.2", port = old.url.substringAfterLast(':').toInt())
        val new = Device("127.0.0.3", key = key)
        devices.addAll(listOf(Device("127.0.0.4", id = key.id) { _, nonce -> key.proof(nonce, new.url) }, new))
        assertEquals("stranger", home.check())
        assertThrows(IOException::class.java) { home.guard("127.0.0.2") }
        home.guard("example.com")
        val found = home.findAgain()
        assertEquals(new.url, found)
        val moved = ArrayList<String>()
        home.moveTo(found!!) { from, to -> moved.add("$from > $to") }
        assertEquals(listOf("${old.url} > ${new.url}"), moved)
        assertEquals(listOf(new.url, old.url, "true"), listOf("server_url", "server_url_before", "server_moved").map(settings::get))
        home.guard("127.0.0.3")
        assertThrows(IOException::class.java) { home.guard("127.0.0.2") }
        assertTrue(stranger.asked.all { it == "/server-identity" })

        // Back again. The old address is tried before anybody is asked.
        new.stop()
        stranger.stop()
        Device("127.0.0.2", port = old.url.substringAfterLast(':').toInt(), key = key)
        val before = questions
        assertEquals("unreachable", home.check())
        assertEquals(old.url, home.findAgain())
        assertEquals(before, questions)

        home.forget()
        assertEquals(listOf("", key.id, ""), listOf("server_id", "server_known", "server_url_before").map(settings::get))
        assertEquals("free", home.check())
        home.moveTo("http://127.0.0.5:1") { _, _ -> error("signed out") }
        assertEquals(new.url, settings["server_url"])
    }

    @Test fun thePasswordNeedsAYesForAnotherServerAtTheSameAddress() {
        val server = Device("127.0.0.2", key = Key())
        settings["server_url"] = server.url
        assertEquals("free", home.checkAt(server.url))
        home.learn()
        assertEquals("proven", home.checkAt(server.url))
        server.stop()
        assertEquals("unreachable", home.checkAt(server.url))
        val port = server.url.substringAfterLast(':').toInt()
        val other = Device("127.0.0.2", port, Key())
        assertEquals("stranger", home.checkAt(server.url))
        home.forget()
        assertEquals("stranger", home.checkAt("${server.url}/"))
        assertEquals("free", home.checkAt("http://127.0.0.3:$port"))
        other.stop()
        Device("127.0.0.2", port)
        assertEquals("no server at all", "stranger", home.checkAt(server.url))
    }

    /** As in the emulator, where a stranger took the address over within seconds and got the cookie. */
    @Test fun everyRequestNeedsAProofOfItsOwn() {
        val server = Device("127.0.0.2", key = Key())
        settings["server_url"] = server.url
        home.learn()
        home.guard("127.0.0.2")
        server.stop()
        val stranger = Device("127.0.0.2", server.url.substringAfterLast(':').toInt())
        assertThrows(IOException::class.java) { home.guard("127.0.0.2") }
        assertEquals(listOf("/server-identity"), stranger.asked.toList())
    }

    /** A byte now and then keeps every ordinary time limit from running out, also in the first line and the headers. */
    @Test fun somebodyWhoNeverFinishesDoesNotHoldTheApp() {
        val cases = listOf(
            "HTTP/1.1 200 OK\r\n\r\n" to 50L, "HTTP/1.1 200 OK\r\nX: " to 50L, "" to 50L, // slowly
            "HTTP/1.1 200 OK\r\nX: " to 0L, "HTTP/1.1 200 OK\r\n\r\n" to 0L, // or as much as fits through the line
        )
        for ((begins, pause) in cases) ServerSocket(0, 5, ip("127.0.0.2")).use { listener ->
            var sent = 0L
            val stranger = thread(isDaemon = true) {
                try {
                    listener.accept().use { socket ->
                        socket.getOutputStream().write(begins.toByteArray())
                        val more = ByteArray(if (pause == 0L) 4096 else 1) { 'x'.code.toByte() }
                        while (sent < 200_000_000) { socket.getOutputStream().write(more); sent += more.size; Thread.sleep(pause) }
                    }
                } catch (_: IOException) {
                }
            }
            val started = System.nanoTime()
            assertThrows(begins, IOException::class.java) { ServerProof.askWho("http://127.0.0.2:${listener.localPort}", 500) }
            assertTrue(begins, (System.nanoTime() - started) / 1_000_000 < 3000)
            stranger.join(5000)
            assertTrue("$begins: took $sent bytes", sent < 50_000_000)
        }
    }

    /** Between the check and the password there are several requests, and somebody can take the address over meanwhile. */
    @Test fun afterTheCheckEverythingWhileSigningInNeedsAProofToo() {
        val server = Device("127.0.0.2", key = Key())
        settings["server_url"] = server.url
        home.learn()
        home.forget()
        home.guard("127.0.0.2")
        assertEquals("proven", home.checkAt(server.url))
        home.guard("127.0.0.2")
        server.stop()
        Device("127.0.0.2", server.url.substringAfterLast(':').toInt())
        assertThrows(IOException::class.java) { home.guard("127.0.0.2") }
    }

    private companion object {
        fun ip(text: String) = InetAddress.getByName(text) as Inet4Address
        fun encode(bytes: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
    }
}
