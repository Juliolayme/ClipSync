package com.clipcascade.files

import java.io.File
import java.net.InetAddress
import java.security.GeneralSecurityException
import java.util.Base64
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Messages, keys, records, names and addresses. */
class FileProtocolTest {
    private val root = File(System.getProperty("clipcascade.root")!!)
    private val vectors = Json.parseToJsonElement(File(root, "docs/v1/file_share_vectors.json").readText()) as JsonObject
    private val transfer = uuid(vectors.text("transfer"))!!

    private fun JsonObject.bytes(key: String) = Base64.getDecoder().decode(text(key))
    private fun JsonObject.child(key: String) = this[key] as JsonObject

    @Test fun messagesMatchTheVectors() {
        val key = FileCrypto.signalKey(vectors.bytes("shared_key"))
        assertArrayEquals(vectors.bytes("signal_key"), key)
        val from = vectors.text("from")!!
        val to = vectors.text("to")!!
        val body = parseObject(vectors.text("body")!!)
        assertEquals(body, Body.Relay(transfer).toJson())
        val sealed = FileCrypto.seal(key, from, to, body, vectors.bytes("nonce")).text("sealed")!!
        assertEquals(vectors.text("sealed"), sealed)
        assertEquals(body, FileCrypto.open(key, from, to, sealed))
        // Not for another pair of devices, and not with another key.
        assertThrows(GeneralSecurityException::class.java) { FileCrypto.open(key, to, from, sealed) }
        assertThrows(GeneralSecurityException::class.java) { FileCrypto.open(ByteArray(32), from, to, sealed) }
    }

    @Test fun proofsMatchTheVectors() {
        val secret = vectors.bytes("secret")
        for ((name, role) in listOf("sender" to FileCrypto.SENDER, "receiver" to FileCrypto.RECEIVER)) {
            assertArrayEquals(vectors.child("connect_proof").bytes(name), FileCrypto.connectProof(secret, transfer, role))
            assertArrayEquals(vectors.child("accept_proof").bytes(name), FileCrypto.acceptProof(secret, transfer, role))
        }
    }

    @Test fun recordsMatchTheVectors() {
        val secret = vectors.bytes("secret")
        for (name in vectors.child("keys").keys) {
            val (way, direction) = name.split(" ")
            assertArrayEquals(name, vectors.child("keys").bytes(name), FileCrypto.recordKey(secret, transfer, way, direction))
        }
        val key = FileCrypto.recordKey(secret, transfer, "tcp", "data")
        val seal = RecordCipher(key)
        val open = RecordCipher(key)
        for (record in (vectors["records"] as JsonArray).map { it as JsonObject }) {
            assertArrayEquals(record.bytes("sealed"), seal.seal(record.bytes("plain")))
            assertArrayEquals(record.bytes("plain"), open.open(record.bytes("sealed")))
        }
    }

    @Test fun aChangedRepeatedOrMissingRecordDoesNotOpen() {
        val key = ByteArray(32) { it.toByte() }
        val sealed = RecordCipher(key).run { List(3) { seal(Record.DATA, byteArrayOf(it.toByte())) } }
        fun rejects(vararg records: ByteArray) {
            val open = RecordCipher(key)
            records.dropLast(1).forEach(open::open)
            assertThrows(GeneralSecurityException::class.java) { open.open(records.last()) }
        }
        rejects(sealed[0].clone().also { it[0] = (it[0].toInt() xor 1).toByte() })
        rejects(sealed[0], sealed[0])
        rejects(sealed[0], sealed[2])
        rejects(sealed[0].copyOf(5))
    }

    private fun offer(change: (MutableMap<String, Any?>) -> Unit = {}): JsonObject {
        val offer = Body.Offer(transfer, ByteArray(32), listOf(OfferedFile("a.pdf", 5)), listOf("192.168.1.5"), 50123).toJson()
        val fields: MutableMap<String, Any?> = offer.toMutableMap()
        change(fields)
        return JsonObject(fields.mapValues { it.value as? kotlinx.serialization.json.JsonElement ?: Json.parseToJsonElement(it.value.toString()) })
    }

    @Test fun anOfferIsReadBackAsItWasWritten() {
        val offer = Body.parse(offer()) as Body.Offer
        assertEquals(listOf(OfferedFile("a.pdf", 5)), offer.files)
        assertEquals(listOf("192.168.1.5"), offer.addresses)
        assertEquals(50123, offer.port)
        assertNull(Body.parse(buildJsonObject { put("op", "sing"); put("transfer", transfer.toString()) }))
    }

