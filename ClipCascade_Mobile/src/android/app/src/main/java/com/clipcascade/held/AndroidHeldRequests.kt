package com.clipcascade.held

import com.clipcascade.ServerRequests
import java.io.IOException
import java.io.InputStream
import java.util.concurrent.TimeUnit
import okhttp3.Call
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.RequestBody
import okio.BufferedSink

/** [server] is looked up each time, because it can move (find/HomeServer.kt). [client] follows no redirect. */
internal class AndroidHeldRequests(client: OkHttpClient, private val server: () -> String) : HeldRequests {
    // The server gives a request two minutes.
    private val client = client.newBuilder().readTimeout(60, TimeUnit.SECONDS).callTimeout(130, TimeUnit.SECONDS).build()
    @Volatile private var call: Call? = null

    override fun <T> ask(request: HeldRequest, read: (Int, InputStream) -> T): T {
        val type = if (request.isContent) CONTENT else JSON
        val asked = ServerRequests.to(server() + request.path).method(request.method, request.body?.let { Body(it, type) })
        request.token?.let { asked.header("X-CSRF-TOKEN", it) }
        return client.newCall(asked.build()).also { call = it }.execute().use { response ->
            read(response.code, response.body?.byteStream() ?: throw IOException("No answer"))
        }
    }

    override fun cancel() {
        call?.cancel()
    }

    private class Body(private val parts: List<ByteArray>, private val type: MediaType) : RequestBody() {
        override fun contentType() = type
        override fun contentLength() = parts.sumOf { it.size.toLong() }
        override fun writeTo(sink: BufferedSink) = parts.forEach { sink.write(it) }
    }

    private companion object {
        val JSON = "application/json".toMediaType()
        val CONTENT = "application/octet-stream".toMediaType()
    }
}
