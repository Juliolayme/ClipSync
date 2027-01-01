package com.clipcascade.reading

import java.io.Closeable

/** A word that Tesseract saw, and how sure it is of it, from 0 to 100. */
internal data class Word(val text: String, val sure: Double, val box: Box)

/** Finds the words on a picture, line by line. */
internal interface WordFinder {
    /** [sparse] looks for single words anywhere, instead of for a page with lines of text. */
    fun lines(picture: Grey, sparse: Boolean): List<List<Word>>
}

/** The library in android/reading. One object must not be used by two threads at once. */
internal class Tesseract(language: ByteArray) : WordFinder, Closeable {
    private var handle = open(language)

    init {
        check(handle != 0L) { "The language file cannot be used" }
    }

    override fun lines(picture: Grey, sparse: Boolean): List<List<Word>> {
        check(handle != 0L) { "Closed" }
        val found = checkNotNull(read(handle, picture.levels, picture.width, picture.height, sparse)) { "Not read" }
        return parse(found.toString(Charsets.UTF_8))
    }

    override fun close() {
        if (handle != 0L) close(handle)
        handle = 0
    }

    companion object {
        fun parse(found: String): List<List<Word>> {
            val lines = mutableListOf<List<Word>>()
            var line = mutableListOf<Word>()
            for (row in found.split('\n').dropLast(1)) {
                val parts = row.split(' ', limit = 7)
                val text = parts[6].trim()
                val (left, top, right, bottom) = parts.subList(2, 6).map(String::toInt)
                if (text.isNotEmpty()) line += Word(text, parts[1].toInt() / 1000.0, Box(left, top, right, bottom))
                if (parts[0] == "1") {
                    if (line.isNotEmpty()) lines += line
                    line = mutableListOf()
                }
            }
            return if (line.isEmpty()) lines else lines + listOf(line)
        }

        /**
         * From now on a fault in native code ends this process at once. Otherwise Android writes down its memory,
         * with parts of the picture, and some versions tell the person that the whole app has stopped.
         */
        @JvmStatic external fun endWithoutReport()

        @JvmStatic private external fun open(language: ByteArray): Long
        @JvmStatic private external fun read(handle: Long, levels: ByteArray, width: Int, height: Int, sparse: Boolean): ByteArray?
        @JvmStatic private external fun close(handle: Long)
    }
}
