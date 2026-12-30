package com.clipcascade.share

import android.net.Uri
import android.net.wifi.WifiManager
import android.provider.DocumentsContract
import android.system.Os
import android.system.OsConstants
import android.util.Base64
import android.util.Log
import com.clipcascade.AsyncStorageBridge
import com.clipcascade.files.AndroidStorage
import com.clipcascade.files.Failure
import com.clipcascade.files.FileCrypto
import com.clipcascade.files.Outcome
import com.clipcascade.files.Source
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.ReadableArray
import com.facebook.react.bridge.WritableMap
import com.facebook.react.modules.core.DeviceEventManagerModule
import java.io.FileInputStream
import java.io.IOException
import java.io.InputStream
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong
import kotlin.concurrent.thread

/**
 * What the Share tab needs from the phone, see ShareTools.js. Short messages
 * cross the bridge as Base64, pieces of files only as numbers.
 */
class AndroidShareModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    private val worker = Executors.newSingleThreadExecutor { Thread(it, "Share").apply { isDaemon = true } }
    private val saved = AsyncStorageBridge(context)
    private val storage = AndroidStorage(context, saved, PART_KEY)
    private val folders = AndroidShareFolders(context, saved, storage, PART_KEY)
    private val network = AndroidShareNetwork(context) { if (lines.isNotEmpty()) tell("SHARE_NETWORK", null) }
    private val ids = AtomicInteger()
    private val pairs = ConcurrentHashMap<Int, ShareCrypto.KeyPair>()
    private val ciphers = ConcurrentHashMap<Int, ShareCipher>()
    private val readers = ConcurrentHashMap<Int, ShareReader>()
    private val savers = ConcurrentHashMap<Int, ShareSaver>()
    private val records = ShareRecords()
    private val lines = ConcurrentHashMap<Int, Line>()

    override fun getName() = "ShareTools"

    override fun initialize() {
        worker.execute { storage.removeLeftover() }
        network.start()
    }

    private fun tell(event: String, what: WritableMap?) {
        if (context.hasActiveReactInstance()) context.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit(event, what)
    }

    private fun bytes(text: String): ByteArray = Base64.decode(text, Base64.NO_WRAP)
    private fun text(bytes: ByteArray): String = Base64.encodeToString(bytes, Base64.NO_WRAP)

    /** One after the other. What went wrong stays here, only its kind goes on. */
    private fun answer(promise: Promise, work: () -> Any?) {
        try {
            worker.execute {
                try {
                    promise.resolve(work().takeIf { it != Unit })
                } catch (error: Exception) {
                    val full = (error as? Failure)?.outcome == Outcome.NO_SPACE
                    promise.reject(if (full) "SPACE" else "SHARE_FAILED", error.javaClass.simpleName)
                }
            }
        } catch (_: RejectedExecutionException) {
            promise.reject("SHARE_FAILED", "The app is closing")
        }
    }

    @Suppress("DEPRECATION") // The mode that replaces it works only while the screen is on.
    private val wifi = context.applicationContext.getSystemService(WifiManager::class.java)
        ?.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "ClipCascade:share")?.apply { setReferenceCounted(false) }

    /** Full speed while files are on their way, also when the screen is off. */
    private fun filesChanged() {
        if (readers.isEmpty() && savers.isEmpty()) wifi?.release() else wifi?.acquire()
    }

    private fun <T> known(all: Map<Int, T>, id: Int): T = all[id] ?: throw IOException("Over already")

    /* Cryptography */

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun randomSync(length: Int): String = text(FileCrypto.randomBytes(length))

    @ReactMethod
    fun sha256(input: String, promise: Promise) = answer(promise) { text(ShareCrypto.sha256(bytes(input))) }

    @ReactMethod
    fun hkdf(input: String, salt: String, info: String, length: Int, promise: Promise) =
        answer(promise) { text(ShareCrypto.hkdf(bytes(input), bytes(salt), info, length)) }

    /** {id, publicKey} */
    @ReactMethod
    fun newKeyPair(promise: Promise) = answer(promise) {
        val pair = ShareCrypto.newKeyPair()
        val id = ids.incrementAndGet()
        pairs[id] = pair
        Arguments.createMap().apply {
            putInt("id", id)
            putString("publicKey", text(pair.publicKey))
        }
    }

    @ReactMethod
    fun agree(id: Int, publicKey: String, promise: Promise) = answer(promise) { text(known(pairs, id).agree(bytes(publicKey))) }

    @ReactMethod
    fun newCipher(key: String, promise: Promise) = answer(promise) {
        ids.incrementAndGet().also { ciphers[it] = ShareCipher(bytes(key)) }
    }

    @ReactMethod
    fun seal(id: Int, nonce: String, plain: String, promise: Promise) =
        answer(promise) { text(known(ciphers, id).seal(bytes(nonce), bytes(plain))) }

    @ReactMethod
    fun open(id: Int, nonce: String, sealed: String, promise: Promise) =
        answer(promise) { text(known(ciphers, id).open(bytes(nonce), bytes(sealed))) }

    /** The keys of a meeting that is over. */
    @ReactMethod
    fun forgetKeys(gone: ReadableArray) = later {
        for (index in 0 until gone.size()) {
            pairs.remove(gone.getInt(index))
            ciphers.remove(gone.getInt(index))
        }
    }

    private fun later(work: () -> Unit) {
        try {
            worker.execute { runCatching(work) }
        } catch (_: RejectedExecutionException) {
            // The app is closing, and all of this with it.
        }
    }

    /* Files to send */

    /**
     * {name, leftOut, files: [address, path, size, address, …]} of a folder that was picked. Off the worker, because
     * a slow memory card must not hold up what two devices say to each other.
     */
    @ReactMethod
    fun listFolder(address: String, limit: Int, promise: Promise) {
        thread(name = "ShareFolder", isDaemon = true) {
            try {
                val tree = Uri.parse(address)
                val (name, found) = listTree(context.contentResolver, tree, limit)
                val files = Arguments.createArray()
                for (file in found.files) {
                    files.pushString(DocumentsContract.buildDocumentUriUsingTree(tree, file.id).toString())
                    files.pushString(file.path)
                    files.pushDouble(file.size.toDouble())
                }
                promise.resolve(Arguments.createMap().apply {
                    putString("name", name)
                    putInt("leftOut", found.leftOut)
                    putArray("files", files)
                })
            } catch (error: Exception) {
                promise.reject("SHARE_FAILED", error.javaClass.simpleName)
            }
        }
    }

    @ReactMethod
    fun openFile(address: String, name: String, size: Double, promise: Promise) = answer(promise) {
        val uri = Uri.parse(address)
        val length = size.toLong()
        ids.incrementAndGet().also {
            readers[it] = ShareReader(object : Source {
                override val name = name
                override val size = length
                override fun open() = context.contentResolver.openInputStream(uri) ?: throw IOException("No file")
            }, ::stampOf)
            filesChanged()
        }
    }

    /** What changes when somebody writes to the file. Some apps only give a pipe, and then nothing can be said. */
    private fun stampOf(input: InputStream): Any? = (input as? FileInputStream)?.let {
        val about = Os.fstat(it.fd)
        if (OsConstants.S_ISREG(about.st_mode)) listOf(about.st_dev, about.st_ino, about.st_size, about.st_mtime) else null
    }

    /** Answers with the number under which the piece waits for sendPiece(). */
    @ReactMethod
    fun readFile(id: Int, offset: Double, length: Int, promise: Promise) =
        answer(promise) { records.hold(known(readers, id).read(offset.toLong(), length)) }

    @ReactMethod
    fun closeFile(id: Int) = later {
        readers.remove(id)?.close()
        filesChanged()
    }

    /* Files that come */

    /** For the files of one transfer, [total] bytes together. */
    @ReactMethod
    fun openSaver(total: Double, promise: Promise) = answer(promise) {
        ids.incrementAndGet().also {
            savers[it] = ShareSaver(folders::open, total.toLong())
            filesChanged()
        }
    }

    /** [path]: a name, or where the file lies in a folder. Answers with the folder, see AndroidStorage. */
    @ReactMethod
    fun startSaving(id: Int, path: String, promise: Promise) =
        answer(promise) { known(savers, id).run { start(path); folder } }

    /** The data of a record that has arrived. */
    @ReactMethod
    fun save(id: Int, record: Int, promise: Promise) = answer(promise) {
        val bytes = records.take(record)
        known(savers, id).write(bytes, ShareRecord.HEAD, bytes.size - ShareRecord.HEAD)
    }

    @ReactMethod
    fun endSaving(id: Int, promise: Promise) = answer(promise) { known(savers, id).end() }

    /** After the last file, and when it stops earlier. */
    @ReactMethod
    fun closeSaver(id: Int, promise: Promise) = answer(promise) {
        savers.remove(id)?.abort()
        filesChanged()
    }

    /** Pieces and records that nobody needs any more. */
    @ReactMethod
    fun drop(numbers: ReadableArray) = later { for (index in 0 until numbers.size()) records.drop(numbers.getInt(index)) }

    /* The ways to the server and to the other device. Their numbers come from ShareTools.js. */

    private inner class Line(private val id: Int, private val isSealed: Boolean) : AndroidShareLine.Listener {
        lateinit var way: AndroidShareLine
        val sent = AtomicLong()

        override fun say(what: String, fill: WritableMap.() -> Unit) {
            if (!context.hasActiveReactInstance()) return
            tell("SHARE_LINE", Arguments.createMap().apply(fill).apply {
                putInt("line", id)
                putString("what", what)
            })
        }

        override fun received(bytes: ByteArray) {
            if (!lines.containsKey(id)) return
            if (!isSealed && !ShareRecord.isData(bytes)) {
                say("bytes") { putString("bytes", text(bytes)) }
                return
            }
            val number = try { records.hold(bytes) } catch (_: IOException) { return closeLine(id) }
            say(if (isSealed) "sealed" else "data") {
                putInt("record", number)
                putInt("length", bytes.size)
                if (!isSealed) putDouble("transfer", ShareRecord.transfer(bytes).toDouble())
            }
        }
    }

    /** When it cannot be made, that is the same as when it breaks at once. */
    private fun open(id: Int, isSealed: Boolean, make: (Line) -> AndroidShareLine) = later {
        val line = Line(id, isSealed)
        lines[id] = line
        try {
            line.way = make(line)
        } catch (error: Exception) {
            lines.remove(id)
            Log.i("Share", "No connection (${error.javaClass.simpleName})")
            line.say("closed") { putInt("code", 1006) }
        }
    }

    @ReactMethod
    fun openSocket(id: Int, url: String) = open(id, isSealed = true) { AndroidShareSocket(context, url, it) }

    @ReactMethod
    fun openPeer(id: Int, stunUrl: String) =
        open(id, isSealed = false) { AndroidSharePeer(AndroidSharePeer.factory(context), stunUrl, it) }

    private fun peer(id: Int) = known(lines, id).way as AndroidSharePeer

    @ReactMethod
    fun createChannel(id: Int, label: String) = later { peer(id).createChannel(label) }

    @ReactMethod
    fun createOffer(id: Int, promise: Promise) = answer(promise) { peer(id).createOffer() }

    @ReactMethod
    fun createAnswer(id: Int, promise: Promise) = answer(promise) { peer(id).createAnswer() }

    @ReactMethod
    fun setLocal(id: Int, type: String, sdp: String, promise: Promise) = answer(promise) { peer(id).setLocal(type, sdp) }

    @ReactMethod
    fun setRemote(id: Int, type: String, sdp: String, promise: Promise) = answer(promise) { peer(id).setRemote(type, sdp) }

    @ReactMethod
    fun addCandidate(id: Int, candidate: String, sdpMid: String?, line: Int, promise: Promise) =
        answer(promise) { peer(id).addCandidate(candidate, sdpMid, line) }

    @ReactMethod
    fun sendText(id: Int, text: String) = later { (known(lines, id).way as AndroidShareSocket).send(text) }

    @ReactMethod
    fun sendBytes(id: Int, data: String) = later { known(lines, id).run { bytes(data).let { way.send(it); sent.addAndGet(it.size.toLong()) } } }

    /**
     * A record with [length] bytes of the piece that readFile() has read. Sealed
     * with the cipher, unless that is 0. Piece 0 stands for one that was dropped
     * while the record was on its way here; nobody looks at that record any more,
     * but the other device counts it.
     */
    @ReactMethod
    fun sendPiece(id: Int, cipher: Int, nonce: String, transfer: Double, piece: Int, start: Int, length: Int) = later {
        val line = known(lines, id)
        try {
            val record = ShareRecord.data(transfer.toLong(), if (piece == 0) ByteArray(length) else records.look(piece), start, length)
            val ready = if (cipher == 0) record else known(ciphers, cipher).seal(bytes(nonce), record)
            line.way.send(ready)
            line.sent.addAndGet(ready.size.toLong())
        } catch (error: Exception) {
            // The other device could not make sense of what follows.
            close(id)
        }
    }

    /** What waits here, less what was sent so far. ShareTools.js knows how much it has given. */
    @ReactMethod(isBlockingSynchronousMethod = true)
    fun getWaitingSync(id: Int): Double = lines[id]?.let { line -> (line.way.waiting() - line.sent.get()).toDouble() } ?: 0.0

    /**
     * Opens a record that has come through the server: {bytes}, or {transfer,
     * length} for data, which then waits under the same number for save().
     */
    @ReactMethod
    fun openRecord(cipher: Int, nonce: String, record: Int, promise: Promise) = answer(promise) {
        val plain = known(ciphers, cipher).open(bytes(nonce), records.look(record))
        Arguments.createMap().apply {
            if (ShareRecord.isData(plain)) {
                records.replace(record, plain)
                putDouble("transfer", ShareRecord.transfer(plain).toDouble())
                putInt("length", plain.size)
            } else {
                records.drop(record)
                putString("bytes", text(plain))
            }
        }
    }

    private fun close(id: Int) {
        lines.remove(id)?.let {
            it.say("closed") { putInt("code", 1006) }
            runCatching { it.way.close() }
        }
    }

    @ReactMethod
    fun closeLine(id: Int) = later { close(id) }

    /* Staying awake in the background */

    /**
     * Keeps the app running while two devices are connected. Fails when Android does not allow it now.
     * [isRunning]: only the words change.
     */
    @ReactMethod
    fun stay(isRunning: Boolean, title: String, text: String, end: String, promise: Promise) {
        try {
            if (isRunning) AndroidShareService.change(context, title, text, end)
            else AndroidShareService.start(context, title, text, end)
            promise.resolve(null)
        } catch (error: Exception) {
            promise.reject("NOT_ALLOWED", error.javaClass.simpleName)
        }
    }

    override fun invalidate() {
        network.stop()
        later {
            savers.values.forEach { it.abort() }
            readers.values.forEach { it.close() }
            wifi?.release()
            lines.keys.toList().forEach(::close)
        }
        worker.shutdown()
        super.invalidate()
    }

    private companion object {
        const val PART_KEY = "share_part"
    }
}
