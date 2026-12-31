package com.clipcascade.link

import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import com.clipcascade.share.ShareCrypto
import java.io.File
import java.math.BigInteger
import java.security.AlgorithmParameters
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.interfaces.ECPrivateKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.ECParameterSpec
import java.security.spec.ECPoint
import java.security.spec.ECPrivateKeySpec
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test

/** The keys and the boxes of docs/v1/LINK.md, against docs/v1/link_vectors.json and keys_vectors.json. */
class LinkCryptoTest {
    private val vectors = parseObject(File(System.getProperty("clipcascade.root")!!, "docs/v1/link_vectors.json").readText())
    private val secret = vectors.text("secret")!!

    private fun decode(text: String?) = Base64.getUrlDecoder().decode(text)
    private fun without(json: JsonObject, key: String) = JsonObject(json - key)

    private fun seal(plain: String, key: ByteArray = decode(vectors.text("boxKey")), aad: String = "clipcascade link v1"): String {
        val nonce = decode(vectors.text("nonce"))
        val sealed = Cipher.getInstance("AES/GCM/NoPadding").run {
            init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
            updateAAD(aad.toByteArray())
            doFinal(plain.toByteArray())
        }
        return Base64.getUrlEncoder().withoutPadding().encodeToString(nonce + sealed)
    }

    private fun rejects(box: String, with: String = secret) {
        assertThrows(Exception::class.java) { LinkCrypto.openBox(with, box) }
    }

    @Test fun keysMatchTheVectors() {
        val claimKey = LinkCrypto.claimKey(LinkCrypto.secret(secret))
        assertArrayEquals(decode(vectors.text("claimKey")), claimKey)
        assertArrayEquals(decode(vectors.text("boxKey")), LinkCrypto.boxKey(LinkCrypto.secret(secret)))
        assertArrayEquals(decode(vectors.text("verifier")), MessageDigest.getInstance("SHA-256").digest(claimKey))
    }

    @Test fun askingUsesTheClaimKeyAndANewTicketEachTime() {
        val first = LinkCrypto.start(secret).toJson()
        assertEquals(vectors.text("claimKey"), first.text("claimKey"))
        assertEquals(43, first.text("ticket")!!.length)
        assertEquals(32, decode(first.text("ticket")).size)
        assertNotEquals(first.text("ticket"), LinkCrypto.start(secret).ticket)
        assertEquals(87, first.text("publicKey")!!.length)
        assertNotEquals(first.text("publicKey"), LinkCrypto.start(secret).toJson().text("publicKey"))
        for (bad in listOf("", "AAEC", secret + "AAAA", secret.dropLast(1) + "+")) {
            assertThrows(bad, Exception::class.java) { LinkCrypto.start(bad) }
        }
    }

    @Test fun theBoxMatchesTheVectors() {
        val plain = vectors.text("plain")!!
        assertEquals(vectors.text("box"), seal(plain))
        assertEquals(without(parseObject(plain), "v"), LinkCrypto.openBox(secret, vectors.text("box")!!))
    }

    @Test fun aChangedOrForeignBoxDoesNotOpen() {
        val box = vectors.text("box")!!
        val bytes = decode(box)
        for (index in listOf(0, 12, bytes.size - 1)) {
            val changed = bytes.clone().also { it[index] = (it[index].toInt() xor 1).toByte() }
            rejects(Base64.getUrlEncoder().withoutPadding().encodeToString(changed))
        }
        rejects(box, with = "B" + secret.drop(1))
        rejects("")
        rejects(box.take(30))
        rejects(seal(vectors.text("plain")!!, aad = "clipcascade link v2"))
        rejects(seal(vectors.text("plain")!!, key = decode(vectors.text("claimKey"))))
    }

    @Test fun withoutEncryptionThereIsNoKey() {
        val plain = """{"v":1,"username":"lan","encryption":false,"key":"","salt":"","hashRounds":664937}"""
        assertEquals(without(parseObject(plain), "v"), LinkCrypto.openBox(secret, seal(plain)))
    }

