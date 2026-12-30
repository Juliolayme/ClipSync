package com.clipcascade.find

import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.GeneralSecurityException
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/** Something answers at the address of the server, but does not prove to be it. It gets nothing. */
internal class NotProven : IOException("Another device answers at the address of the server")

internal class Unreachable(cause: String) : IOException("The server does not answer ($cause)")

/**
 * Makes sure that a server is the one this app knows, before anything else goes there.
 *
 * The proof is for the address the app itself uses. A false server can pass the question on to the real one,
 * but gets the proof for the real one's address. See docs/v1/GROUP3.md, "Trying to break it".
 */
internal object ServerProof {
    private const val TIMEOUT_MS = 3000
    private const val MAX_ANSWER = 4096
    private val HOME_SERVER = Regex("http://((?:(?:25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)(?:\\.(?!:|$)|(?=:|$))){4})(?::([1-9]\\d{0,4}))?")
    private val HOME = Regex("10\\..*|192\\.168\\..*|172\\.(?:1[6-9]|2\\d|3[01])\\..*")

    /** The host of a server whose address can change by itself: a number at home, without https, a name or a path. */
    fun homeHost(url: String): String? {
        val (host, port) = HOME_SERVER.matchEntire(url.trim().trimEnd('/'))?.destructured ?: return null
        return host.takeIf { HOME.matches(it) && (port.ifEmpty { "80" }).toInt() <= 65535 }
    }

    /** The id that this answer proves for this address and nonce, or null. */
    fun provenId(answer: String, nonce: String, url: String): String? = try {
        val said = parseObject(answer)
        val key = decode(said.text("publicKey"))
        val id = Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256").digest(key))
        val publicKey = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(key)) as ECPublicKey
        val signed = Signature.getInstance("SHA256withECDSA").run {
            initVerify(publicKey)
            update("clipcascade server v1\n$nonce\n${withPort(url)}".toByteArray())
            verify(decode(said.text("signature")))
        }
        id.takeIf { signed && said.text("id") == id && publicKey.params.order.bitLength() == 256 }
    } catch (_: GeneralSecurityException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    } catch (_: ClassCastException) {
        null
    }

    private fun decode(text: String?): ByteArray = Base64.getUrlDecoder().decode(requireNotNull(text) { "Missing" })

    private fun withPort(url: String): String {
        val parts = URL(url)
        return "${parts.protocol}://${parts.host}:${if (parts.port == -1) parts.defaultPort else parts.port}"
    }

    /** The id of the server at this address, proven. Throws [NotProven] or [Unreachable]. */
    fun askWho(url: String, timeoutMs: Int = TIMEOUT_MS): String {
        val nonce = ServerSearch.newNonce()
        val until = System.nanoTime() + timeoutMs * 1_000_000L
        // The plain Java way has no cookies, unlike everything else in this app. And no detour to another address.
        val connection = URL("${url.trimEnd('/')}/server-identity?n=$nonce").openConnection() as HttpURLConnection
        val body = ByteArrayOutputStream()
        try {
            connection.connectTimeout = timeoutMs
            connection.readTimeout = timeoutMs
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.setRequestProperty("X-ClipCascade-Find", "1")
            connection.setRequestProperty("Accept-Encoding", "identity")
            val status = connection.responseCode
            if (status == 429 || status >= 500) throw Unreachable("HTTP $status")
            if (status == 200) connection.inputStream.use { stream ->
                val buffer = ByteArray(1024)
                while (body.size() <= MAX_ANSWER && System.nanoTime() < until) {
                    val count = stream.read(buffer)
                    if (count < 0) break
                    body.write(buffer, 0, count)
                }
            }
        } catch (error: Unreachable) {
            throw error
        } catch (error: java.net.ProtocolException) {
            throw NotProven()
        } catch (error: IOException) {
            throw Unreachable(error.javaClass.simpleName)
        } catch (error: RuntimeException) {
            throw NotProven() // What some versions of Android say to an answer that is no HTTP.
        } finally {
            connection.disconnect()
        }
        if (body.size() > MAX_ANSWER) throw NotProven()
        return provenId(body.toString("UTF-8"), nonce, url) ?: throw NotProven()
    }
}
