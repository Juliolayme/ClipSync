package com.clipcascade.share

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import com.clipcascade.ServerRequests
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.WritableMap
import com.oney.WebRTCModule.WebRTCModule
import java.io.IOException
import java.nio.ByteBuffer
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.webrtc.DataChannel
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription

/** A way to the other device or to the server. What arrives goes to [Listener], in order. */
internal interface AndroidShareLine {
    interface Listener {
        /** For ShareTools.js: open, closed, text, candidate, connection, channel. */
        fun say(what: String, fill: WritableMap.() -> Unit = {})
        fun received(bytes: ByteArray)
    }

    fun send(bytes: ByteArray)

    /** Bytes that are not on their way yet. */
    fun waiting(): Long
    fun close()
}

/** The WebSocket to the server, with the session of a signed-in person. */
internal class AndroidShareSocket(
    context: Context, url: String, private val listener: AndroidShareLine.Listener,
) : WebSocketListener(), AndroidShareLine {
    private val networks = context.getSystemService(ConnectivityManager::class.java)
    private val network: Network? = try {
        networks.activeNetwork
    } catch (_: SecurityException) {
        null // Some phones refuse to say.
    }
    @Volatile private var watch: ConnectivityManager.NetworkCallback? = null

    // Everything here is encrypted, and packing that only costs time on both sides.
    // The answer to a ping comes after what is on its way already, and on a slow network that can take a minute.
    private val socket = ServerRequests.client().readTimeout(0, TimeUnit.MILLISECONDS).pingInterval(2, TimeUnit.MINUTES)
        .followRedirects(false)
        .addInterceptor { it.proceed(it.request().newBuilder().removeHeader("Sec-WebSocket-Extensions").build()) }
        .build().newWebSocket(ServerRequests.to(url).build(), this)

    override fun send(bytes: ByteArray) {
        socket.send(bytes.toByteString())
    }

    fun send(text: String) {
        socket.send(text)
    }

    override fun waiting() = socket.queueSize()

    override fun close() {
        // What was said before still goes out.
        socket.close(1000, null)
    }

    override fun onOpen(webSocket: WebSocket, response: Response) {
        watch(webSocket)
        listener.say("open")
    }
    override fun onMessage(webSocket: WebSocket, text: String) = listener.say("text") { putString("text", text) }
    override fun onMessage(webSocket: WebSocket, bytes: ByteString) = listener.received(bytes.toByteArray())
    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
        webSocket.close(1000, null)
        listener.say("closed") { putInt("code", code) }
    }
    override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = stopWatching()
    override fun onFailure(webSocket: WebSocket, error: Throwable, response: Response?) {
        stopWatching()
        listener.say("closed") { putInt("code", 1006) }
    }

    /**
     * A line can stay silent when its network goes, and the next ping is far too late: the
     * server keeps the place of this phone beside the other device for a minute only.
     */
    private fun watch(webSocket: WebSocket) {
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onLost(lost: Network) {
                if (lost == network) webSocket.cancel()
            }
        }
        try {
            val any = NetworkRequest.Builder().removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN).build()
            networks.registerNetworkCallback(any, callback)
            watch = callback
        } catch (_: RuntimeException) {
            // Without it the pings notice, later.
        }
    }

    private fun stopWatching() {
        watch?.let { networks.unregisterNetworkCallback(it) }
        watch = null
    }
}

/**
 * A direct connection with one data channel, by the WebRTC that the app has
 * anyway. The JavaScript half of react-native-webrtc is left out, because it
 * turns every record into text.
 */
