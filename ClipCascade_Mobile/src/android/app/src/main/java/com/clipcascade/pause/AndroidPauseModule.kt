package com.clipcascade.pause

import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.modules.core.DeviceEventManagerModule
import org.json.JSONObject

/** JavaScript access to [AndroidSyncPause], used by Pause.js. Every change is announced as SYNC_PAUSE. */
class AndroidPauseModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    override fun getName() = "SyncPause"

    /** `left` in milliseconds is 0 when sync is not paused and -1 when the pause has no end. */
    @ReactMethod(isBlockingSynchronousMethod = true)
    fun getStateSync(): String {
        val state = AndroidSyncPause.state(context)
        return JSONObject()
            .put("paused", state.paused)
            .put("left", if (state.left == Pause.NO_END) -1L else maxOf(0L, state.left))
            .put("until", state.until)
            .put("kept", state.kept)
            .put("lost", state.lost)
            .toString()
    }

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun isPausedSync(): Boolean = AndroidSyncPause.isPaused(context)

    @ReactMethod
    fun start(minutes: Double, promise: Promise) = change(promise) { AndroidSyncPause.start(context, minutes.toInt()) }

    @ReactMethod
    fun end(promise: Promise) = change(promise) { AndroidSyncPause.end(context) }

    @ReactMethod
    fun arrived(kept: Boolean, promise: Promise) = change(promise) { AndroidSyncPause.arrived(context, kept) }

    @ReactMethod
    fun forgetArrived(promise: Promise) = change(promise) { AndroidSyncPause.forgetArrived(context) }

    private fun change(promise: Promise, action: () -> Unit) {
        try {
            action()
            context.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit("SYNC_PAUSE", null)
            promise.resolve(null)
        } catch (error: Exception) {
            promise.reject("PAUSE_ERROR", "Could not save the pause", error)
        }
    }
}
