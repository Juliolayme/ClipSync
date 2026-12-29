// android\app\src\main\java\com\clipcascade\BootReceiver.kt
package com.clipcascade

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.util.Log
import androidx.core.content.ContextCompat
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED -> startHeadlessTask(context, "BOOT_COMPLETED")
            Intent.ACTION_MY_PACKAGE_REPLACED -> {
                // With this permission Android asks a question on the screen when
                // sync starts, so somebody has to be there.
                val asks = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_LOGS) ==
                    PackageManager.PERMISSION_GRANTED
                if (asks || !startHeadlessTask(context, "APP_UPDATED")) offerToGoOn(context)
            }
        }
    }

    private fun startHeadlessTask(context: Context, event: String): Boolean {
        val headlessTaskIntent = Intent(context, HeadlessTaskService::class.java).apply {
            putExtra("event", event)
        }
        return try {
            context.startService(headlessTaskIntent)
            true
        } catch (e: IllegalStateException) {
            // Android 8 to 11 allow this after a start of the phone, not after an update.
            Log.w("BootReceiver", "Not allowed to start after $event", e)
            false
        }
    }

    /** Shows "Sync has stopped" if it was on. A tap opens the app, which takes it up again. */
    private fun offerToGoOn(context: Context) {
        WorkManager.getInstance(context).enqueue(OneTimeWorkRequestBuilder<ScheduleService>().build())
    }
}
