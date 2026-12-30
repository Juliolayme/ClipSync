package com.clipcascade

import com.facebook.react.modules.network.ForwardingCookieHandler
import java.util.concurrent.TimeUnit
import okhttp3.OkHttpClient
import okhttp3.Request

/** Native connections to the server, with the app's certificates and the session of the signed-in person. */
internal object ServerRequests {
    private val cookies = ForwardingCookieHandler()

    fun client(): OkHttpClient.Builder = OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        // What a WebSocket sends is encrypted or an archive, so compressing it saves little. And when a connection breaks
        // in the middle of it, OkHttp goes on with a compressor that is closed already, which ends the whole app.
        .minWebSocketMessageToCompress(Long.MAX_VALUE)
        .also(ServerTls::applyTo)

    fun to(url: String): Request.Builder {
        val request = Request.Builder().url(url)
        val address = request.build().url
        cookies.get(address.toUri(), emptyMap()).forEach { (key, values) ->
            if (key.equals("Cookie", true)) request.addHeader("Cookie", values.joinToString("; "))
        }
        val origin = address.newBuilder().username("").password("").encodedPath("/")
            .query(null).fragment(null).build().toString().removeSuffix("/")
        return request.header("Origin", origin)
    }
}
