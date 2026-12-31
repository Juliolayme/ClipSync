package com.clipcascade.keys

import android.os.SystemClock
import android.util.Base64
import android.util.Log
import com.clipcascade.AsyncStorageBridge
import com.clipcascade.ProtectedStorage
import com.clipcascade.ServerRequests
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.ReadableMap
import com.facebook.react.modules.network.ForwardingCookieHandler
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody

/**
 * The account's key for AccountSignIn.js, AccountMove.js and the sync service, docs/v1/KEYS.md. A password comes in
 * once, in Base64 of UTF-8, so that no sign gets lost on the way. M and the key never go back.
 */
class AndroidAccountKeyModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    private val threads = Executors.newCachedThreadPool { Thread(it, "AccountKey").apply { isDaemon = true } }
    private val saved by lazy { AsyncStorageBridge(context) }
    private val rules by lazy {
        NewPassword(NewPassword.common(context.assets.open("common_passwords.txt").use { it.readBytes().decodeToString() }))
    }

    override fun getName() = "AccountKey"

    // The message of an error could repeat what was given, so only its kind goes on.
    private fun answer(promise: Promise, code: String = "ACCOUNT_KEY", task: () -> Any?) = threads.execute {
        try {
            promise.resolve(task())
        } catch (error: Exception) {
            promise.reject(code, "The account's key cannot be used (${error.javaClass.simpleName})")
        }
    }

    private fun text(password: String) = Base64.decode(password, Base64.NO_WRAP).decodeToString()

    /** Works out M. Without a salt the password is a new one. Answers with {id, proof, salt, rounds}. */
    @ReactMethod
    fun stretch(password: String, salt: String?, rounds: Double, promise: Promise) = answer(promise) {
        val since = SystemClock.elapsedRealtime()
        val result = work.password(text(password), salt, rounds.toLong())
        Log.i(TAG, "A key from a password took ${SystemClock.elapsedRealtime() - since} ms")
        buildJsonObject {
            put("id", result.id)
            put("proof", result.proof)
            put("salt", result.salt)
            put("rounds", result.rounds)
        }.toString()
    }

    /** {keyId, wrapped} of a new key for the account. */
    @ReactMethod
    fun makeKey(id: String, promise: Promise) = answer(promise) {
        val box = work.makeKey(id)
        buildJsonObject {
            put("keyId", box.keyId)
            put("wrapped", box.wrapped)
        }.toString()
    }

    /** Whether the box opens and has the key with this name. */
    @ReactMethod
    fun openBox(id: String, keyId: String, wrapped: String, promise: Promise) = answer(promise) { work.openBox(id, keyId, wrapped) }

    /** Saves the key as the login of this phone, in place of the older one. */
    @ReactMethod
    fun keep(id: String, promise: Promise) = answer(promise) {
        AndroidAccountLogin.keep(saved, work.key(id))
        work.forget(id)
        null
    }

    @ReactMethod
    fun forget(id: String) = work.forget(id)

    /** Rejects when Android can no longer decrypt it, like after a move to a new phone. */
    @ReactMethod
    fun hasKey(promise: Promise) = answer(promise) { !ProtectedStorage.read(saved, ProtectedStorage.ACCOUNT_KEY).isNullOrEmpty() }

    /** The login has ended. Its name stays, see ProtectedStorage. */
    @ReactMethod
    fun forgetKey(promise: Promise) = answer(promise) {
        AndroidSealedLines.closeAll()
        ProtectedStorage.write(saved, ProtectedStorage.ACCOUNT_KEY, "")
        null
    }

    /** {refused, warned} for a new password. */
    @ReactMethod
    fun check(password: String, promise: Promise) = answer(promise) {
        val typed = text(password)
        buildJsonObject {
            put("refused", rules.refused(typed)?.let(::JsonPrimitive) ?: JsonNull)
            put("warned", NewPassword.warned(typed))
        }.toString()
    }

    @ReactMethod
    fun generate(promise: Promise) = answer(promise) { NewPassword.generate() }

    /** What this phone calls itself on a new connection of the sync service. */
    @ReactMethod
    fun openLine(promise: Promise) = answer(promise) {
        AndroidSealedLines.open(checkNotNull(AndroidAccountLogin.login(saved)) { "Not such an account" }.key)
    }

    @ReactMethod
    fun closeLine(name: String) = AndroidSealedLines.close(name)

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun isLineFullSync(name: String): Boolean = runCatching { AndroidSealedLines.get(name).isFull }.getOrDefault(false)

    /**
     * One request that follows no redirect: {status, location, body}. fetch() follows them all, and here it matters
     * where an answer came from. Rejects with NO_ANSWER.
     */
    @ReactMethod
    fun request(method: String, url: String, headers: ReadableMap, body: String?, timeoutMs: Double, promise: Promise) =
        answer(promise, "NO_ANSWER") {
            val limit = timeoutMs.toLong()
            val client = ServerRequests.client().followRedirects(false).followSslRedirects(false)
                .readTimeout(limit, TimeUnit.MILLISECONDS).callTimeout(limit, TimeUnit.MILLISECONDS).build()
            val request = ServerRequests.to(url).method(method, body?.toByteArray()?.toRequestBody("application/json".toMediaType()))
            headers.toHashMap().forEach { (name, value) -> request.header(name, value.toString()) }
            client.newCall(request.build()).execute().use { response ->
                cookies.put(response.request.url.toUri(), response.headers.toMultimap())
                Arguments.createMap().apply {
                    putInt("status", response.code)
                    putString("location", response.header("Location"))
                    putString("body", response.peekBody(MAX_ANSWER).string())
                }
            }
        }

    override fun invalidate() {
        threads.shutdown()
        super.invalidate()
    }

    companion object {
        private const val TAG = "AccountKey"
        private const val MAX_ANSWER = 64L * 1024
        private val cookies = ForwardingCookieHandler()

        /** Also for the box of a scanned code. */
        internal val work = KeyWork()
    }
}
