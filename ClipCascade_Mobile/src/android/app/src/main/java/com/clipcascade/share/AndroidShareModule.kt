package com.clipcascade.share

import android.net.Uri
import android.util.Base64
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
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.atomic.AtomicInteger

/** What the Share tab needs from the phone, see ShareTools.js. Bytes cross the bridge as Base64. */
class AndroidShareModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    private val worker = Executors.newSingleThreadExecutor { Thread(it, "Share").apply { isDaemon = true } }
    private val storage = AndroidStorage(context, AsyncStorageBridge(context), "share_part")
    private val ids = AtomicInteger()
    private val pairs = ConcurrentHashMap<Int, ShareCrypto.KeyPair>()
    private val ciphers = ConcurrentHashMap<Int, ShareCipher>()
    private val readers = ConcurrentHashMap<Int, ShareReader>()
    private val savers = ConcurrentHashMap<Int, ShareSaver>()

    override fun getName() = "ShareTools"

    override fun initialize() {
        worker.execute { storage.removeLeftover() }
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

    @ReactMethod
    fun openFile(address: String, name: String, size: Double, promise: Promise) = answer(promise) {
        val uri = Uri.parse(address)
        val length = size.toLong()
        ids.incrementAndGet().also {
            readers[it] = ShareReader(object : Source {
                override val name = name
                override val size = length
                override fun open() = context.contentResolver.openInputStream(uri) ?: throw IOException("No file")
            })
        }
    }

    @ReactMethod
    fun readFile(id: Int, offset: Double, length: Int, promise: Promise) =
        answer(promise) { text(known(readers, id).read(offset.toLong(), length)) }

    @ReactMethod
    fun closeFile(id: Int) = later { readers.remove(id)?.close() }

    /* Files that come */

    /** For the files of one transfer, [total] bytes together. */
    @ReactMethod
    fun openSaver(total: Double, promise: Promise) = answer(promise) {
        ids.incrementAndGet().also { savers[it] = ShareSaver(storage::open, total.toLong()) }
    }

    /** Answers with the folder. */
    @ReactMethod
    fun startSaving(id: Int, name: String, promise: Promise) =
        answer(promise) { known(savers, id).run { start(name); folder } }

    @ReactMethod
    fun save(id: Int, data: String, promise: Promise) = answer(promise) { known(savers, id).write(bytes(data)) }

    @ReactMethod
    fun endSaving(id: Int, promise: Promise) = answer(promise) { known(savers, id).end() }

    /** After the last file, and when it stops earlier. */
    @ReactMethod
    fun closeSaver(id: Int, promise: Promise) = answer(promise) { savers.remove(id)?.abort() }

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
        later {
            savers.values.forEach { it.abort() }
            readers.values.forEach { it.close() }
        }
        worker.shutdown()
        super.invalidate()
    }
}