internal class AndroidSharePeer(
    factory: PeerConnectionFactory, stunUrl: String, private val listener: AndroidShareLine.Listener,
) : PeerConnection.Observer, AndroidShareLine {
    @Volatile private var channel: DataChannel? = null
    private val peer: PeerConnection

    init {
        val servers = if (stunUrl.isEmpty()) emptyList() else listOf(PeerConnection.IceServer.builder(stunUrl).createIceServer())
        val settings = PeerConnection.RTCConfiguration(servers)
        settings.sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
        peer = factory.createPeerConnection(settings, this) ?: throw IOException("No connection")
    }

    /* Descriptions. These wait for WebRTC, so not on one of its threads. */

    private class Answer : SdpObserver {
        val result = CompletableFuture<SessionDescription?>()
        override fun onCreateSuccess(description: SessionDescription) { result.complete(description) }
        override fun onSetSuccess() { result.complete(null) }
        override fun onCreateFailure(error: String?) { result.completeExceptionally(IOException(error)) }
        override fun onSetFailure(error: String?) { result.completeExceptionally(IOException(error)) }
    }

    private fun ask(question: (SdpObserver) -> Unit): SessionDescription? =
        Answer().also(question).result.get(10, TimeUnit.SECONDS)

    fun createOffer(): String = ask { peer.createOffer(it, MediaConstraints()) }!!.description
    fun createAnswer(): String = ask { peer.createAnswer(it, MediaConstraints()) }!!.description

    /** Answers with the description as WebRTC keeps it. */
    fun setLocal(type: String, sdp: String): String {
        ask { peer.setLocalDescription(it, SessionDescription(SessionDescription.Type.fromCanonicalForm(type), sdp)) }
        return peer.localDescription.description
    }

    fun setRemote(type: String, sdp: String) {
        ask { peer.setRemoteDescription(it, SessionDescription(SessionDescription.Type.fromCanonicalForm(type), sdp)) }
    }

    fun addCandidate(candidate: String, sdpMid: String?, line: Int) {
        peer.addIceCandidate(IceCandidate(sdpMid.orEmpty(), line, candidate))
    }

    /* The channel */

    fun createChannel(label: String) {
        use(peer.createDataChannel(label, DataChannel.Init().apply { ordered = true }))
    }

    private fun use(own: DataChannel) {
        channel = own
        own.registerObserver(object : DataChannel.Observer {
            override fun onBufferedAmountChange(sent: Long) = Unit
            override fun onStateChange() = tell(own.state())
            override fun onMessage(buffer: DataChannel.Buffer) {
                listener.received(ByteArray(buffer.data.remaining()).also { buffer.data.get(it) })
            }
        })
        // It may have opened before anybody was listening.
        tell(own.state())
    }

    private fun tell(state: DataChannel.State) {
        if (state == DataChannel.State.OPEN) listener.say("open")
        if (state == DataChannel.State.CLOSED) listener.say("closed")
    }

    override fun send(bytes: ByteArray) {
        channel?.send(DataChannel.Buffer(ByteBuffer.wrap(bytes), true))
    }

    override fun waiting() = channel?.bufferedAmount() ?: 0

    override fun close() {
        channel?.let {
            it.unregisterObserver()
            it.close()
            it.dispose()
        }
        channel = null
        peer.dispose()
    }

    /* What WebRTC says, on a thread of its own */

    override fun onIceCandidate(candidate: IceCandidate) = listener.say("candidate") {
        putString("candidate", candidate.sdp)
        putString("sdpMid", candidate.sdpMid)
        putInt("sdpMLineIndex", candidate.sdpMLineIndex)
    }
    override fun onConnectionChange(state: PeerConnection.PeerConnectionState) =
        listener.say("connection") { putString("state", state.name.lowercase()) }
    override fun onDataChannel(channel: DataChannel) {
        listener.say("channel") { putString("label", channel.label()) }
        use(channel)
    }

    override fun onSignalingChange(state: PeerConnection.SignalingState?) = Unit
    override fun onIceConnectionChange(state: PeerConnection.IceConnectionState?) = Unit
    override fun onIceConnectionReceivingChange(receiving: Boolean) = Unit
    override fun onIceGatheringChange(state: PeerConnection.IceGatheringState?) = Unit
    override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>?) = Unit
    override fun onAddStream(stream: MediaStream?) = Unit
    override fun onRemoveStream(stream: MediaStream?) = Unit
    override fun onRenegotiationNeeded() = Unit

    companion object {
        /** Kept, because making one is slow. */
        private var factory: PeerConnectionFactory? = null

        @Synchronized
        fun factory(context: ReactApplicationContext): PeerConnectionFactory = factory ?: run {
            // It sets WebRTC up for the whole app when it is made.
            requireNotNull(context.getNativeModule(WebRTCModule::class.java)) { "No WebRTC" }
            PeerConnectionFactory.builder().createPeerConnectionFactory().also { factory = it }
        }
    }
}
