package com.clipcascade

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.util.Log

/**
 * Quick settings tile. It never reads the clipboard itself: a tap opens
 * [QuickSendActivity], which is visible while it reads and sends.
 */
class QuickSendTileService : TileService() {
    companion object {
        /** Sync started or stopped, so the tile has to say so, also while the panel is open. */
        fun refresh(context: Context) {
            try {
                TileService.requestListeningState(context, ComponentName(context, QuickSendTileService::class.java))
            } catch (e: RuntimeException) {
                // Some profiles have no tiles. The tile also asks when the panel opens.
                Log.w("QuickSendTile", "Not refreshed", e)
            }
        }
    }

    override fun attachBaseContext(base: Context) = super.attachBaseContext(AppLanguage.wrap(base))

    override fun onStartListening() {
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
