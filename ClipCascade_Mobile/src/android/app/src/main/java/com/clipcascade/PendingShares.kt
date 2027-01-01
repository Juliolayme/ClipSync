package com.clipcascade

import android.os.SystemClock
import com.facebook.react.bridge.WritableMap

/** One short-lived startup slot, not an offline/retry queue. */
object PendingShares {
    /** Shared from another app through the share sheet or the text menu. */
    const val FROM_SHARE = "share"
    const val STARTUP_TIMEOUT_MS = 10_000L
    private data class Entry(
        val content: ClipboardContent, val createdAt: Long, val clipboardBaselineRevision: String,
        val origin: String, val requestId: String?, val mayAsk: Boolean, val confirmed: Boolean,
    )
    private var pending: Entry? = null

    /**
     * [mayAsk]: the person expects to choose where it goes, as after "Share" in other apps.
     * [confirmed]: the person has said yes to sending what may be sensitive.
     */
    @Synchronized
    fun add(
        content: ClipboardContent, clipboardBaselineRevision: String,
        origin: String = FROM_SHARE, requestId: String? = null, mayAsk: Boolean = false, confirmed: Boolean = false,
    ) {
        clear()
        pending = Entry(content, SystemClock.elapsedRealtime(), clipboardBaselineRevision, origin, requestId, mayAsk, confirmed)
    }

    @Synchronized
    fun take(): WritableMap? {
        val entry = pending ?: return null
        pending = null
        return entry.content.toMap().apply {
            putString("clipboardBaselineRevision", entry.clipboardBaselineRevision)
            putString("origin", entry.origin)
            putString("requestId", entry.requestId)
            putBoolean("mayAsk", entry.mayAsk)
            putBoolean("confirmed", entry.confirmed)
            putBoolean("expired", SystemClock.elapsedRealtime() - entry.createdAt >= STARTUP_TIMEOUT_MS)
        }
    }

    /** Takes a send back that nobody picked up. False when the service has it. */
    @Synchronized
    fun withdraw(requestId: String): Boolean {
        if (pending?.requestId != requestId) return false
        pending = null
        return true
    }

    @Synchronized
    fun clear() {
        // Whoever waits for this send must not wait for the timeout.
        pending?.requestId?.let { QuickSend.finish(it, "superseded") }
        pending = null
    }
}
