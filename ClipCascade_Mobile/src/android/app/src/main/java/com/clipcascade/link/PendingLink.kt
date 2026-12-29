package com.clipcascade.link

/** The code that was opened last, in memory only, until the screen takes it once. */
internal object PendingLink {
    private const val MAX_LENGTH = 4096
    private var text: String? = null

    @Synchronized
    fun put(link: String) {
        // Longer ones are no codes. The screen says so for what is left of them.
        text = link.take(MAX_LENGTH)
    }

    @Synchronized
    fun take(): String? = text.also { text = null }
}
