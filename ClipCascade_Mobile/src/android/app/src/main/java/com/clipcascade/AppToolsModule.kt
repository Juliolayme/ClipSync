package com.clipcascade

import android.app.StatusBarManager
import android.content.ComponentName
import android.graphics.drawable.Icon
import android.os.Build
import android.view.WindowManager
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import org.json.JSONObject
import kotlin.concurrent.thread

/** Language, sending on tap, the quick settings tile and the licences. */
class AppToolsModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    override fun getName() = "AppTools"

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun getLanguageSync(): String = JSONObject()
        .put("override", AppLanguage.chosen(context))
        .put("language", AppLanguage.current(context))
        .toString()

    @ReactMethod
    fun setLanguage(language: String, promise: Promise) {
        try {
            AppLanguage.set(context, language)
            promise.resolve(null)
        } catch (error: Exception) {
            promise.reject("LANGUAGE_ERROR", "Could not change the language", error)
        }
    }

    // `origin` is "clipboard" or "history"; see StartForegroundService.js.
    @ReactMethod
    fun sendClipboard(sensitiveConfirmed: Boolean, origin: String, promise: Promise) {
        try {
            QuickSend.start(context, origin, sensitiveConfirmed) { result -> promise.resolve(result) }
        } catch (error: Exception) {
            promise.reject("SEND_ERROR", "Could not read the clipboard (${error.javaClass.simpleName})")
        }
    }

    /**
     * While something is shown that is hidden otherwise, Android must not keep a picture of the
     * screen for its list of recent apps. Before Android 13 that also stops screenshots.
     */
    @ReactMethod
    fun setScreenPrivate(isPrivate: Boolean) {
        val activity = context.currentActivity ?: return
        activity.runOnUiThread {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                activity.setRecentsScreenshotEnabled(!isPrivate)
            } else if (isPrivate) {
                activity.window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            } else {
                activity.window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
            }
        }
    }

    /** What is inside the app and its licences. The build writes it, see app/licences.gradle. */
    @ReactMethod
    fun readLicences(promise: Promise) {
        thread {
            try {
                promise.resolve(context.assets.open("licences.txt").bufferedReader().use { it.readText() })
            } catch (error: Exception) {
                promise.reject("LICENCES_ERROR", "The app has no file with licences")
            }
        }
    }

    @ReactMethod
    fun finishSend(id: String, result: String) = QuickSend.finish(id, result)

    @ReactMethod
    fun requestAddTile(promise: Promise) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            promise.reject("TILE_UNSUPPORTED", "This Android version cannot offer the tile")
            return
        }
        try {
            context.getSystemService(StatusBarManager::class.java).requestAddTileService(
                ComponentName(context, QuickSendTileService::class.java),
                context.getString(R.string.tile_label),
                Icon.createWithResource(context, R.drawable.ic_send),
                context.mainExecutor,
            ) { result ->
                when (result) {
                    StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_ADDED -> promise.resolve("added")
                    StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_ALREADY_ADDED -> promise.resolve("already")
                    StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_NOT_ADDED -> promise.resolve("declined")
                    else -> promise.reject("TILE_ERROR", "Android did not offer the tile ($result)")
                }
            }
        } catch (error: Exception) {
            promise.reject("TILE_ERROR", "Android did not offer the tile", error)
        }
    }
}
