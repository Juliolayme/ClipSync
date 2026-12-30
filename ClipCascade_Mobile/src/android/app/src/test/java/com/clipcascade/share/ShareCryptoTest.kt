package com.clipcascade.share

import com.clipcascade.files.number
import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import java.io.File
import java.math.BigInteger
import java.nio.ByteBuffer
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.interfaces.ECPrivateKey
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.ECPoint
import java.security.spec.ECPrivateKeySpec
import java.util.Base64
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Test

/** The keys of docs/v1/SHARE.md, against docs/v1/share_vectors.json. */
class ShareCryptoTest {
    private val vectors = parseObject(File(System.getProperty("clipcascade.root")!!, "docs/v1/share_vectors.json").readText())
    private val handshakes = (vectors["handshakes"] as JsonArray).map { it.jsonObject }

    private fun decode(text: String?): ByteArray = Base64.getUrlDecoder().decode(text)
    private fun JsonObject.all(key: String) = (this[key] as JsonArray).map { it.jsonObject }

    private fun pair(name: String): ShareCrypto.KeyPair {
        val key = vectors[name]!!.jsonObject
        val curve = (KeyPairGenerator.getInstance("EC").apply { initialize(ECGenParameterSpec("secp256r1")) }
            .generateKeyPair().public as ECPublicKey).params
        val number = { part: String -> BigInteger(1, decode(key.text(part))) }
        val secret = KeyFactory.getInstance("EC").generatePrivate(ECPrivateKeySpec(number("d"), curve)) as ECPrivateKey
        return ShareCrypto.KeyPair(secret, ECPoint(number("x"), number("y")))
    }

    @Test fun bothSidesArriveAtTheKeysAndTheNumberOfTheVectors() {
        assertEquals(2, handshakes.size)
        val host = pair("hostKey")
        val guest = pair("guestKey")
        for (handshake in handshakes) {
            assertArrayEquals(decode(handshake["key"]!!.jsonObject.text("pub")), host.publicKey)
            assertArrayEquals(decode(handshake["reveal"]!!.jsonObject.text("pub")), guest.publicKey)
            assertArrayEquals(decode(handshake["hello"]!!.jsonObject.text("commit")),
                ShareCrypto.sha256(guest.publicKey + decode(vectors.text("guestNonce"))))
            val shared = decode(handshake.text("shared"))
            assertArrayEquals(shared, host.agree(guest.publicKey))
            assertArrayEquals(shared, guest.agree(host.publicKey))
            val salt = ShareCrypto.sha256("clipcascade share v1".toByteArray() + host.publicKey + guest.publicKey
                + decode(vectors.text("hostNonce")) + decode(vectors.text("guestNonce")))
            assertArrayEquals(decode(handshake.text("transcript")), salt)
            val scanned = if (handshake["scanned"].toString() == "true") decode(vectors.text("secret")) else ByteArray(32)
            val root = ShareCrypto.hkdf(shared + scanned, salt, "root", 32)
            assertArrayEquals(decode(handshake.text("root")), root)
            val number = ByteBuffer.wrap(ShareCrypto.hkdf(root, salt, "number", 4)).getInt().toUInt() % 10000u
            assertEquals(handshake.text("number"), number.toString().padStart(4, '0'))
            val keys = handshake["keys"]!!.jsonObject
            assertEquals(6, keys.size)
            for (name in keys.keys) assertArrayEquals(name, decode(keys.text(name)), ShareCrypto.hkdf(root, salt, name, 32))
        }
    }

    @Test fun bodiesAndRecordsMatchTheVectors() {
        for (handshake in handshakes) {
            val keys = handshake["keys"]!!.jsonObject
            for (body in handshake.all("bodies")) {
                val cipher = ShareCipher(decode(keys.text("signal ${body.text("from")}")))
                val nonce = decode(body.text("nonce"))
                val plain = body.text("plain")!!.toByteArray()
                val sealed = decode(body.text("sealed"))
                assertArrayEquals(sealed, nonce + cipher.seal(nonce, plain))
                assertArrayEquals(plain, cipher.open(nonce, sealed.copyOfRange(12, sealed.size)))
            }
            for (record in handshake.all("records")) {
                val turn = record.number("turn")!!
                val cipher = ShareCipher(decode(keys.text("relay ${record.text("from")}" + if (turn > 1) " $turn" else "")))
                val nonce = ByteBuffer.allocate(12).putInt(0).putLong(record.number("count")!!).array()
                assertArrayEquals(decode(record.text("frame")), cipher.seal(nonce, decode(record.text("record"))))
                assertArrayEquals(decode(record.text("record")), cipher.open(nonce, decode(record.text("frame"))))
            }
        }
    }

    @Test fun changedOrMisplacedRecordsDoNotOpen() {
        val cipher = ShareCipher(ByteArray(32))
        val nonce = ByteArray(12)
        val sealed = cipher.seal(nonce, "hello".toByteArray())
        for (index in sealed.indices) {
            assertThrows(Exception::class.java) { cipher.open(nonce, sealed.clone().also { it[index] = (it[index].toInt() xor 1).toByte() }) }
        }
        assertThrows(Exception::class.java) { cipher.open(ByteArray(12) { 1 }, sealed) }
        assertThrows(Exception::class.java) { cipher.open(nonce, ByteArray(5)) }
        assertThrows(Exception::class.java) { cipher.open(ByteArray(11), sealed) }
        assertThrows(Exception::class.java) { ShareCipher(ByteArray(16)) }
        assertArrayEquals("hello".toByteArray(), cipher.open(nonce, sealed))
    }

    @Test fun everyMeetingHasNewKeysOfTheRightForm() {
        val keys = List(300) { ShareCrypto.newKeyPair() }
        for ((one, other) in keys.zipWithNext()) {
            // Among so many there are coordinates that start with a zero.
            assertEquals(65, one.publicKey.size)
            assertEquals(4, one.publicKey[0].toInt())
            assertFalse(one.publicKey.contentEquals(other.publicKey))
            assertEquals(32, one.agree(other.publicKey).size)
            assertArrayEquals(one.agree(other.publicKey), other.agree(one.publicKey))
        }
    }

    @Test fun keysThatAreNotOnTheCurveAreRefused() {
        val mine = ShareCrypto.newKeyPair()
        val good = ShareCrypto.newKeyPair().publicKey
        val p = BigInteger("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff", 16)
        val y = BigInteger(1, good.copyOfRange(33, 65))
        val tooLarge = ByteArray(65).also { it[0] = 4; for (index in 1..64) it[index] = -1 }
        for (bad in listOf(
            ByteArray(65), ByteArray(65).also { it[0] = 4 }, good.copyOf(64), good + 0, good.clone().also { it[0] = 2 }, tooLarge,
            good.clone().also { it[64] = (it[64].toInt() xor 1).toByte() }, good.clone().also { it[1] = (it[1].toInt() xor 1).toByte() },
        )) assertThrows(Exception::class.java) { mine.agree(bad) }
        // The same point upside down is one, and gives the same x.
        val turned = (p - y).toByteArray().let { it.copyOfRange(maxOf(0, it.size - 32), it.size) }
        if (turned.size == 32) assertArrayEquals(mine.agree(good), mine.agree(good.copyOf(33) + turned))
    }
}
