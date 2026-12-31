package com.clipcascade.link

import com.clipcascade.keys.AndroidAccountKeyModule
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Signing in with a code from the computer: the code that was opened, and its keys. See LinkSession.js. */
class AndroidLinkModule(context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    override fun getName() = "DeviceLink"

    @ReactMethod
    fun take(promise: Promise) = promise.resolve(PendingLink.take())

    /** The latest one. The ticket that the server has goes with the key that the computer has seen. */
    @Volatile private var asking: LinkCrypto.Asking? = null

    @ReactMethod
    fun start(secret: String, promise: Promise) =
        answer(promise) { LinkCrypto.start(secret).also { asking = it }.toJson().toString() }

    /** Content v 2. Answers with {username, keyId, id}: the key itself stays here, `id` is for the module AccountKey. */
    @ReactMethod
    fun openAccountBox(secret: String, ticket: String, publicKey: String, box: String, promise: Promise) = answer(promise) {
        val pair = requireNotNull(asking?.takeIf { it.ticket == ticket }) { "Another ticket" }.pair
        asking = null
        val account = LinkCrypto.openBox(secret, pair, publicKey, box)
        buildJsonObject {
            put("username", account.username)
            put("keyId", account.keyId)
            put("id", AndroidAccountKeyModule.work.scanned(account.key))
        }.toString()
    }

    @ReactMethod
    fun openBox(secret: String, box: String, promise: Promise) =
        answer(promise) { LinkCrypto.openBox(secret, box).toString() }

    // The cause stays here, because its message could repeat a part of the box.
    private fun answer(promise: Promise, work: () -> String) {
        try {
            promise.resolve(work())
        } catch (error: Exception) {
            promise.reject("LINK_UNREADABLE", "The code cannot be used (${error.javaClass.simpleName})")
        }
    }
}
