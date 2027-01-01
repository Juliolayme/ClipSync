package com.clipcascade.reading

import android.app.Service
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.os.ParcelFileDescriptor
import android.os.Process

/**
 * Reads one picture in a process of its own and ends with it. A damaged picture cannot take the app and its sync
 * down, and Android gives an isolated process no files, no network and no permission: it gets the picture through
 * a pipe and answers with the text.
 */
class AndroidReadingService : Service() {
    private val reader = object : IPictureReader.Stub() {
        override fun read(picture: ParcelFileDescriptor, answer: IReadingAnswer) {
            Thread(null, {
                try {
                    val file = ParcelFileDescriptor.AutoCloseInputStream(picture).use { it.readBytes() }
                    System.loadLibrary("reading")
                    Tesseract.endWithoutReport()
                    answer.done(AndroidPictures.textOn(file, assets.open("reading/vie.traineddata").use { it.readBytes() }))
                } catch (_: Throwable) {
                    // What went wrong could quote the picture, so nobody is told.
                    runCatching { answer.failed() }
                }
            }, "Reading", STACK).start()
        }
    }

    override fun onBind(intent: Intent): IBinder = reader

    /** Nobody waits for the answer any more, or it is given. Tesseract would go on, and keep its memory. */
    override fun onDestroy() {
        super.onDestroy()
        Process.killProcess(Process.myPid())
    }

    companion object {
        private const val STACK = 8L * 1024 * 1024 // As much as the first thread of a program has.

        /** Whether this is the process of the service, where nothing else of the app may start. */
        fun isItsProcess(): Boolean =
            if (Build.VERSION.SDK_INT >= 28) Process.isIsolated() else Process.myUid() % 100_000 in 99_000..99_999
    }
}
