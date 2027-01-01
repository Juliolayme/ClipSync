package com.clipcascade.held

import com.clipcascade.files.Failure
import com.clipcascade.files.Outcome
import com.clipcascade.files.Source
import com.clipcascade.files.TestDevices.Memory
import com.clipcascade.files.TestDevices.Shelf
import com.clipcascade.files.number
import com.clipcascade.files.text
import com.clipcascade.keys.Letters
import com.clipcascade.share.ShareCrypto
import java.io.ByteArrayInputStream
import java.io.File
import java.security.GeneralSecurityException
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Records, lists and notes: docs/v1/HELD.md, sections 1 and 2. */
class HeldContentTest {
    private val vectors = Json.parseToJsonElement(File(System.getProperty("clipcascade.root")!!, "docs/v1/held_vectors.json").readText()) as JsonObject

    private fun JsonObject.bytes(key: String) = Letters.read(text(key))
    private fun JsonObject.child(key: String) = this[key] as JsonObject
    private fun JsonObject.children(key: String) = (this[key] as JsonArray).map { it as JsonObject }
    private fun JsonObject.flag(key: String) = (this[key] as JsonPrimitive).boolean
    private fun texts(list: Any?) = (list as JsonArray).map { (it as JsonPrimitive).content }
    private fun sha256(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    /** What [Unpacker] saves out of the plain bytes. */
    private fun unpack(plain: ByteArray, shelf: Shelf = Shelf()): Map<String, ByteArray> {
        Unpacker(plain.size.toLong(), shelf.storage()).use { unpacker ->
            for (start in plain.indices step HeldContent.PIECE) unpacker.add(plain.copyOfRange(start, minOf(plain.size, start + HeldContent.PIECE)))
            if (!unpacker.isWhole) throw Failure(Outcome.DAMAGED)
        }
        return shelf.saved
    }

    private fun open(key: ByteArray, records: List<ByteArray>) =
        records.mapIndexed { number, record -> HeldContent.open(key, number.toLong(), number == records.lastIndex, record) }.fold(ByteArray(0), ByteArray::plus)

    @Test fun theSizes() {
        for (size in vectors.children("sizes")) {
            val plainBytes = size.number("plainBytes")!!
            val records = HeldContent.records(plainBytes)
            assertEquals(size.number("records"), records)
            val last = HeldContent.recordLength(records - 1, plainBytes)
            val others = if (records > 1) HeldContent.recordLength(0, plainBytes) else 0
            assertEquals(size.number("heldBytes"), (records - 1) * others + last)
        }
    }

    @Test fun smallContentsBothWays() {
        for (content in vectors.children("contents")) {
            val files = (content["files"] as JsonArray).map { texts(it) }.associate { (path, bytes) -> path to if (bytes.isEmpty()) ByteArray(0) else Letters.read(bytes) }
            val key = content.bytes("key")
            val plain = content.bytes("plain")
            val records = texts(content["records"]).map(Letters::read)
            assertArrayEquals(records.single(), HeldContent.seal(key, 0, true, plain, plain.size, content.bytes("firstNonce")))
            assertArrayEquals(plain, open(key, records))
            val packer = Packer(files.map { Memory(it.value, it.key) }, key)
            assertEquals(plain.size.toLong(), packer.plainBytes)
            assertArrayEquals(plain, HeldContent.open(key, 0, true, packer.next()))
            assertEquals(files.size, packer.finishedFiles)
            val saved = unpack(plain)
            assertEquals(files.keys, saved.keys)
            for ((path, bytes) in files) assertArrayEquals(path, bytes, saved[path])
        }
    }

    private fun pattern(size: Int) = ByteArray(size) { (it * 31 + it / 256).toByte() }

    @Test fun aFileOfSeveralRecords() {
        val large = vectors.child("large")
        val content = pattern(large.number("size")!!.toInt())
        assertEquals(large.text("contentSha256"), sha256(content))
        val key = large.bytes("key")
        val packer = Packer(listOf(Memory(content, large.text("path")!!)), key)
        assertEquals(large.number("plainBytes"), packer.plainBytes)
        val pieces = (0L until packer.records).map { HeldContent.open(key, it, it == packer.records - 1, packer.next()) }
        val sealed = pieces.zip(texts(large["nonces"])).mapIndexed { number, (piece, nonce) ->
            sha256(HeldContent.seal(key, number.toLong(), number == pieces.lastIndex, piece, piece.size, Letters.read(nonce)))
        }
        assertEquals(texts(large["recordSha256"]), sealed)
        assertArrayEquals(content, unpack(pieces.fold(ByteArray(0), ByteArray::plus)).values.single())
    }

    @Test fun recordsThatDoNotBelongThere() {
        for (record in vectors.children("badRecords")) {
            val open = { HeldContent.open(record.bytes("key"), record.number("n")!!, record.flag("last"), record.bytes("record")) }
            if (record.flag("opens")) open() else assertThrows(record.text("name"), GeneralSecurityException::class.java) { open() }
        }
        assertThrows(GeneralSecurityException::class.java) { HeldContent.open(ByteArray(32), 0, true, ByteArray(28)) }
    }

    @Test fun aListThatIsNoneMakesNoFile() {
        for (bad in vectors.children("badPlains")) {
            val shelf = Shelf().apply { keeping = { throw AssertionError("saved $it") } }
            val failure = assertThrows(bad.text("name"), Failure::class.java) { unpack(bad.bytes("plain"), shelf) }
            assertEquals(bad.text("name"), Outcome.DAMAGED, failure.outcome)
            assertTrue(shelf.parts.isEmpty())
        }
    }

    @Test fun pathsThatLeadAwayMakeNoFile() {
        val names = listOf(listOf("../a"), listOf("/a"), listOf("a/../../b"), listOf("a", "A"), listOf("a", "a/b"), listOf("a\\b"), listOf(""))
        for (paths in names) {
            val list = HeldContent.list(paths.map { com.clipcascade.files.OfferedFile(it, 1) })
            val shelf = Shelf()
            assertThrows(paths.toString(), Failure::class.java) { unpack(list + ByteArray(paths.size), shelf) }
            assertTrue(shelf.saved.isEmpty() && shelf.parts.isEmpty())
        }
    }

    @Test fun manyFilesOverTheEndsOfPieces() {
        // The list alone is longer than a piece.
        val files = (0 until 12_000).map { Memory(ByteArray(it % 300) { byte -> (it + byte).toByte() }, "Ảnh/${"n".repeat(80)}/$it.jpg") }
        val key = ByteArray(32)
        val packer = Packer(files, key)
        val shelf = Shelf()
        Unpacker(packer.plainBytes, shelf.storage()).use { unpacker ->
            for (number in 0 until packer.records) unpacker.add(HeldContent.open(key, number, number == packer.records - 1, packer.next()))
            assertTrue(unpacker.isWhole)
            assertEquals("folder/Ảnh", unpacker.folder)
        }
        assertEquals(files.size, packer.finishedFiles)
        for (file in files) assertArrayEquals(file.name, file.content, shelf.saved[file.name])
    }

    @Test fun goingBackGivesTheSameContent() {
        val files = listOf(Memory(pattern(1_500_000), "a"), Memory(ByteArray(0), "b"), Memory(pattern(1_700_000), "c"))
        val key = ByteArray(32)
        val packer = Packer(files, key)
        fun piece(number: Long) = HeldContent.open(key, number, number == packer.records - 1, packer.next())
        val once = (0L until packer.records).map(::piece)
        for (from in listOf(2L, 0L, 3L, 1L)) {
            packer.goTo(from)
            for (number in from until packer.records) assertArrayEquals(once[number.toInt()], piece(number))
            assertEquals(3, packer.finishedFiles)
        }
        assertEquals(files.sumOf { it.size }, packer.fileBytes(packer.records))
        assertEquals(0L, packer.fileBytes(0))
    }

    @Test fun aFileThatIsNotAsItWasEndsIt() {
        class Changing(val said: Long, val content: ByteArray, val versions: MutableList<String?>) : Source {
            override val name = "a"
            override val size = said
            override fun open() = ByteArrayInputStream(content)
            override fun version() = versions.removeFirst()
        }
        fun outcome(source: Source) = assertThrows(Failure::class.java) {
            Packer(listOf(source), ByteArray(32)).let { packer -> repeat(packer.records.toInt()) { packer.next() } }
        }.outcome
        assertEquals(Outcome.CHANGED, outcome(Changing(10, ByteArray(9), mutableListOf())))
        assertEquals(Outcome.CHANGED, outcome(Changing(10, ByteArray(11), mutableListOf())))
        assertEquals(Outcome.CHANGED, outcome(Changing(0, ByteArray(1), mutableListOf())))
        assertEquals(Outcome.CHANGED, outcome(Changing(1_100_000, ByteArray(1_100_000), mutableListOf("1", "2"))))
        assertEquals(Outcome.UNREADABLE, outcome(object : Source {
            override val name = "a"
            override val size = 1L
            override fun open() = throw SecurityException("No access")
        }))
    }

    @Test fun theNoteForADevice() {
        val notes = vectors.child("notes")
        val device = notes.child("device")
        fun note(from: JsonObject) = DeviceNote(from.bytes("accountKey"), from.text("id")!!, from.text("to")!!)
        val note = note(device).open(device.bytes("note"))!!
        assertEquals(notes.text("json"), note.toJson().toString(Charsets.UTF_8))
        assertArrayEquals(device.bytes("note"), note(device).seal(note, notes.bytes("nonce")))
        for (bad in device.children("bad")) assertNull(bad.text("name"), note(bad).open(bad.bytes("note")))
    }

    @Test fun theNoteForALink() {
        val notes = vectors.child("notes")
        val link = notes.child("link")
        fun note(from: JsonObject) = LinkNote(from.bytes("secret"), from.text("id")!!)
        val note = note(link).open(link.bytes("note"))!!
        assertEquals(notes.text("json"), note.toJson().toString(Charsets.UTF_8))
        assertArrayEquals(link.bytes("note"), note(link).seal(note, notes.bytes("nonce")))
        for (bad in link.children("bad")) assertNull(bad.text("name"), note(bad).open(bad.bytes("note")))
    }

    @Test fun theNoteFromAReceiveLink() {
        val notes = vectors.child("notes")
        val inbox = notes.child("inbox")
        val owner = ShareCrypto.keyPair(inbox.bytes("private"), inbox.bytes("public"))
        assertArrayEquals(inbox.bytes("private"), owner.secretKey)
        assertArrayEquals(inbox.bytes("public"), owner.publicKey)
        fun open(from: JsonObject) = InboxNote.open(
            ShareCrypto.keyPair(from.bytes("private"), inbox.bytes("public")), from.text("id")!!, from.text("inbox")!!, from.bytes("note"),
        )
        val note = open(inbox)!!
        assertEquals(notes.text("json"), note.toJson().toString(Charsets.UTF_8))
        for (bad in inbox.children("bad")) assertNull(bad.text("name"), open(bad))
        // As the page of the visitor makes it.
        val visitor = inbox.bytes("note").copyOf(65)
        val made = ShareCrypto.keyPair(inbox.bytes("visitorPrivate"), visitor)
        val seal = InboxNote(made.agree(owner.publicKey), visitor, owner.publicKey, inbox.text("id")!!, inbox.text("inbox")!!)
        assertArrayEquals(inbox.bytes("note"), visitor + seal.seal(note, notes.bytes("nonce")))
    }

    @Test fun whatANoteShowsIsMadeFit() {
        val long = HeldNote(ByteArray(32), "a\u202egnp.exe", 1, 0, 1, " Máy\u0000\n của\u200f ${"😀".repeat(80)}")
        val read = HeldNote.read(long.toJson())
        assertEquals("agnp.exe", read.name)
        assertEquals("Máy của ${"😀".repeat(56)}", read.from)
        val key = ByteArray(32)
        val longest = HeldNote(key, "\u20ac".repeat(85), 20_000, 1, Long.MAX_VALUE, "😀".repeat(64))
        assertTrue(DeviceNote(key, Letters.of(ByteArray(16)), "A".repeat(22)).seal(longest).size <= 2_900)
        for (bad in listOf("""{"v":2}""", """{"v":1}""", """{"v":1,"key":"AA"}""", "[]", "")) {
            assertThrows(bad, IllegalArgumentException::class.java) { HeldNote.read(bad.toByteArray()) }
        }
    }
}
