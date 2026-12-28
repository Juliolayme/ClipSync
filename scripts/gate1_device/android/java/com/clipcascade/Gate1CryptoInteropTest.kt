package com.clipcascade

import android.os.Build
import android.util.Base64
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.BridgeReactContext
import com.facebook.react.bridge.Callback
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.PromiseImpl
import com.facebook.react.bridge.ReadableArray
import com.facebook.react.bridge.ReadableMap
import com.reactnativeaesgcmcrypto.AesGcmCryptoModule
import com.reactnativepbkdf2.Pbkdf2Module
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.GeneralSecurityException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import org.junit.runner.RunWith

/**
 * P-1: runs the modules StartForegroundService.js calls, on the device's own crypto provider,
 * against data from the real desktop CipherManager. The JavaScript layer itself is not run.
 */
@RunWith(AndroidJUnit4::class)
class Gate1CryptoInteropTest {
    private class Rejected(val details: String) : Exception(details)

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val app = instrumentation.targetContext.applicationContext
    private val react = BridgeReactContext(app)
    private val library = AesGcmCryptoModule(react)
    private val native = NativeBridgeModule(react)
    private val fixture = JSONObject(
        instrumentation.context.assets.open("gate1_crypto_fixture.json").bufferedReader().use { it.readText() })
    private val key = fixture.getString("key")

    private fun b64(value: ByteArray) = Base64.encodeToString(value, Base64.NO_WRAP)
    private fun bytes(value: String) = Base64.decode(value, Base64.DEFAULT)
    private fun hex(value: ByteArray) = value.joinToString("") { "%02x".format(it) }
    private fun unhex(value: String) = value.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    private fun bridgeArray(value: ByteArray): ReadableArray =
        Arguments.createArray().apply { value.forEach { pushInt(it.toInt() and 0xff) } }

    private fun await(call: (Promise) -> Unit): Any? {
        val done = CountDownLatch(1)
        var value: Any? = null
        var error: String? = null
        call(PromiseImpl(
            Callback { args -> value = args.firstOrNull(); done.countDown() },
            Callback { args -> error = args.firstOrNull().toString(); done.countDown() }))
        assertTrue("native call timed out", done.await(60, TimeUnit.SECONDS))
        error?.let { throw Rejected(it) }
        return value
    }

    private fun cases(vararg names: String): List<JSONObject> {
        val all = fixture.getJSONArray("cases")
        return (0 until all.length()).map { all.getJSONObject(it) }.filter { it.getString("name") in names }
            .also { assertEquals(names.size, it.size) }
    }

    /** decrypt() in StartForegroundService.js: legacy text and files payloads. */
    private fun libraryDecrypt(item: JSONObject, tag: ByteArray = bytes(item.getString("tag"))): ByteArray =
        (await { library.decrypt(item.getString("ciphertext"), key, hex(bytes(item.getString("nonce"))), hex(tag), false, it) }
            as String).toByteArray()

    /** cryptBinary() in StartForegroundService.js: CCB1 payloads. */
    private fun nativeCrypt(data: ByteArray, decrypt: Boolean, nonce: ByteArray, tag: ByteArray): Pair<ReadableMap, ByteArray> {
        val id = await { native.beginClipboardCipher(key, decrypt, bridgeArray(nonce), bridgeArray(tag), it) } as String
        for (offset in data.indices step 32768) {
            val chunk = data.copyOfRange(offset, minOf(offset + 32768, data.size))
            await { native.appendClipboardCipher(id, b64(chunk), it) }
        }
        val envelope = await { native.finishClipboardCipher(id, it) } as ReadableMap
        val output = ByteArrayOutputStream()
        while (true) {
            val chunk = await { native.readClipboardBytes(envelope.getString("id")!!, it) } as String
            if (chunk.isEmpty()) break
            output.write(bytes(chunk))
        }
        await { native.closeClipboardBytes(envelope.getString("id")!!, it) }
        return envelope to output.toByteArray()
    }