    @Test fun aBoxWithWrongContentIsRefused() {
        val key = parseObject(vectors.text("plain")!!).text("key")
        val good = """{"v":1,"username":"lan","encryption":true,"key":"$key","salt":"","hashRounds":664937}"""
        LinkCrypto.openBox(secret, seal(good))
        for ((from, to) in listOf(
            "\"v\":1" to "\"v\":2", "\"v\":1" to "\"v\":\"1\"", "\"lan\"" to "\"  \"", "\"lan\"" to "7",
            "\"encryption\":true" to "\"encryption\":\"true\"", "\"encryption\":true" to "\"encryption\":false",
            "$key" to "", "$key" to "AAEC", "$key" to "not base64!", "\"salt\":\"\"" to "\"salt\":null",
            "664937" to "0", "664937" to "-5", "664937" to "1.5", "664937" to "99999999999", "664937" to "\"664937\"",
        )) {
            rejects(seal(good.replace(from, to)))
        }
        rejects(seal("[]"))
        rejects(seal("lan"))
    }

    /* Content v 2 */

    private val moved = parseObject(File(System.getProperty("clipcascade.root")!!, "docs/v1/keys_vectors.json").readText())
    private val link = moved["link"] as JsonObject
    private val phone = (link["phone"] as JsonObject).let { phone ->
        val curve = AlgorithmParameters.getInstance("EC").run {
            init(ECGenParameterSpec("secp256r1"))
            getParameterSpec(ECParameterSpec::class.java)
        }
        val point = decode(phone.text("publicKey"))
        val secret = KeyFactory.getInstance("EC").generatePrivate(ECPrivateKeySpec(BigInteger(1, decode(phone.text("d"))), curve))
        ShareCrypto.KeyPair(secret as ECPrivateKey, ECPoint(BigInteger(1, point.copyOfRange(1, 33)), BigInteger(1, point.copyOfRange(33, 65))))
    }

    @Test fun theBoxMadeAtTheYesMatchesTheVectors() {
        val secret = link.text("secret")!!
        assertEquals(link.text("claimKey"), LinkCrypto.start(secret).claimKey)
        for (one in (link["good"] as JsonArray).map { it as JsonObject }) {
            val computer = one["computer"] as JsonObject
            val shared = phone.agree(decode(computer.text("publicKey")))
            assertArrayEquals(one.text("name"), decode(one.text("shared")), shared)
            assertArrayEquals(one.text("name"), decode(one.text("boxKey")), LinkCrypto.boxKey(shared, decode(secret)))
            val account = LinkCrypto.openBox(secret, phone, computer.text("publicKey")!!, one.text("box")!!)
            assertEquals(parseObject(one.text("plain")!!).text("username"), account.username)
            assertEquals(moved.text("keyId"), account.keyId)
            assertArrayEquals(decode(moved.text("accountKey")), account.key)
        }
    }

    @Test fun theBoxesThatMustNotOpen() {
        for (one in (link["bad"] as JsonArray).map { it as JsonObject }) {
            assertThrows(one.text("name"), Exception::class.java) {
                LinkCrypto.openBox(link.text("secret")!!, phone, one.text("publicKey")!!, one.text("box")!!)
            }
        }
        val first = (link["good"] as JsonArray)[0] as JsonObject
        val key = (first["computer"] as JsonObject).text("publicKey")!!
        assertThrows(Exception::class.java) { LinkCrypto.openBox(link.text("secret")!!, ShareCrypto.newKeyPair(), key, first.text("box")!!) }
        assertThrows(Exception::class.java) { LinkCrypto.openBox(secret.reversed(), phone, key, first.text("box")!!) }
    }

    @Test fun aCodeIsTakenOnce() {
        assertNull(PendingLink.take())
        PendingLink.put("first")
        PendingLink.put("second")
        assertEquals("second", PendingLink.take())
        assertNull(PendingLink.take())
        PendingLink.put("x".repeat(1_000_000))
        assertEquals(4096, PendingLink.take()!!.length)
    }
}
