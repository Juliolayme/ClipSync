package com.clipcascade.reading

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.ParcelFileDescriptor
import java.util.concurrent.atomic.AtomicInteger

/** Has one picture at a time read by [AndroidReadingService]. A new one ends the one before. */
internal class AndroidPictureReader(private val context: Context) {
    enum class State { DONE, STOPPED, SLOW, FAILED }

    private val main = Handler(Looper.getMainLooper())
    private val newest = AtomicInteger()
    private var job: Job? = null // Only for the main thread, like everything in a job.

    /** To be called when somebody asks, before the picture is loaded: what comes after it ends this reading. */
    fun begin(): Int = newest.incrementAndGet()

    fun isWanted(number: Int): Boolean = number == newest.get()

    /** [number] is from [begin]. */
    fun read(number: Int, file: ByteArray, onEnd: (State, String) -> Unit) {
        main.post {
            if (isWanted(number)) {
                job?.end(State.STOPPED)
                job = Job(file, onEnd).also { it.begin() }
            } else {
                onEnd(State.STOPPED, "")
            }
        }
    }

    /** Ends what is read, and what is still on its way to be read. */
    fun stop() {
        newest.incrementAndGet()
        main.post { job?.end(State.STOPPED) }
    }

    private inner class Job(private val file: ByteArray, private val onEnd: (State, String) -> Unit) : ServiceConnection {
        private var ended = false
        private val tooLong = Runnable { end(State.SLOW) }
        private val answer = object : IReadingAnswer.Stub() {
            override fun done(text: String) { main.post { end(State.DONE, text) } }
            override fun failed() { main.post { end(State.FAILED) } }
        }

        fun begin() {
            main.postDelayed(tooLong, LIMIT)
            val found = try {
                context.bindService(Intent(context, AndroidReadingService::class.java), this, Context.BIND_AUTO_CREATE)
            } catch (_: RuntimeException) { // For example too many connections.
                false
            }
            if (!found) end(State.FAILED)
        }

        override fun onServiceConnected(name: ComponentName, service: IBinder) {
            if (ended) return
            Thread({
                try {
                    val (from, to) = ParcelFileDescriptor.createPipe()
                    ParcelFileDescriptor.AutoCloseOutputStream(to).use { output ->
                        from.use { IPictureReader.Stub.asInterface(service).read(it, answer) }
                        output.write(file)
                    }
                } catch (_: Exception) { // It ended before it had the whole picture.
                    main.post { end(State.FAILED) }
                }
            }, "ReadingSender").start()
        }

        override fun onServiceDisconnected(name: ComponentName) = end(State.FAILED) // The picture was too much for it.
        override fun onBindingDied(name: ComponentName) = end(State.FAILED)
        override fun onNullBinding(name: ComponentName) = end(State.FAILED)

        fun end(state: State, text: String = "") {
            if (ended) return
            ended = true
            if (job === this) job = null
            main.removeCallbacks(tooLong)
            runCatching { context.unbindService(this) } // That also ends its process.
            onEnd(state, text)
        }
    }

    private companion object {
        const val LIMIT = 30_000L
    }
}
