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
        assertThrows(IOException::class.java) { reader.read(-1, 10) }
        assertThrows(IOException::class.java) { reader.read(0, content.size + 1) }
        assertThrows(IOException::class.java) { reader.read(0, 0) }
    }

    @Test fun afterABreakAFileIsReadFromAnEarlierPlace() {
        // Some apps skip nothing, or stop early.
        for (skips in listOf(Long.MAX_VALUE, 1_000L, 0L)) {
            val source = object : Source {
                override val name = "a.bin"
                override val size = content.size.toLong()
                override fun open(): InputStream = object : ByteArrayInputStream(content) {
                    override fun skip(count: Long) = super.skip(minOf(count, skips))
                }
            }
            val reader = ShareReader(source)
            for ((offset, length) in listOf(0 to 70_000, 70_000 to 70_000, 61_440 to 100_000, 199_999 to 1, 0 to content.size, 5 to 10)) {
                assertArrayEquals("$skips $offset", content.copyOfRange(offset, offset + length), reader.read(offset.toLong(), length))
            }
            reader.close()
        }
        // Skipping can go beyond the end without a word.
        val shorter = ShareReader(Memory(content.copyOf(100), content.size.toLong()))
        assertThrows(IOException::class.java) { shorter.read(150_000, 10) }
    }

    @Test fun aFileIsOnlyOpenWhileItIsRead() {
        val source = Memory(content, content.size.toLong())
        val reader = ShareReader(source)
        reader.read(0, content.size)
        assertEquals(1, source.closed)
        reader.read(100_000, 100_000)
        assertEquals(listOf(2, 2), listOf(source.opened, source.closed))
    }

    @Test fun anotherFileUnderTheSameAddressIsNoticedAfterABreak() {
        var stamp: Any? = "written at 7"
        val reader = ShareReader(Memory(content, content.size.toLong())) { stamp }
        reader.read(0, 100_000)
        reader.read(50_000, 100_000)
        stamp = "written at 8"
        reader.read(150_000, 10) // Still the one that was opened.
        assertThrows(IOException::class.java) { reader.read(50_000, 10) }
    }

    @Test fun aChosenFolderIsListedWithItsPaths() {
        fun file(name: String, size: Long? = 1) = ShareEntry("id $name", name, false, size)
        fun folder(name: String) = ShareEntry(name, name, true, null)
        val tree = mapOf(
            "top" to listOf(folder("Ngày 1"), file("b.txt", 0), file("a/b.txt"), file(".DS_Store"), file("office", null), folder("closed"), folder("top")),
            "Ngày 1" to listOf(file("ảnh.jpg", 5_000_000_000)),
        )
        val found = ShareFolderList(5) { tree[it] ?: throw SecurityException() }
        found.read("top", "Ảnh")
        assertEquals(listOf("Ảnh/Ngày 1/ảnh.jpg" to 5_000_000_000, "Ảnh/a_b.txt" to 1L, "Ảnh/b.txt" to 0L), found.files.map { it.path to it.size })
        assertEquals(2, found.leftOut)

        // Too many end it early, too deep is left out, and the folder itself has to be readable.
        val many = ShareFolderList(5) { (0..20).map { number -> file("$number") } }
        many.read("top", "a")
        assertEquals(6, many.files.size)
        val deep = ShareFolderList(5) { listOf(file("x"), ShareEntry("$it/a", "a", true, null)) }
        deep.read("top", "a")
        assertEquals(6, deep.files.size)
        val deeper = ShareFolderList(500) { listOf(file("x"), ShareEntry("$it/a", "a", true, null)) }
        deeper.read("top", "a")
        assertEquals(31, deeper.files.size)
        assertEquals(32, deeper.files.maxOf { it.path.split('/').size })
        assertThrows(SecurityException::class.java) { ShareFolderList(5) { throw SecurityException() }.read("top", "a") }
    }

    private class Folder(private val free: Long?) : Storage {
        val reserved = ArrayList<String>()
        var cleared = 0
        override fun reserve(folders: List<String>) { reserved += folders }
        override fun folderOf(top: String) = "downloads/$top (1)"
        override fun removeEmptyFolders() { cleared++ }

        val saved = LinkedHashMap<String, ByteArray>()
        var parts = 0
        var broken = false
        override val folder = "downloads"
        override fun freeBytes() = free
        override fun create(path: String): Part {
            parts++
            return object : Part {
                private val content = ByteArrayOutputStream()
                override fun write(bytes: ByteArray, offset: Int, length: Int) {
                    if (broken) throw Failure(Outcome.NO_SPACE)
                    content.write(bytes, offset, length)
                }
                override fun keep() { parts--; saved[path] = content.toByteArray() }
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

    @Test fun aFolderIsReservedOnceAndWhatNobodySendsByAccidentIsRefused() {
        val folder = Folder(null)
        val saver = ShareSaver({ folder }, 6)
        for (path in listOf("Ảnh/a.jpg", "Ảnh/Ngày 1/b.jpg", "c.txt")) {
            saver.start(path)
            assertEquals(if ('/' in path) "downloads/Ảnh (1)" else "downloads", saver.folder)
            saver.end()
        }
        assertEquals(listOf("Ảnh"), folder.reserved)
        assertEquals(listOf("Ảnh/a.jpg", "Ảnh/Ngày 1/b.jpg", "c.txt"), folder.saved.keys.toList())
        for (path in listOf("../a", "a/../b", "/a", "a//b", "a/", "a\\b", "C:/a", "a/\u202eb", "a/".repeat(32) + "b", "")) {
            assertThrows(path, Failure::class.java) { saver.start(path) }
        }
        assertEquals(listOf("Ảnh"), folder.reserved)
        saver.start("Ảnh/d.jpg")
        saver.abort()
        saver.abort()
        assertEquals(1, folder.cleared)
        assertEquals(0, folder.parts)
    }
}