    private fun nativeDecrypt(item: JSONObject, tag: ByteArray = bytes(item.getString("tag"))) =
        nativeCrypt(bytes(item.getString("ciphertext")), true, bytes(item.getString("nonce")), tag).second

    private fun assertRejected(label: String, call: () -> Unit) {
        try { call() } catch (expected: Rejected) { return }
        fail("$label: tampered data was accepted")
    }

    private fun tampered(item: JSONObject) = bytes(item.getString("tag")).also { it[0] = (it[0].toInt() xor 1).toByte() }

    @Test
    fun derivesSameKeyAsDesktop() {
        val derived = await {
            Pbkdf2Module(react).derive(
                b64(fixture.getString("password").toByteArray()), b64(fixture.getString("kdf_salt").toByteArray()),
                fixture.getInt("hash_rounds"), 32, "sha256", it)
        } as String
        assertArrayEquals(bytes(key), bytes(derived))
    }

    @Test
    fun decryptsDesktopTextAndFiles() {
        for (item in cases("text", "files")) {
            assertArrayEquals(item.getString("name"), bytes(item.getString("plaintext")), libraryDecrypt(item))
            assertRejected("library/${item.getString("name")}") { libraryDecrypt(item, tampered(item)) }
        }
    }

    @Test
    fun decryptsDesktopBinary() {
        for (item in cases("text", "files", "binary")) {
            assertArrayEquals(item.getString("name"), bytes(item.getString("plaintext")), nativeDecrypt(item))
            assertRejected("native/${item.getString("name")}") { nativeDecrypt(item, tampered(item)) }
        }
    }

    /** Encrypts for the desktop, and records (without judging) how this Android handles old 16-byte nonces. */
    @Test
    fun encryptsForDesktopAndRecordsLegacyNonce() {
        val encrypted = JSONArray()
        for (item in cases("text", "files")) {
            val sealed = await { library.encrypt(String(bytes(item.getString("plaintext"))), false, key, it) } as ReadableMap
            encrypted.put(JSONObject().put("path", "library").put("name", item.getString("name"))
                .put("nonce", b64(unhex(sealed.getString("iv")!!))).put("tag", b64(unhex(sealed.getString("tag")!!)))
                .put("ciphertext", sealed.getString("content")))
        }
        for (item in cases("binary")) {
            val (sealed, content) = nativeCrypt(bytes(item.getString("plaintext")), false, ByteArray(0), ByteArray(0))
            encrypted.put(JSONObject().put("path", "native").put("name", "binary")
                .put("nonce", sealed.getString("nonce")).put("tag", sealed.getString("tag")).put("ciphertext", b64(content)))
        }
        val legacy = fixture.getJSONObject("legacy16")
        fun outcome(decrypt: (JSONObject) -> ByteArray): String = try {
            if (decrypt(legacy).contentEquals(bytes(legacy.getString("plaintext")))) "DECRYPTED" else "WRONG_PLAINTEXT"
        } catch (rejected: Rejected) { "REJECTED ${rejected.details.take(300)}" }

        // Which provider the platform picks for each nonce length, to explain the outcome above.
        fun provider(nonceBytes: Int): String = try {
            Cipher.getInstance("AES/GCM/NoPadding").apply {
                init(Cipher.DECRYPT_MODE, SecretKeySpec(bytes(key), "AES"), GCMParameterSpec(128, ByteArray(nonceBytes)))
            }.provider.name
        } catch (error: GeneralSecurityException) { error.toString() }

        File(app.filesDir, "gate1_android_output.json").writeText(JSONObject()
            .put("sdk", Build.VERSION.SDK_INT).put("encrypted", encrypted)
            .put("provider12", provider(12)).put("provider16", provider(16))
            .put("legacy16_library", outcome { libraryDecrypt(it) })
            .put("legacy16_native", outcome { nativeDecrypt(it) }).toString())
    }
}
