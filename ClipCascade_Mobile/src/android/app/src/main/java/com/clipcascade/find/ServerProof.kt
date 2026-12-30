package com.clipcascade.find

import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import java.net.SocketTimeoutException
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
    private const val MAX_ANSWER = 8192
    private val STATUS = Regex("^HTTP/1\\.[01] (\\d{3})\\b")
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
        return "${parts.protocol}://${parts.host}:${if (parts.port == -1) 80 else parts.port}"
    }

    /** The id of the server at this address, proven. Throws [NotProven] or [Unreachable]. No cookies, and no detour to another address. */
    fun askWho(url: String, timeoutMs: Int = TIMEOUT_MS): String {
        val nonce = ServerSearch.newNonce()
        val address = URL(url)
        val (status, text) = fetch(address.host, if (address.port == -1) 80 else address.port, "/server-identity?n=$nonce", timeoutMs)
        if (status == 429 || status >= 500) throw Unreachable("HTTP $status")
        return (if (status == 200) provenId(text, nonce, url) else null) ?: throw NotProven()
    }

    /**
     * The status and the text at an address. Three seconds and some kilobytes at most, whatever comes.
     *
     * Not with HttpURLConnection: its time limit begins anew with every byte and it takes headers without an end, so a
     * stranger could hold the app for days or fill its memory. HTTP/1.0 is answered in one piece.
     */
    private fun fetch(host: String, port: Int, path: String, timeoutMs: Int): Pair<Int, String> {
        val until = System.nanoTime() + timeoutMs * 1_000_000L
        val bytes = ByteArrayOutputStream()
        var tooSlow = false
        try {
            Socket().use { socket ->
                socket.connect(InetSocketAddress(host, port), timeoutMs)
                val asked = "GET $path HTTP/1.0\r\nHost: $host:$port\r\nX-ClipCascade-Find: 1\r\nConnection: close\r\n\r\n"
                socket.getOutputStream().write(asked.toByteArray(Charsets.US_ASCII))
                val buffer = ByteArray(4096)
                while (bytes.size() <= MAX_ANSWER) {
                    socket.soTimeout = maxOf(1, ((until - System.nanoTime()) / 1_000_000).toInt())
                    val count = socket.getInputStream().read(buffer)
                    if (count < 0) break
                    bytes.write(buffer, 0, count)
                }
            }
        } catch (_: SocketTimeoutException) {
            tooSlow = true
        } catch (error: IOException) {
            throw Unreachable(error.javaClass.simpleName)
        }
        val answer = bytes.toString("ISO-8859-1") // What counts in it is ASCII.
        val end = answer.indexOf("\r\n\r\n")
        if (end < 0 && bytes.size() <= MAX_ANSWER) throw Unreachable(if (tooSlow) "too slow" else "it hung up")
        val status = STATUS.find(answer)?.groupValues?.get(1)?.toInt() ?: 0
        return status to if (end < 0) "" else answer.substring(end + 4)
    }
}
