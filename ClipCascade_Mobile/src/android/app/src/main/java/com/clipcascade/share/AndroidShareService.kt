package com.clipcascade.share

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.clipcascade.AppLanguage
import com.clipcascade.MainActivity
import com.clipcascade.R
import com.facebook.react.ReactApplication
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.ReactContext
import com.facebook.react.jstasks.HeadlessJsTaskConfig
import com.facebook.react.jstasks.HeadlessJsTaskContext
import com.facebook.react.jstasks.HeadlessJsTaskEventListener
import com.facebook.react.modules.core.DeviceEventManagerModule

/**
 * Keeps the app running while two devices are connected on the Share tab, also
 * when the person looks at another app. Of the same kind as the one for sync:
 * passing messages from one of a person's devices on to another device.
 *
 * It lives as long as the task "ShareSession" in ShareSession.js, without which
 * React Native would stop all timers in the background.
 */
class AndroidShareService : Service(), HeadlessJsTaskEventListener {
    private var tasks: HeadlessJsTaskContext? = null
    private val running = HashSet<Int>()
    private var lastStart = 0
    private var awake: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        lastStart = startId
        if (intent?.action == END) {
            tell()
            if (running.isEmpty()) stopSelf(startId)
            return START_NOT_STICKY
        }
        // Always first: whoever starts a service like this has promised it to Android.
        startForeground(NOTIFICATION, notification(this))
        val context = react()
        if (context == null) {
            stopSelf(startId)
        } else {
            stayAwake()
            tasks = HeadlessJsTaskContext.getInstance(context).also {
                it.addTaskEventListener(this)
                running.add(it.startTask(HeadlessJsTaskConfig("ShareSession", Arguments.createMap(), 0, true)))
            }
        }
        return START_NOT_STICKY
    }

    private fun react(): ReactContext? =
        (application as ReactApplication).reactNativeHost.reactInstanceManager.currentReactContext

    /** Without it the phone falls asleep with the screen, and the other device believes that this one is gone. */
    @SuppressLint("WakelockTimeout") // ShareSession.js ends a connection that nobody uses.
    private fun stayAwake() {
        awake = awake ?: getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "ClipCascade:share").apply { acquire() }
    }

    /** The person wants it to end. */
    private fun tell() {
        val context = react()?.takeIf { it.hasActiveReactInstance() } ?: return
        context.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit("SHARE_LEAVE", null)
    }

    /** The app was swiped away. */
    override fun onTaskRemoved(rootIntent: Intent?) = tell()

    override fun onHeadlessJsTaskStart(taskId: Int) = Unit

    override fun onHeadlessJsTaskFinish(taskId: Int) {
        if (!running.remove(taskId)) return // Sync has a task of its own.
        // This does nothing when it was started again a moment ago.
        if (running.isEmpty()) stopSelf(lastStart)
    }

    override fun onDestroy() {
        tasks?.removeTaskEventListener(this)
        awake?.release()
        awake = null
        super.onDestroy()
    }

    companion object {
        private const val NOTIFICATION = 7391
        private const val CHANNEL = "ClipCascade_Share"
        private const val END = "com.clipcascade.share.END"
        @Volatile private var words = Triple("", "", "")

        /** Throws when Android does not allow it now. */
        internal fun start(context: Context, title: String, text: String, end: String) {
            words = Triple(title, text, end)
            ContextCompat.startForegroundService(context, Intent(context, AndroidShareService::class.java))
        }

        /** While it runs. In the background Android might refuse to start it again. */
        internal fun change(context: Context, title: String, text: String, end: String) {
            words = Triple(title, text, end)
            context.getSystemService(NotificationManager::class.java).notify(NOTIFICATION, notification(context))
        }

        private fun notification(context: Context): Notification {
            val (title, text, end) = words
            context.getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel(CHANNEL, AppLanguage.wrap(context).getString(R.string.share_channel), NotificationManager.IMPORTANCE_LOW)
            )
            val open = Intent(context, MainActivity::class.java).setAction(Intent.ACTION_MAIN)
                .addCategory(Intent.CATEGORY_LAUNCHER).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            val leave = Intent(context, AndroidShareService::class.java).setAction(END)
            return NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.mipmap.ic_small_icon)
                .setContentTitle(title)
                .setContentText(text)
                .setOngoing(true)
                .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
                .setContentIntent(PendingIntent.getActivity(context, 0, open, PendingIntent.FLAG_IMMUTABLE))
                .addAction(0, end, PendingIntent.getService(context, 0, leave, PendingIntent.FLAG_IMMUTABLE))
                .build()
        }
    }
}
