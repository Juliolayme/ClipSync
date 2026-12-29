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
import java.util.concurrent.TimeUnit

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED -> startHeadlessTask(context, "BOOT_COMPLETED")
            Intent.ACTION_MY_PACKAGE_REPLACED -> {
                // With this permission Android asks a question on the screen when
                // sync starts, so somebody has to be there.
                val asks = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_LOGS) ==
                    PackageManager.PERMISSION_GRANTED
                if (!asks) startHeadlessTask(context, "APP_UPDATED")
                checkLater(context)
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
            Log.w("BootReceiver", "Not allowed to start after $event", e)
        }
    }

    /**
     * Older Android versions and some makers let no app start by itself then.
     * If sync should be on and is not, this shows "Sync has stopped". A tap
     * opens the app, which takes it up again.
     */
    private fun checkLater(context: Context) {
        WorkManager.getInstance(context).enqueue(
            OneTimeWorkRequestBuilder<ScheduleService>().setInitialDelay(30, TimeUnit.SECONDS).build())
    }
}
