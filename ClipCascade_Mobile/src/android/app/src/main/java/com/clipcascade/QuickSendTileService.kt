package com.clipcascade

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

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

    override fun onStartListening() {
        android.util.Log.i("ClipTile", "listening, tile ${qsTile != null}")
        shown = this
        show()
    }

    override fun onStopListening() {
        android.util.Log.i("ClipTile", "no longer listening")
        if (shown === this) shown = null
    }

    override fun onDestroy() {
        android.util.Log.i("ClipTile", "gone")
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
        android.util.Log.i("ClipTile", "told Android: ${tile.contentDescription}, state ${tile.state}")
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
