// android\app\src\main\java\com\clipcascade\MainActivity.kt
package com.clipcascade

import android.content.Intent
import android.content.Context
import android.content.res.Configuration
import android.os.Build
import android.os.Bundle
import android.view.View
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import com.facebook.react.ReactActivity
import com.facebook.react.modules.core.DeviceEventManagerModule
import com.facebook.react.ReactActivityDelegate
import com.facebook.react.ReactInstanceManager
import com.facebook.react.devsupport.interfaces.DevSupportManager
import com.facebook.react.defaults.DefaultReactActivityDelegate
import com.facebook.react.defaults.DefaultNewArchitectureEntryPoint.fabricEnabled
import androidx.work.WorkManager
import androidx.work.PeriodicWorkRequestBuilder
import java.util.concurrent.TimeUnit
import androidx.work.ExistingPeriodicWorkPolicy
import android.util.Log


class MainActivity : ReactActivity() {
    companion object {
        const val TAG = "ClipCascade"
        const val WORK_NAME = "schedule_work"

        fun scheduleJob(context: Context) {
            val request = PeriodicWorkRequestBuilder<ScheduleService>(15, TimeUnit.MINUTES)
                .addTag(WORK_NAME)
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                WORK_NAME, ExistingPeriodicWorkPolicy.KEEP, request
            )
        }
    }

    /**
    * Returns the name of the main component registered from JavaScript. This is used to schedule
    * rendering of the component.
    */
    override fun getMainComponentName(): String = "ClipCascade"

    /**
    * Returns the instance of the [ReactActivityDelegate]. We use [DefaultReactActivityDelegate]
    * which allows you to enable New Architecture with a single boolean flags [fabricEnabled]
    */
    override fun createReactActivityDelegate(): ReactActivityDelegate =
      DefaultReactActivityDelegate(this, mainComponentName, fabricEnabled)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        keepClearOfSystemBars()
        applySystemBarColors()
        intent?.let {
            if (savedInstanceState == null) handleIntent(it) else clearShareIntent(it)
        }

        try{
            val bridgeData = AsyncStorageBridge(applicationContext)
            val enablePeriodicChecks = bridgeData.getValue("enable_periodic_checks")?.toBoolean() ?: true
            if(enablePeriodicChecks) {
                scheduleJob(applicationContext)
            } else {
                WorkManager.getInstance(applicationContext).cancelAllWorkByTag(WORK_NAME)
            }
        } catch (e: Exception) {
            Log.e(TAG, "Error scheduling job", e)
        }
    }

    // From Android 15 on, apps draw behind the system bars and the keyboard.
    // Older versions already keep the content clear of them.
    private fun keepClearOfSystemBars() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.VANILLA_ICE_CREAM) return
        ViewCompat.setOnApplyWindowInsetsListener(findViewById<View>(android.R.id.content)) { view, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or
                    WindowInsetsCompat.Type.ime()
            )
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
    }

    @Suppress("DEPRECATION") // Still needed below Android 15.
    private fun applySystemBarColors() {
        val background = ContextCompat.getColor(this, R.color.background)
        val dark = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        window.decorView.setBackgroundColor(background)
        window.statusBarColor = background
        window.navigationBarColor = background
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !dark
            isAppearanceLightNavigationBars = !dark
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        applySystemBarColors()
        // The language can change here or in the system's app settings.
        try {
            reactInstanceManager.currentReactContext
                ?.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
                ?.emit("LANGUAGE_CHANGED", null)
        } catch (e: Exception) {
            Log.d(TAG, "JavaScript is not ready for a language change", e)
        }
    }

    override fun onStart() {
        super.onStart()
        ScheduleService.onActivityStarted(applicationContext)
    }

    override fun onStop() {
        ScheduleService.onActivityStopped()
        super.onStop()
    }

    override fun onPause() {
        super.onPause()
        val rm: ReactInstanceManager = reactNativeHost.reactInstanceManager
        val dsm: DevSupportManager = rm.devSupportManager
        if (dsm.devSupportEnabled) {
          dsm.hideRedboxDialog()
        }
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        setIntent(intent)
        intent?.let { handleIntent(it) }
    }

    private fun handleIntent(intent: Intent) {
        // Android may restore the task's original share intent from Recents,
        // even after the activity's own intent has been consumed.
        if (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0) {
            clearShareIntent(intent)
        }
        ClipboardContent.fromIntent(intent, contentResolver)?.let { content ->
            // A delayed clipboard reread must not supersede this explicit
            // share merely because the clipboard still contains older text.
            val baseline = try {
                val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                ClipboardObservations.beginShare(clipboard.primaryClip, contentResolver)
            } catch (_: SecurityException) {
                ClipboardObservations.beginShare(null, contentResolver)
            }
            PendingShares.add(content, baseline)
            // Buffer first, then consume before notifying JavaScript. Keep URI
            // grant flags so the buffered attachments remain readable.
            clearShareIntent(intent)
            try {
                reactInstanceManager.currentReactContext
                    ?.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
                    ?.emit("SHARE_AVAILABLE", null)
            } catch (e: Exception) {
                // The startup slot remains available if React is not ready yet.
                Log.d(TAG, "Share buffered until JavaScript initializes", e)
            }
        }

        // custom notification action
        if ("com.clipcascade.NOTIFICATION_ACTION" == intent.action) {
            val action = intent.getStringExtra("action")
            if (action == "foreground_service_stopped_running") {
                try {
                    AsyncStorageBridge(applicationContext)
                        .setValue("foreground_service_stopped_running", "true")
                } catch (e: Exception) {
                    Log.e(TAG, "Error connecting/initializing values to AsyncStorageBridge", e)
                }
            }
        }
    }

    private fun clearShareIntent(intent: Intent) {
        if (intent.action != Intent.ACTION_SEND &&
            intent.action != Intent.ACTION_SEND_MULTIPLE &&
            intent.action != Intent.ACTION_PROCESS_TEXT) return

        intent.action = Intent.ACTION_MAIN
        intent.removeExtra(Intent.EXTRA_STREAM)
        intent.removeExtra(Intent.EXTRA_TEXT)
        intent.removeExtra(Intent.EXTRA_HTML_TEXT)
        intent.removeExtra(Intent.EXTRA_PROCESS_TEXT)
        intent.clipData = null
        intent.type = null
        setIntent(intent)
    }

}
