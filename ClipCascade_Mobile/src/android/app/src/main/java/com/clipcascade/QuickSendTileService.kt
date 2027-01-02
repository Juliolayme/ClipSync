package com.clipcascade

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.util.Log

/**
 * Quick settings tile. It never reads the clipboard itself: a tap opens
 * [QuickSendActivity], which is visible while it reads and sends.
 */
class QuickSendTileService : TileService() {
    companion object {
        private val main = Handler(Looper.getMainLooper())

        /** The tile while the panel is open; only used on the main thread. */
        @SuppressLint("StaticFieldLeak")
        private var shown: QuickSendTileService? = null

        /** Sync started or stopped, so a tile that is on the screen has to say so. */
        fun refresh() {
            main.post { shown?.show() }
        }
    }

    override fun attachBaseContext(base: Context) = super.attachBaseContext(AppLanguage.wrap(base))

    /** What Android connected with. */
    private var connectedBy: Intent? = null

    override fun onBind(intent: Intent): IBinder? {
        connectedBy = intent
        return super.onBind(intent)
    }

    override fun onStartListening() {
        shown = this
        if (qsTile == null) askForTile()
        show()
    }

    /**
     * Seen on Android 9 right after the tile was added: the service is connected but was given no tile, and it stays
     * that way, so the tile never says how it stands. TileService asks for its tile in onBind(), so this asks once more.
     */
    private fun askForTile() {
        val intent = connectedBy ?: return
        try {
            super.onBind(intent)
        } catch (error: RuntimeException) {
            Log.w("ClipTile", "Android gives no tile", error)
        }
        Log.i("ClipTile", "asked for the tile again, got one: ${qsTile != null}")
    }

    override fun onStopListening() {
        if (shown === this) shown = null
    }

    override fun onDestroy() {
        if (shown === this) shown = null
        super.onDestroy()
    }

    private fun show() {
        val tile = qsTile ?: return
        val running = QuickSend.isSyncRunning()
        tile.state = if (running) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
        tile.label = getString(R.string.tile_label)
        val status = getString(if (running) R.string.tile_ready else R.string.tile_stopped)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            tile.subtitle = status
        } else {
            tile.contentDescription = "${tile.label}. $status"
        }
        tile.updateTile()
    }

    override fun onClick() {
        // The clipboard may hold private content, so ask for the unlock first.
        if (isLocked) unlockAndRun { open() } else open()
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")
    private fun open() {
        val intent = QuickSendActivity.intent(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startActivityAndCollapse(PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_IMMUTABLE))
        } else {
            @Suppress("DEPRECATION")
            startActivityAndCollapse(intent)
        }
    }
}