    @Test fun brokenOffersAreRefused() {
        val bad = listOf<(MutableMap<String, Any?>) -> Unit>(
            { it["files"] = "[]" },
            { it["files"] = "[" + List(501) { "{\"name\":\"a\",\"size\":1}" }.joinToString(",") + "]" },
            { it["files"] = "[{\"name\":\"a\",\"size\":-1}]" },
            { it["files"] = "[{\"name\":\"a\",\"size\":\"1\"}]" },
            { it["files"] = "[{\"name\":\"a\",\"size\":1.5}]" },
            { it["files"] = "[{\"name\":\"a\",\"size\":9223372036854775807}]" },
            { it["files"] = "[" + List(3) { "{\"name\":\"a\",\"size\":9007199254740992}" }.joinToString(",") + "]" },
            { it["files"] = "[{\"size\":1}]" },
            { it["files"] = "[{\"name\":\"../../etc/passwd\",\"size\":1}]" },
            { it["files"] = "7" },
            { it["secret"] = "\"AAAA\"" },
            { it["secret"] = "\"not base64\"" },
            { it["transfer"] = "\"1-1-1-1-1\"" },
            { it.remove("transfer") },
        )
        bad.forEachIndexed { index, change ->
            assertThrows("case $index", IllegalArgumentException::class.java) { Body.parse(offer(change)) }
        }
        assertEquals(500, (Body.parse(offer {
            it["files"] = "[" + List(500) { "{\"name\":\"a\",\"size\":1}" }.joinToString(",") + "]"
        }) as Body.Offer).files.size)
    }

    @Test fun textThatIsNoObjectOrTooDeepIsRefused() {
        for (text in listOf("", "7", "[]", "{", "{\"a\":" + "[".repeat(40_000), "{\"a\":" + "[".repeat(20) + "]".repeat(20) + "}")) {
            assertThrows(text.take(20), IllegalArgumentException::class.java) { parseObject(text) }
        }
        assertEquals(JsonPrimitive("[[[[[[[[[[[[[[[[[[\\\"{"), parseObject("""{"a":"[[[[[[[[[[[[[[[[[[\\\"{"}""")["a"])
    }

    @Test fun hostileNamesAreRefusedAndAwkwardOnesChanged() {
        val shared = Json.parseToJsonElement(
            File(root, "ClipCascade_Desktop/src/tests/shared_protocol_fixtures.json").readText()) as JsonObject
        for (name in (shared["unsafe_filenames"] as JsonArray).map { (it as JsonPrimitive).content }) {
            val saved = FileNames.received(name) ?: continue
            assertFalse(name, saved == name)
            assertEquals("stays as it is once changed", saved, FileNames.received(saved))
        }
        for (name in listOf("", ".", "..", "a/b", "a\\b", "C:x", "a\u0000", "a\nb", "\u202Egpj.exe", "\ud800")) {
            assertNull(name, FileNames.received(name))
            assertNotNull(name, FileNames.received(FileNames.outgoing(name)))
        }
        assertEquals("_CON.txt", FileNames.received("CON.txt"))
        assertEquals("_com1", FileNames.received("com1"))
        assertEquals("a_b_.txt", FileNames.received("a?b*.txt"))
        assertEquals("ends", FileNames.received("ends. . "))
        assertEquals("_file.env", FileNames.received(".env"))
        assertEquals("Báo cáo tháng 12.pdf", FileNames.received("Báo cáo tháng 12.pdf"))
        assertEquals("12_30.jpg", FileNames.outgoing("12:30.jpg"))
    }

    @Test fun longNamesKeepTheirEndingAndWholeLetters() {
        for (name in listOf("ế".repeat(200) + ".pdf", "😀".repeat(100) + ".tar.gz", "x".repeat(300), "a." + "b".repeat(400))) {
            val saved = FileNames.received(name)!!
            assertTrue(saved, saved.toByteArray().size in 200..255)
            assertEquals(saved, FileNames.received(saved))
            assertFalse(saved.contains('\ufffd') || saved.contains('?'))
            val second = FileNames.numbered(saved, 12)
            assertTrue(second, second.toByteArray().size <= 255 && second.contains(" (12)"))
        }
        assertTrue(FileNames.received("ế".repeat(200) + ".pdf")!!.endsWith(".pdf"))
        assertEquals("ảnh (1).jpg", FileNames.numbered("ảnh.jpg", 1))
        assertEquals("README (2)", FileNames.numbered("README", 2))
        assertEquals(".env (1)", FileNames.numbered(".env", 1))
    }

    @Test fun onlyAddressesNearbyAreUsed() {
        fun near(address: String) = Network.parse(address)?.let(Network::isPrivateAddress) ?: false
        for (address in listOf("10.0.2.2", "172.16.0.1", "172.31.255.1", "192.168.1.5", "169.254.3.4", "100.64.0.1", "100.127.9.9",
            "fd00::1", "fc12:3456::9", "fe80::1", "::ffff:192.168.1.5")) assertTrue(address, near(address))
        for (address in listOf("8.8.8.8", "172.32.0.1", "100.63.0.1", "100.128.0.1", "192.169.0.1", "127.0.0.1", "0.0.0.0", "::1", "::",
            "2001:db8::1", "::ffff:8.8.8.8", "example.com", "localhost", "999.1.1.1", "1.2", "10.0.0.1.evil.com", "", ":zz")) {
            assertFalse(address, near(address))
        }
        assertEquals(InetAddress.getByName("127.0.0.1"), Network.parse("127.0.0.1"))
        for (address in Network().addresses()) assertTrue(address, near(address))
    }
}
