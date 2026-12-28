package com.clipcascade

import android.net.ConnectivityManager
import android.net.Uri
import android.util.Base64
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.security.cert.CertPathValidatorException
import java.security.cert.CertificateExpiredException
import java.security.cert.CertificateNotYetValidException
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException
import javax.net.ssl.SSLPeerUnverifiedException
import kotlin.concurrent.thread
import okhttp3.OkHttpClient
import okhttp3.Request

class ServerTlsModule(context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    override fun getName() = "ServerTlsModule"

    @ReactMethod
    fun importBundle(uri: String, promise: Promise) {
        try {
            val bytes = requireNotNull(reactApplicationContext.contentResolver.openInputStream(Uri.parse(uri))) {
                "Unable to open CA bundle."
            }.use { stream ->
                val output = java.io.ByteArrayOutputStream()
                val buffer = ByteArray(8192)
                while (true) {
                    val count = stream.read(buffer)
                    if (count == -1) break
                    require(output.size() + count <= 1024 * 1024) { "CA bundle exceeds 1 MiB." }
                    output.write(buffer, 0, count)
                }
                output.toByteArray()
            }
            val pem = ServerTls.certificates(bytes).joinToString("\n") { cert ->
                "-----BEGIN CERTIFICATE-----\n" +
                    Base64.encodeToString(cert.encoded, Base64.NO_WRAP).chunked(64).joinToString("\n") +
                    "\n-----END CERTIFICATE-----\n"
            }
            promise.resolve(pem)
        } catch (e: Exception) {
            promise.reject("CA_IMPORT_ERROR", "Cannot import CA bundle: ${e.message}", e)
        }
    }

    /**
     * Why a connection fails. fetch() reports every cause as "Network request
     * failed", so after such a failure the sign-in screen asks here.
     */
    @ReactMethod
    fun probe(serverUrl: String, promise: Promise) {
        thread(isDaemon = true, name = "ServerProbe") {
            promise.resolve(
                try {
                    val client = OkHttpClient.Builder().callTimeout(8, TimeUnit.SECONDS)
                        .also { ServerTls.applyTo(it) }.build()
                    client.newCall(Request.Builder().url("$serverUrl/ping").build()).execute().use { "ok" }
                } catch (error: Exception) {
                    connectionProblem(error)
                }
            )
        }
    }

    private fun connectionProblem(error: Exception): String {
        val causes = generateSequence(error as Throwable) { it.cause }.take(10).toList()
        return when {
            causes.any { it is CertificateExpiredException || it is CertificateNotYetValidException } -> "tlsExpired"
            causes.any { it is SSLPeerUnverifiedException } -> "tlsHostname"
            causes.any { it is CertPathValidatorException } -> "tlsUntrusted"
            // Conscrypt says this when the answer is plain HTTP.
            causes.any { it is SSLException && it.message.orEmpty().contains("TLS packet header") } -> "tlsNotSupported"
            causes.any { it is SSLException } -> "tlsOther"
            !isOnline() -> "offline"
            causes.any { it is UnknownHostException } -> "unknownHost"
            causes.any { it is ConnectException || it is NoRouteToHostException } -> "refused"
            causes.any { it is SocketTimeoutException || it is java.io.InterruptedIOException } -> "timeout"
            else -> "unreachable"
        }
    }

    // Any network counts: a home network without internet is fine here.
    private fun isOnline(): Boolean = try {
        reactApplicationContext.getSystemService(ConnectivityManager::class.java).activeNetwork != null
    } catch (_: SecurityException) {
        true // Unknown, so do not blame the phone's network.
    }

    @ReactMethod
    fun configure(serverUrl: String, pem: String, promise: Promise) {
        try {
            ServerTls.configure(serverUrl, pem)
            promise.resolve(null)
        } catch (e: Exception) {
            promise.reject("CA_CONFIG_ERROR", "Cannot configure server TLS: ${e.message}", e)
        }
    }
}
