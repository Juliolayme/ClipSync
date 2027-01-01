package com.clipcascade

import android.content.ClipboardManager
import android.content.Context
import android.os.Handler
import android.os.Looper
import com.facebook.react.modules.core.DeviceEventManagerModule
import java.util.UUID

/**
 * Sends the current clipboard because the person tapped Send, in the app or on
 * the quick settings tile. It hands the content to the running sync service the
 * same way the share sheet does, and reports what became of it.
 *
 * Android only lets the focused app read the clipboard, so callers must be on
 * screen. Results: sent, noDevice, tooLarge, typeOff, sendOff, notConnected,
 * superseded, maybeSensitive, failed (from StartForegroundService.js), and notRunning, empty,
 * sensitive, timeout (from here).
 */
internal object QuickSend {
    private const val TIMEOUT_MS = 30_000L
    private val main = Handler(Looper.getMainLooper())
    private val waiting = mutableMapOf<String, (String) -> Unit>()

    /** Process-local, so a flag left behind by a killed process cannot lie. */
    fun isSyncRunning(): Boolean = ServiceRunRegistry.currentId() != null

    fun start(context: Context, origin: String, sensitiveConfirmed: Boolean, done: (String) -> Unit) {
        if (!isSyncRunning()) return done("notRunning")
        val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val clip = try { clipboard.primaryClip } catch (_: SecurityException) { null }
        val content = clip?.let { ClipboardContent.fromClipboard(it, context.contentResolver) } ?: return done("empty")
        if (content.sensitive && !sensitiveConfirmed) return done("sensitive")
        // "false" until this run reaches the server for the first time. Before
        // that nothing picks up the item. After a lost connection the service
        // answers by itself: in direct mode it may still reach other devices.
        if (AsyncStorageBridge(context).getValue("wsConnected") == "false") return done("notConnected")

        val id = UUID.randomUUID().toString()
        synchronized(waiting) { waiting[id] = done }
        // Reading it here also marks it as seen, so clipboard monitoring does
        // not send the same item a second time.
        val baseline = ClipboardObservations.beginShare(clip, context.contentResolver)
        // What is copied from the history is sent without a question, but nobody was asked about it either.
        PendingShares.add(content, baseline, origin, id, confirmed = sensitiveConfirmed && origin == "clipboard")
        main.postDelayed({ finish(id, "timeout") }, TIMEOUT_MS)
        // Too old to be sent by then, so nobody should keep waiting for it.
        main.postDelayed({
            if (PendingShares.withdraw(id)) finish(id, "notConnected")
        }, PendingShares.STARTUP_TIMEOUT_MS)
        try {
            (context.applicationContext as MainApplication).reactNativeHost.reactInstanceManager.currentReactContext
                ?.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
                ?.emit("SHARE_AVAILABLE", null)
        } catch (_: Exception) {
            // The service also looks for pending items once a second.
        }
    }

    fun finish(id: String, result: String) {
        val done = synchronized(waiting) { waiting.remove(id) } ?: return
        main.post { done(result) }
    }
}
