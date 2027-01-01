package com.clipcascade

import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.accessibility.AccessibilityManager
import android.widget.Button
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

/**
 * The small window behind the quick settings tile: reads the clipboard once it
 * has focus, sends it, says how it went and closes.
 */
class QuickSendActivity : AppCompatActivity() {
    private val handler = Handler(Looper.getMainLooper())
    private var started = false

    override fun attachBaseContext(newBase: Context) = super.attachBaseContext(AppLanguage.wrap(newBase))

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.quick_send)
        show(R.string.quick_send_sending)
        // A rotation must not send the same content again.
        started = savedInstanceState?.getBoolean(STARTED) ?: false
        if (started) finish()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putBoolean(STARTED, started)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handler.removeCallbacksAndMessages(null)
        show(R.string.quick_send_sending)
        if (hasWindowFocus()) send(false) else started = false
    }

    // Android gives clipboard access only to the window that has the focus.
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus && !started) send(false)
    }

    private fun send(sensitiveConfirmed: Boolean) {
        started = true
        show(R.string.quick_send_sending)
        QuickSend.start(this, "clipboard", sensitiveConfirmed) { result ->
            if (!isFinishing && !isDestroyed) report(result)
        }
    }

    private fun report(result: String) {
        when (result) {
            "sent" -> {
                show(R.string.quick_send_sent)
                handler.postDelayed({ finish() }, readingTime())
            }
            "notRunning" -> show(R.string.quick_send_not_running, R.string.quick_send_open_app) { openApp() }
            "sensitive" -> show(R.string.quick_send_sensitive, R.string.quick_send_confirm) { send(true) }
            "maybeSensitive" -> show(R.string.quick_send_maybe_sensitive, R.string.quick_send_confirm) { send(true) }
            "notConnected" -> show(R.string.quick_send_not_connected, R.string.quick_send_open_app) { openApp() }
            "empty" -> show(R.string.quick_send_empty)
            "noDevice" -> show(R.string.quick_send_no_device)
            "tooLarge" -> show(R.string.quick_send_too_large)
            "typeOff" -> show(R.string.quick_send_type_off, R.string.quick_send_open_app) { openApp() }
            "sendOff" -> show(R.string.quick_send_all_off, R.string.quick_send_open_app) { openApp() }
            "superseded" -> show(R.string.quick_send_superseded)
            "timeout" -> show(R.string.quick_send_slow)
            else -> show(R.string.quick_send_failed)
        }
    }

    private fun show(message: Int, actionLabel: Int? = null, action: () -> Unit = {}) {
        findViewById<TextView>(R.id.quick_send_message).setText(message)
        findViewById<View>(R.id.quick_send_progress).visibility =
            if (message == R.string.quick_send_sending) View.VISIBLE else View.GONE
        findViewById<Button>(R.id.quick_send_close).setOnClickListener { finish() }
        findViewById<Button>(R.id.quick_send_action).apply {
            visibility = if (actionLabel == null) View.GONE else View.VISIBLE
            actionLabel?.let { setText(it) }
            setOnClickListener { action() }
        }
    }

    /** Longer for people who asked Android for more time to read messages. */
    private fun readingTime(): Long =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            getSystemService(AccessibilityManager::class.java)
                .getRecommendedTimeoutMillis(SUCCESS_VISIBLE_MS, AccessibilityManager.FLAG_CONTENT_TEXT).toLong()
        } else {
            SUCCESS_VISIBLE_MS.toLong()
        }

    private fun openApp() {
        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        finish()
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }

    companion object {
        private const val STARTED = "started"
        private const val SUCCESS_VISIBLE_MS = 1800

        fun intent(context: Context): Intent = Intent(context, QuickSendActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION)
    }
}
