package com.clipcascade.share

import com.clipcascade.files.Failure
import com.clipcascade.files.Outcome
import com.clipcascade.files.Part
import com.clipcascade.files.Source
import com.clipcascade.files.Storage
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareFilesTest {
    private val content = ByteArray(200_000) { (it * 7 + it / 256).toByte() }

    private class Memory(private val content: ByteArray, override val size: Long) : Source {
        var opened = 0
        var closed = 0
        override val name = "a.bin"
        override fun open(): InputStream = object : ByteArrayInputStream(content) {
            init { opened++ }
            // Small pieces, as some apps deliver them.
            override fun read(target: ByteArray, offset: Int, length: Int) = super.read(target, offset, minOf(length, 10_000))
            override fun close() { closed++ }
        }
    }

    @Test fun aFileIsReadInPiecesAndOpenedOnce() {
        val source = Memory(content, content.size.toLong())
        val reader = ShareReader(source)
        assertEquals(0, source.opened)
        val read = ByteArrayOutputStream()
        while (read.size() < content.size) read.write(reader.read(read.size().toLong(), minOf(61_440, content.size - read.size())))
        assertArrayEquals(content, read.toByteArray())
        reader.close()
        reader.close()
        assertEquals(1, source.opened)
        assertEquals(1, source.closed)
    }

    @Test fun aFileThatChangedIsNoticed() {
        for (size in listOf(content.size - 1L, content.size + 1L)) {
            val reader = ShareReader(Memory(content, size))
            reader.read(0, 100_000)
            assertThrows(size.toString(), IOException::class.java) { reader.read(100_000, (size - 100_000).toInt()) }
        }
        val reader = ShareReader(Memory(content, content.size.toLong()))
        assertThrows(IOException::class.java) { reader.read(1, 10) }
        assertThrows(IOException::class.java) { reader.read(0, content.size + 1) }
        assertThrows(IOException::class.java) { reader.read(0, 0) }
    }

    private class Folder(private val free: Long?) : Storage {
        val saved = LinkedHashMap<String, ByteArray>()
        var parts = 0
        var broken = false
        override val folder = "downloads"
        override fun freeBytes() = free
        override fun create(name: String): Part {
            parts++
            return object : Part {
                private val content = ByteArrayOutputStream()
                override fun write(bytes: ByteArray, offset: Int, length: Int) {
                    if (broken) throw Failure(Outcome.NO_SPACE)
                    content.write(bytes, offset, length)
                }
                override fun keep() { parts--; saved[name] = content.toByteArray() }
                override fun discard() { parts-- }
            }
        }
    }

    @Test fun filesAreSavedOneAfterTheOther() {
        val folder = Folder(null)
        val saver = ShareSaver({ folder }, 6)
        assertEquals(null, saver.folder)
        for (name in listOf("a", "b")) {
            saver.start(name)
            assertThrows(Failure::class.java) { saver.start("c") }
            saver.write("xx".toByteArray())
            saver.write("-y-".toByteArray(), 1, 1)
            saver.end()
        }
        assertEquals("downloads", saver.folder)
        assertThrows(Failure::class.java) { saver.write(ByteArray(1)) }
        assertThrows(Failure::class.java) { saver.end() }
        saver.abort()
        assertEquals(listOf("a", "b"), folder.saved.keys.toList())
        assertTrue(folder.saved.values.all { String(it) == "xxy" })
        assertEquals(0, folder.parts)
    }

    @Test fun stoppingLeavesNoPartAndKeepsWhatWasFinished() {
        val folder = Folder(1L shl 40)
        val saver = ShareSaver({ folder }, 6)
        saver.start("a")
        saver.end()
        saver.start("b")
        saver.write(ByteArray(3))
        saver.abort()
        saver.abort()
        assertEquals(0, folder.parts)
        assertEquals(setOf("a"), folder.saved.keys)
        assertThrows(Failure::class.java) { saver.start("c") }
        assertThrows(Failure::class.java) { saver.write(ByteArray(1)) }
    }

    @Test fun tooLittleSpaceIsSaidBeforeAnythingIsWritten() {
        val spare = 16L * 1024 * 1024
        val folder = Folder(1000 + spare)
        ShareSaver({ folder }, 1000).run { start("fits"); abort() }
        val failure = assertThrows(Failure::class.java) { ShareSaver({ folder }, 1001).start("too large") }
        assertEquals(Outcome.NO_SPACE, failure.outcome)
        assertEquals(0, folder.parts)
        // And when it runs out on the way.
        val saver = ShareSaver({ folder }, 10)
        saver.start("a")
        folder.broken = true
        assertEquals(Outcome.NO_SPACE, assertThrows(Failure::class.java) { saver.write(ByteArray(1)) }.outcome)
        saver.abort()
        assertEquals(0, folder.parts)
    }
}
