package com.clipcascade.files

import android.annotation.SuppressLint
import android.content.Context
import android.net.wifi.WifiManager
import android.os.Build
import android.os.PowerManager
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import com.clipcascade.AsyncStorageBridge
import com.clipcascade.ProtectedStorage
import com.clipcascade.ServerRequests
import com.clipcascade.keys.AndroidAccountLogin
import java.io.IOException
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.Call
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString

/**
 * Sending files on this phone, from the start of sync to its end: the
 * connection to the server, and what the engine needs from Android.
 * Everything about the connection happens on one thread, [line].
 */
internal class AndroidFileSharing(
    private val context: Context, private val report: (JsonObject) -> Unit, private val hearPins: (String, JsonObject) -> Unit,
) : FileEngine.Host {
    private val saved = AsyncStorageBridge(context)
    private val files = AndroidStorage(context, saved)
    private val line = Executors.newSingleThreadScheduledExecutor { Thread(it, "FileSharing").apply { isDaemon = true } }
    /** Looked up each time, because it can move (find/HomeServer.kt). */
    private val server get() = saved.getValue("server_url").orEmpty().trim().trimEnd('/')
    private val client by lazy {
        // A connection that broke without a word is noticed after two of these.
        ServerRequests.client().readTimeout(20, TimeUnit.SECONDS).pingInterval(40, TimeUnit.SECONDS).followRedirects(false).build()
    }
    private val account = AndroidAccountLogin.login(saved)
    private val engine = FileEngine(this, if (account == null) sharedKey() else null, accountKey = account?.key)
    @Volatile private var connection: Connection? = null
    @Volatile private var question: Call? = null
    private var retry: ScheduledFuture<*>? = null
    private var wait = FIRST_WAIT
    private var toldName = ""
    private var renamed = false
    private var active = false

    /** Whether the server can do it: "unknown", "yes" or "no". */
    @Volatile private var support = "unknown"

    private fun sharedKey(): ByteArray? {
        if (saved.getValue("cipher_enabled") != "true") return null
        val key = Base64.decode(ProtectedStorage.read(saved, "hashed_password").orEmpty(), Base64.DEFAULT)
        check(key.size == 32) { "No encryption key" }
        return key
    }

    fun state() = JsonObject(engine.state() + ("support" to JsonPrimitive(support)))

    /** Connects now, also when the next try was to come later. */
    fun connectNow(isFirst: Boolean = false) = onLine {
        if (isFirst) files.removeLeftover()
        wait = FIRST_WAIT
        connect()
    }

    private val network = AndroidNetworkWatch(context, ::networkChanged).also { it.start() }

    /** What went over the old network is lost. Files that can go on do so over the new one. */
    private fun networkChanged(isThere: Boolean) {
        Log.i(TAG, if (isThere) "Another network" else "No network")
        engine.networkChanged()
        question?.cancel()
        onLine {
            // A device with an older app would lose its files. Its connection may still hold for a moment.
            if (!engine.holdsServer()) connection?.let {
                it.forget()
                it.close()
            }
            wait = FIRST_WAIT
            if (isThere) connect() else engine.changed()
        }
    }

    private fun onLine(task: () -> Unit) {
        try {
            line.execute(task)
        } catch (_: RejectedExecutionException) {
            // Sync has just stopped.
        }
    }

    private fun connect() {
        retry?.cancel(false)
        if (connection != null) return
        try {
            if (account != null) checkAccount(account.keyId)
            val limit = askServer()
            // It could do it a moment ago, so this is an error page on the way, or the end of the sign-in.
            if (limit == null && support == "yes") throw IOException("No answer")
            support = if (limit == null) "no" else "yes"
            engine.changed()
            if (limit == null) connectAfter(OLD_SERVER_WAIT) else connection = Connection(limit).also { it.open() }
        } catch (_: SignedOut) {
            Log.i(TAG, "Signed out")
            engine.signedOut()
            // The person has to sign in again, which starts all of this anew.
            wait = LONGEST_WAIT
            connectLater()
        } catch (error: Exception) {
            Log.i(TAG, "No connection for files yet (${error.javaClass.simpleName})")
            connectLater()
        }
    }

    private fun connectLater() {
        // Without a network there is nothing to try: Android tells when there is one.
        if (network.isOffline) wait = LONGEST_WAIT
        connectAfter(wait)
        wait = minOf(wait * 2, LONGEST_WAIT)
    }

    private fun connectAfter(seconds: Long) {
        if (!line.isShutdown) retry = line.schedule(::connect, seconds, TimeUnit.SECONDS)
    }

    private fun newQuestion() = client.newCall(ServerRequests.to("$server/file-sharing").build()).also { question = it }

    private class SignedOut : IOException()

    /** Before each connection: nothing goes to a server that has another key for the account, or none. */
    private fun checkAccount(keyId: String) = client.newCall(ServerRequests.to("$server/account-protection").build())
        .also { question = it }.execute().use { response ->
            if (support == "yes" && response.isRedirect && response.header("Location").orEmpty().substringBefore('?').endsWith("/login")) throw SignedOut()
            if (!response.isSuccessful) throw IOException("Status ${response.code}")
            val answer = try { parseObject(response.peekBody(MAX_ANSWER).string()) } catch (_: IllegalArgumentException) { throw IOException("No answer") }
            if (answer.number("v") != 2L || answer.text("keyId") != keyId) throw SignedOut()
        }

    /** How much the server passes on, or null for a server that does not know about files. */
    private fun askServer(): Long? = newQuestion().execute().use { response ->
        if (response.code >= 500 || response.code in listOf(401, 403, 408, 429)) throw IOException("Status ${response.code}")
        if (support == "yes" && response.isRedirect && response.header("Location").orEmpty().substringBefore('?').endsWith("/login")) throw SignedOut()
        // An older server sends an error or its sign-in page.
        val answer = try {
            if (response.isSuccessful) parseObject(response.peekBody(MAX_ANSWER).string()) else null
        } catch (_: IllegalArgumentException) {
            null
        }
        answer?.takeIf { it.number("version") == 1L }?.number("relayLimitBytes")
    }

    private inner class Connection(private val relayLimit: Long) : WebSocketListener(), Signal {
        @Volatile private var socket: WebSocket? = null
        private var openedAt = Long.MAX_VALUE
        @Volatile private var revoked = false

        fun open() {
            socket = client.newWebSocket(ServerRequests.to("$server/filesharing").build(), this)
        }

        fun close() {
            socket?.close(1000, null)
        }

        override fun send(text: String) = socket?.send(text) ?: false
        override fun send(frame: ByteArray) = socket?.send(frame.toByteString()) ?: false
        override fun waiting() = socket?.queueSize() ?: 0

        override fun onOpen(webSocket: WebSocket, response: Response) {
            socket = webSocket
            onLine {
                if (connection === this) {
                    Log.i(TAG, "Connected")
                    openedAt = SystemClock.elapsedRealtime()
                    toldName = deviceName()
                    engine.connected(this, toldName, relayLimit)
                }
            }
        }

        override fun onMessage(webSocket: WebSocket, text: String) = engine.received(this, text)
        override fun onMessage(webSocket: WebSocket, bytes: ByteString) = engine.received(this, bytes.toByteArray())
        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            revoked = reason == SESSION_ENDED
            webSocket.close(1000, null)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = ended()
        override fun onFailure(webSocket: WebSocket, error: Throwable, response: Response?) = ended()

        private fun ended() = onLine {
            if (connection === this) {
                forget()
                // A server that lets the phone in and out again must not be asked all the time.
                if (SystemClock.elapsedRealtime() - LONGEST_WAIT * 1000 > openedAt) wait = FIRST_WAIT
                // Find out at once whether this phone was signed out.
                if (revoked) connectAfter(0) else connectLater()
            }
        }

        fun forget() {
            connection = null
            engine.disconnected(this)
        }
    }

    private fun deviceName() = saved.getValue("file_device_name")?.trim()?.takeIf { it.isNotEmpty() } ?: Build.MODEL

    /** The name is told once for each connection. A new one must not end a transfer, so it waits for that. */
    fun rename() = onLine {
        renamed = deviceName() != toldName
        connectWithNewName()
    }

    private fun connectWithNewName() {
        val connection = connection ?: return
        if (!renamed || active) return
        renamed = false
        connection.forget()
        connection.close()
        connect()
    }

    fun send(deviceId: String, sources: List<Source>) = engine.send(deviceId, sources)
    fun sendFolders(deviceId: String, name: String, folders: Int, sources: List<Source>) = engine.sendFolders(deviceId, name, folders, sources)
    fun sendPins(deviceId: String, body: JsonObject) = engine.sendPins(deviceId, body)
    fun cancel(id: String) = engine.cancel(id)
    fun dismiss(id: String) = engine.dismiss(id)

    /** Returns when nothing is being sent or saved any more. */
    fun stop() {
        network.stop()
        line.shutdownNow()
        question?.cancel()
        line.awaitTermination(3, TimeUnit.SECONDS)
        // The other device is told before the connection closes.
        engine.close()
        connection?.close()
        support = "unknown"
        report(state())
    }

    /* For the engine */

    override fun mayReceive() = saved.getValue("receive_files") != "false"
    override fun storage() = files.open()
    override fun pins(from: String, body: JsonObject) = hearPins(from, body)
    override fun dropped(why: String) { Log.i(TAG, "A message was left out ($why)") }

    override fun renew() = onLine {
        connection?.let {
            it.forget()
            it.close()
        }
        connect()
    }

    override fun changed(state: JsonObject) = report(JsonObject(state + ("support" to JsonPrimitive(support))))

    private val processor = context.getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "ClipCascade:files").apply { setReferenceCounted(false) }

    @Suppress("DEPRECATION") // The mode that replaces it works only while the screen is on.
    private val wifi = context.applicationContext.getSystemService(WifiManager::class.java)
        ?.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "ClipCascade:files")?.apply { setReferenceCounted(false) }

    /** A transfer without movement ends by itself, and one that waits for the network after ten minutes, so this cannot stay on. */
    @SuppressLint("WakelockTimeout")
    override fun busy(on: Boolean) {
        if (on) {
            processor.acquire()
            wifi?.acquire()
        } else {
            wifi?.release()
            processor.release()
        }
        onLine {
            active = on
            connectWithNewName()
        }
    }

    private companion object {
        const val TAG = "FileSharing"
        const val FIRST_WAIT = 3L
        const val LONGEST_WAIT = 60L
        const val OLD_SERVER_WAIT = 600L
        const val MAX_ANSWER = 8192L

        // Why the server closes every connection of a device that is signed out.
        const val SESSION_ENDED = "Session revoked"
    }
}
