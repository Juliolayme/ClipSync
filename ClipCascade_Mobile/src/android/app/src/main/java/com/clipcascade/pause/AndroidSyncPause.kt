package com.clipcascade.pause

import android.annotation.SuppressLint
import android.content.Context
import android.content.SharedPreferences
import android.os.SystemClock
import android.provider.Settings
import android.text.format.DateFormat
import java.io.IOException
import java.util.Date

/**
 * Whether sync is paused on this phone, kept over a restart of the app and of
 * the phone. While it is, nothing is read from the clipboard by itself; what a
 * person sends with a tap still goes. Everything that reads or writes the
 * clipboard asks here in that moment, so no timer has to fire on time.
 */
@SuppressLint("ApplySharedPref") // A pause that is not on disk would be over after a restart.
internal object AndroidSyncPause {
    private const val LENGTH = "length"
    private const val WALL = "from"
    private const val RUNNING = "from_running"
    private const val START = "from_start"
    private const val ENDED = "ended"
    private const val KEPT = "kept"
    private const val LOST = "lost"

    /** [left] and [until] are for people: milliseconds, and the time of day as this phone writes it. */
    data class State(val left: Long, val until: String, val kept: Int, val lost: Int) {
        val paused get() = left > 0
    }

    fun isPaused(context: Context): Boolean = current(context) != null

    @Synchronized
    fun state(context: Context): State {
        val pause = current(context)
        val now = now(context)
        val left = pause?.left(now) ?: 0L
        val until = if (left <= 0 || left == Pause.NO_END) "" else DateFormat.getTimeFormat(context).format(Date(now.wall + left))
        return saved(context).let { State(left, until, it.getInt(KEPT, 0), it.getInt(LOST, 0)) }
    }

    /** [minutes]: 0 lasts until [end]. */
    @Synchronized
    fun start(context: Context, minutes: Int) {
        require(minutes in 0..MAX_MINUTES)
        val again = current(context) != null
        save(context) {
            write(it, Pause(if (minutes == 0) Pause.NO_END else minutes * 60_000L, now(context)))
            if (!again) it.remove(KEPT).remove(LOST)
        }
    }

    @Synchronized
    fun end(context: Context) {
        if (current(context) != null) save(context) { it.remove(LENGTH).putLong(ENDED, now(context).wall) }
    }

    /** Something came from another device. [kept] says whether it is in the history. */
    @Synchronized
    fun arrived(context: Context, kept: Boolean) {
        val name = if (kept) KEPT else LOST
        save(context) { it.putInt(name, saved(context).getInt(name, 0) + 1) }
    }

    /** The person knows what came. */
    @Synchronized
    fun forgetArrived(context: Context) = save(context) { it.remove(KEPT).remove(LOST) }

    /** Whether something with this time of copying belongs to a pause that is over. */
    @Synchronized
    fun wasSeen(context: Context, copiedAt: Long): Boolean {
        current(context) // Notices the end of a pause that has run out.
        return Pause.wasSeen(copiedAt, saved(context).getLong(ENDED, 0), System.currentTimeMillis())
    }

    /** The pause under way, if any. One that has run out ends here. */
    @Synchronized
    private fun current(context: Context): Pause? {
        val saved = saved(context)
        if (!saved.contains(LENGTH)) return null
        val now = now(context)
        val pause = Pause(saved.getLong(LENGTH, 0), Moment(saved.getLong(WALL, 0), saved.getLong(RUNNING, 0), saved.getInt(START, -1)))
        val left = pause.left(now)
        if (left <= 0) {
            // Without room on the disk it is still over, and found to be so again next time.
            saved.edit().remove(LENGTH).putLong(ENDED, now.wall + left).commit()
            return null
        }
        return pause.carriedOver(now).also { if (it != pause) saved.edit().also { edit -> write(edit, it) }.commit() }
    }

    private fun write(edit: SharedPreferences.Editor, pause: Pause) {
        edit.putLong(LENGTH, pause.length).putLong(WALL, pause.from.wall)
            .putLong(RUNNING, pause.from.running).putInt(START, pause.from.start)
    }

    private fun save(context: Context, change: (SharedPreferences.Editor) -> Unit) {
        if (!saved(context).edit().also(change).commit()) throw IOException("Could not save the pause")
    }

    private fun saved(context: Context) = context.applicationContext.getSharedPreferences("pause", Context.MODE_PRIVATE)

    private fun now(context: Context) = Moment(
        System.currentTimeMillis(), SystemClock.elapsedRealtime(),
        Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, -1),
    )

    private const val MAX_MINUTES = 24 * 60
}
