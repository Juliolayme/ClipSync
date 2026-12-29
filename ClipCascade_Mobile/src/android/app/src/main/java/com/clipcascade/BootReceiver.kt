// android\app\src\main\java\com\clipcascade\BootReceiver.kt
package com.clipcascade

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.util.Log
import androidx.core.content.ContextCompat

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED -> startHeadlessTask(context, "BOOT_COMPLETED")
            Intent.ACTION_MY_PACKAGE_REPLACED -> {
                // With this permission Android asks a question on the screen when
                // sync starts. Then sync goes on when the app is opened.
                val asks = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_LOGS) ==
                    PackageManager.PERMISSION_GRANTED
                if (!asks) startHeadlessTask(context, "APP_UPDATED")
            }
        }
    }

    private fun startHeadlessTask(context: Context, event: String) {
        val headlessTaskIntent = Intent(context, HeadlessTaskService::class.java).apply {
            putExtra("event", event)
        }
        try {
            context.startService(headlessTaskIntent)
        } catch (e: IllegalStateException) {
            // Some phones do not let an app start by itself. Opening it does the same.
            Log.w("BootReceiver", "Not allowed to start after $event", e)
        }
    }
}
