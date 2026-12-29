package com.clipcascade.link

import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod

/** Signing in with a code from the computer: the code that was opened, and its keys. See LinkSession.js. */
class AndroidLinkModule(context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    override fun getName() = "DeviceLink"

    @ReactMethod
    fun take(promise: Promise) = promise.resolve(PendingLink.take())

    @ReactMethod
    fun start(secret: String, promise: Promise) = answer(promise) { LinkCrypto.start(secret).toString() }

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
