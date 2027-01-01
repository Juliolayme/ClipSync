package com.clipcascade.report

import android.Manifest
import android.app.NotificationManager
import android.content.ClipData
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.os.Process
import android.os.StatFs
import android.provider.Settings
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import com.clipcascade.MainActivity
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import org.json.JSONObject
import java.io.File
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/**
 * What only Android knows, for the file with which somebody reports a fault, and giving that file away.
 * What of this gets into the file, and in what form, is decided in FaultRules.js.
 */
class AndroidReportModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    override fun getName() = "FaultReport"

    private fun run(promise: Promise, what: String, action: () -> Any?) {
        thread(name = "FaultReport", isDaemon = true) {
            try {
                promise.resolve(action())
            } catch (error: Exception) {
                promise.reject("REPORT_ERROR", "$what (${error.javaClass.simpleName})")
            }
        }
    }

    private fun isGranted(permission: String) =
        ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

    @ReactMethod
    fun readPhone(promise: Promise) = run(promise, "Could not ask the phone") {
        val permissions = JSONObject()
            .put("notifications", context.getSystemService(NotificationManager::class.java).areNotificationsEnabled())
            .put("battery", context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName))
            .put("overlay", Settings.canDrawOverlays(context))
            .put("readLogs", isGranted(Manifest.permission.READ_LOGS))
            .put("camera", isGranted(Manifest.permission.CAMERA))
        // Newer versions have no such permission for what this app does.
        if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.P) permissions.put("storage", isGranted(Manifest.permission.WRITE_EXTERNAL_STORAGE))
        JSONObject()
            .put("release", Build.VERSION.RELEASE)
            .put("api", Build.VERSION.SDK_INT)
            .put("maker", Build.MANUFACTURER)
            .put("freeBytes", StatFs(context.filesDir.path).availableBytes)
            .put("permissions", permissions)
            .toString()
    }

    /**
     * The lines that this run of the app has written itself. Null where Android would ask the person for
     * the logs of all apps first: that is the case from Android 13 on, once READ_LOGS has been given.
     */
    @ReactMethod
    fun readLog(promise: Promise) = run(promise, "Could not read the log") {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && isGranted(Manifest.permission.READ_LOGS)) return@run null
        val process = ProcessBuilder("logcat", "-d", "-v", "threadtime", "--pid=${Process.myPid()}", "-t", "$MAX_LINES")
            .redirectErrorStream(true).start()
        val stop = thread(isDaemon = true) {
            try {
                if (!process.waitFor(WAIT_SEC, TimeUnit.SECONDS)) process.destroy()
            } catch (_: InterruptedException) {
                // The log has been read.
            }
        }
        try {
            val lines = Arguments.createArray()
            process.inputStream.bufferedReader().useLines { all -> all.forEach { lines.pushString(it.take(MAX_LENGTH)) } }
            lines
        } finally {
            process.destroy()
            stop.interrupt()
        }
    }

    /** Writes the text where other apps can be given access to it, in place of the one before. */
    @ReactMethod
    fun put(name: String, text: String, promise: Promise) = run(promise, "Could not write the report") {
        require(Regex("[\\w.-]{1,60}").matches(name)) { "Not a name" }
        val file = File(File(context.cacheDir, "report").apply { mkdirs() }, name)
        file.writeText(text)
        FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file).toString()
    }

    @ReactMethod
    fun share(address: String, title: String, promise: Promise) {
        try {
            val uri = Uri.parse(address)
            val send = Intent(Intent.ACTION_SEND).setType("text/plain")
                .putExtra(Intent.EXTRA_STREAM, uri)
                .putExtra(Intent.EXTRA_SUBJECT, title)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            send.clipData = ClipData.newRawUri(null, uri)
            val chooser = Intent.createChooser(send, title)
                // This app takes shared files too, but not this one.
                .putExtra(Intent.EXTRA_EXCLUDE_COMPONENTS, arrayOf(ComponentName(context, MainActivity::class.java)))
            val screen: Context = context.currentActivity ?: context
            if (screen === context) chooser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            screen.startActivity(chooser)
            promise.resolve(null)
        } catch (error: Exception) {
            promise.reject("REPORT_ERROR", "Could not share the report (${error.javaClass.simpleName})")
        }
    }

    private companion object {
        const val MAX_LINES = 1500
        const val MAX_LENGTH = 400
        const val WAIT_SEC = 8L
    }
}
