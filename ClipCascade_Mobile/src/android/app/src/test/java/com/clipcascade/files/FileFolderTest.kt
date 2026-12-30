package com.clipcascade.files

import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import java.text.Normalizer
import java.util.Base64
import java.util.UUID
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Folders: what they hold, how their files are called and how they arrive. And the values both platforms have to agree on. */
class FileFolderTest : TestDevices() {
    init { hub.words = true }

    private val vectors = parseObject(File(System.getProperty("clipcascade.root"), "docs/v1/next3_vectors.json").readText())
    private fun JsonObject.of(key: String) = this[key] as JsonObject
    private fun JsonObject.bytes(key: String): ByteArray = Base64.getDecoder().decode(text(key))
    private fun JsonArray.texts() = map { (it as JsonPrimitive).content }

    @Test fun proofsAndKeysAreAsWrittenDown() {
        val secret = vectors.bytes("secret")
        val transfer = uuid(vectors.text("transfer"))!!
        val session = uuid(vectors.text("as"))!!
        assertArrayEquals(vectors.bytes("resume_proof"), FileCrypto.resumeProof(secret, transfer, session))
        val answers = (vectors["resumed_proofs"] as JsonArray).map { it as JsonObject }
        assertEquals(3, answers.size)
        for (answer in answers) assertArrayEquals(
            answer.bytes("proof"), FileCrypto.resumedProof(secret, transfer, session, answer.number("index")!!, answer.number("offset")!!),
        )
        for ((name, role) in listOf("sender" to FileCrypto.SENDER, "receiver" to FileCrypto.RECEIVER)) {
            assertArrayEquals(vectors.of("connect_proof").bytes(name), FileCrypto.connectProof(secret, session, role))
            assertArrayEquals(vectors.of("accept_proof").bytes(name), FileCrypto.acceptProof(secret, session, role))
        }
        for (key in vectors.of("keys").keys) {
            val (way, direction) = key.split(' ')
            assertArrayEquals(key, vectors.of("keys").bytes(key), FileCrypto.recordKey(secret, session, way, direction))
        }
    }

    @Test fun pathsAreAsWrittenDown() {
        val paths = vectors.of("paths")
        val good = (paths["good"] as JsonArray).texts()
        assertEquals(good.size, FilePaths.check(good).size)
        assertEquals("Ảnh Đà Lạt/Ngày 1/a.jpg", FilePaths.check(good)[1])
        for (bad in (paths["bad"] as JsonArray).texts()) {
            assertThrows(bad.take(60), IllegalArgumentException::class.java) { FilePaths.check(listOf(bad)) }
            assertThrows(bad.take(60), IllegalArgumentException::class.java) { FilePaths.check(listOf("good", bad)) }
        }
        for (bad in paths["bad_together"] as JsonArray) {
            val together = (bad as JsonArray).texts()
            assertThrows(together.toString(), IllegalArgumentException::class.java) { FilePaths.check(together) }
            assertThrows(together.toString(), IllegalArgumentException::class.java) { FilePaths.check(together.reversed()) }
            together.forEach { FilePaths.check(listOf(it)) }
        }
        val notUsual = Normalizer.normalize("Ảnh/a", Normalizer.Form.NFD)
        assertThrows(notUsual, IllegalArgumentException::class.java) { FilePaths.check(listOf(notUsual)) }
        assertEquals(listOf("Ảnh", "b"), FilePaths.tops(listOf("Ảnh/1/a", "beside.txt", "Ảnh/2", "b/c")))
    }

    @Test fun namesThatOnlyBecomeTheSameHereGetANumber() {
        val names = mapOf(
            "a?.txt" to "a_.txt", "a*.txt" to "a_ (1).txt", "x/con" to "x/_con", "x/_con" to "x/_con (1)", "y?/1" to "y_/1", "y*/1" to "y_ (1)/1", "y?/2" to "y_/2",
            // Two names in German, and what a program folder has.
            "Straße.txt" to "Straße.txt", "Strasse.txt" to "Strasse.txt", "x/.gitignore" to "x/.gitignore", "x/.git/config" to "x/.git/config", "x/..a" to "x/..a",
        )
        assertEquals(names.values.toList(), FilePaths.check(names.keys.toList()))
        val long = FilePaths.check(listOf("." + "a".repeat(300) + ".jpg")).single()
        assertTrue(long, long.length == 255 && long.startsWith(".aaa") && long.endsWith("a.jpg"))
        val sent = FilePaths.Names()
        assertEquals(listOf(".gitignore", "ẞ.txt", "ß (1).txt", "_con"), listOf(".gitignore", "ẞ.txt", "ß.txt", "con").map(sent::next))
    }

    /* What a folder holds */

    private val nfd = Normalizer.normalize("Đường Nguyễn Huệ.txt", Normalizer.Form.NFD)

    private fun file(name: String, size: Long? = 1) = FolderEntry("/$name", name, false, size)

    @Test fun aFolderIsReadWithEverythingInIt() {
        val folders = mapOf(
            "root" to listOf(file("b.txt", 5), file("Thumbs.db"), file(".DS_Store"), file("desktop.ini"), file(nfd, 7), file("empty", 0),
                FolderEntry("sub", "Ngày 1", true, null), FolderEntry("nothing", "trống", true, null), FolderEntry("locked", "khóa", true, null),
                FolderEntry("root", "vòng", true, null), file("unknown", null)),
            "sub" to listOf(file("a.txt", 9), file("A.TXT", 10), file("a:b?.txt", 11), file("a_b_.txt", 12)),
            "nothing" to emptyList(),
        )
        val seen = ArrayList<Int>()
        val content = FolderCount(progress = { seen.add(it) }) { folders[it] ?: throw SecurityException() }.of("root", "Ảnh")
        assertEquals("Ảnh", content.name)
        assertEquals(
            setOf("Ảnh/b.txt", "Ảnh/Đường Nguyễn Huệ.txt", "Ảnh/empty", "Ảnh/Ngày 1/a.txt", "Ảnh/Ngày 1/A (1).TXT",
                "Ảnh/Ngày 1/a_b_.txt", "Ảnh/Ngày 1/a_b_ (1).txt").map { it.lowercase() }.toSet(),
            content.files.map { it.path.lowercase().replace("a (1).txt", "a (1).txt") }.toSet(),
        )
        assertEquals("what is locked and what has no size", 2, content.leftOut)
        assertEquals(54L, content.bytes)
        assertEquals(content.files.map { it.path }, FilePaths.check(content.files.map { it.path }))
        assertEquals(7, seen.last())
    }

    @Test fun tooDeepAndTooMany() {
        // Each folder holds one file and the next folder.
        fun deep(levels: Int) = FolderCount {
            if (it.length > levels) listOf(file("x")) else listOf(file("x"), FolderEntry("$it+", "d", true, null))
        }.of("a", "top")
        assertEquals(31, deep(30).files.size)
        FilePaths.check(deep(30).files.map { it.path })
        // Left out, somebody would miss it later.
        for (levels in listOf(31, 5000)) assertThrows(TooManyFiles::class.java) { deep(levels) }
        val name = "đ".repeat(120)
        assertThrows(TooManyFiles::class.java) { FolderCount { if (it.length < 5) listOf(FolderEntry("$it+", name, true, null)) else listOf(file(name)) }.of("a", "top") }
        // More of a list than the server can keep for a slow device.
        val wide = { files: Int -> FolderCount { List(files) { file("${"đ".repeat(120)}$it") } }.of("a", "top") }
        assertEquals(15_000, wide(15_000).files.size)
        assertThrows(TooManyFiles::class.java) { wide(18_000) }
        FolderCount { List(MAX_LISTED) { file("$it") } }.of("a", "top")
        assertThrows(TooManyFiles::class.java) { FolderCount { List(MAX_LISTED + 1) { file("$it") } }.of("a", "top") }
        // Whoever leaves the screen ends the counting.
        assertThrows(InterruptedException::class.java) { FolderCount(progress = { throw InterruptedException() }) { emptyList() }.of("a", "top") }
        assertEquals(1, FolderCount { throw IOException() }.of("a", "top").leftOut)
    }

    @Test fun theListFitsIntoRecords() {
        val files = List(MAX_LISTED) { OfferedFile("Ảnh/${"đ".repeat(it % 100)}/\"$it\".jpg", it.toLong()) }
        val records = FileList.records(files).toList()
        assertTrue(records.size > 5 && records.all { it.size <= CHUNK })
        assertEquals(files, records.flatMap { FileList.parse(it) })
        for (bad in listOf("", "[]", "{}", "[1]", """[["a"]]""", """[["a",-1]]""", """[["a","1"]]""", """[[1,1]]""", """[["a",1,2]]""", "[".repeat(9000))) {
            assertThrows(bad.take(20), IllegalArgumentException::class.java) { FileList.parse(bad.toByteArray()) }
        }
    }

    /* On their way */

    private val folder = listOf(
        Memory(bytes(400_000), "Ảnh Đà Lạt/Ngày 1/a.jpg"), Memory(ByteArray(0), "Ảnh Đà Lạt/trống.txt"), Memory(bytes(20), "Ảnh Đà Lạt/Ngày 1/b/c/d.txt"),
        Memory(bytes(30), "beside.txt"), Memory(bytes(CHUNK + 1), "Ảnh Đà Lạt/Ngày 2/a.jpg"),
    )

    private fun Phone.sendFolder(to: Phone, files: List<Source>, name: String = "Ảnh Đà Lạt") {
        until("the other one is there") { others().isNotEmpty() }
        engine.sendFolders(to.client.id, name, 1, files)
    }

    private fun Phone.has(files: List<Memory>, top: String = "Ảnh Đà Lạt") {
        assertEquals(files.map { it.name.replace("Ảnh Đà Lạt/", "$top/") }.toSet(), saved.keys.toSet())
        files.forEach { assertArrayEquals(it.name, it.content, saved[it.name.replace("Ảnh Đà Lạt/", "$top/")]) }
    }

    @Test fun aFolderArrivesAsItIs() {
        for (direct in listOf(true, false)) for (key in listOf(key, null)) {
            val here = Phone("here", key, direct = direct)
            val there = Phone("there", key, direct = direct)
            here.sendFolder(there, folder)
            here.ends("done")
            there.ends("done")
            there.has(folder)
            for (phone in listOf(here, there)) phone.transfers().single().let {
                assertEquals("Ảnh Đà Lạt", it.text("name"))
                assertEquals(listOf(5L, 5L, 1L), listOf(it.number("files"), it.number("finishedFiles"), it.number("folders")))
                assertEquals(folder.sumOf { file -> file.size }, it.number("moved"))
            }
            // The folder has company, so the place for all of it opens.
            assertEquals("folder", there.transfers().single().text("folder"))
            // Another one with the same name goes beside it.
            val inside = folder.filter { FilePaths.isInFolder(it.name) }
            here.sendFolder(there, inside)
            here.ends("done", 1)
            there.ends("done", 1)
            assertEquals("folder/Ảnh Đà Lạt (1)", there.transfers()[1].text("folder"))
            here.sendFolder(there, listOf(Memory(bytes(1), ".git/config")), ".git")
            here.ends("done", 2)
            assertEquals(".git", there.transfers()[2].text("name"))
            assertTrue(there.saved.remove(".git/config") != null)
            there.saved.keys.removeAll(folder.map { it.name }.toSet())
            there.has(inside, "Ảnh Đà Lạt (1)")
            hub.clients.toList().forEach { it.leave() }
        }
    }

    @Test fun manySmallFilesAreQuick() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        val files = List(5_000) { Memory(bytes(it % 50), "Ảnh Đà Lạt/${it / 100}/$it.txt") }
        val started = System.nanoTime()
        here.sendFolder(there, files)
        here.ends("done")
        println("5000 small files: ${(System.nanoTime() - started) / 1_000_000} ms")
        there.has(files)
    }

    @Test fun aFolderGoesOnAfterABreakAnywhere() {
        val limits = Limits(answer = 1_500, direct = 60, pause = 20, tick = 50, back = 1_000, ask = 100, wait = 6_000, notice = 0)
        val here = Phone("here", null, limits, direct = false)
        val there = Phone("there", null, limits, direct = false)
        // A list that takes three records, then the files.
        val files = folder + List(2_500) { Memory(ByteArray(0), "Ảnh Đà Lạt/${"đ".repeat(120)}/$it") }
        for (place in listOf(0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 20, 25, 4000)) {
            val frames = java.util.concurrent.atomic.AtomicInteger()
            hub.changeFrame = { _, frame ->
                if (frames.getAndIncrement() == place) {
                    val gone = Thread { (if (place % 2 == 0) here else there).run { client.leave(); comeBack() } }
                    gone.start()
                    gone.join()
                    emptyList()
                } else listOf(frame)
            }
            here.sendFolder(there, files)
            here.ends("done")
            there.ends("done")
            there.has(files)
            there.saved.clear()
            listOf(here, there).forEach { it.engine.dismiss(it.transfers().single().text("id")!!) }
            until("both are there") { here.others().size == 1 && there.others().size == 1 }
        }
        assertTrue(hub.messages.any { it.contains("\"index\":-1") })
    }

    @Test fun aFolderGoesOnAfterADirectLineBreaks() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        val list = FileList.records(folder.map { OfferedFile(it.name, it.size) }).single().size
        // Inside of the list, while files follow right behind it, then between and in them, and two breaks in a row.
        for (cuts in listOf(listOf(0L), listOf(1), listOf(list / 2), listOf(list), listOf(list + 20), listOf(list + 30, 5, list / 3), listOf(list + 45, 0),
            listOf(300_000, 0, 200_000), listOf(400_000 + list + 200), listOf(400_000 + list + 260))) {
            Wires(cuts.map { it.toLong() })
            here.sendFolder(there, folder)
            here.ends("done")
            there.ends("done")
            there.has(folder)
            there.saved.clear()
            listOf(here, there).forEach { it.engine.dismiss(it.transfers().single().text("id")!!) }
        }
    }

    @Test fun aListThatIsNotAsItHasToBeEndsIt() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        val lists = listOf(
            listOf("Ảnh Đà Lạt/a", "../a"), listOf("Ảnh Đà Lạt/../../a"), listOf("/sdcard/a"), listOf("x/a", "X/A"), listOf("x", "x/a"),
            listOf("a\\..\\b/c"), listOf("x//a"), listOf("x/"),
        )
        lists.forEachIndexed { index, names ->
            here.sendFolder(there, names.map { Memory(bytes(3), it) }, "x")
            there.ends("damaged", index)
            here.ends("failedThere", index)
        }
        assertTrue(there.saved.isEmpty())
        // More or less than what was offered.
        hub.clients.toList().forEach { it.leave() }
        val one = Phone("one", null)
        val other = Phone("other", null)
        for ((index, change) in listOf("count" to 3, "count" to 1, "bytes" to 5, "bytes" to 7).withIndex()) {
            hub.changeBody = { body ->
                val list = body["list"] as? JsonObject
                if (list == null) body else JsonObject(body + ("list" to JsonObject(list + (change.first to JsonPrimitive(change.second)))))
            }
            one.sendFolder(other, listOf(Memory(bytes(3), "x/a"), Memory(bytes(3), "x/b")), "x")
            other.ends("damaged", index)
        }
        assertTrue(other.saved.isEmpty())
    }

    @Test fun anOfferThatIsNotPossibleIsRefused() {
        val here = Phone("here", null)
        val there = Phone("there", null)
        val lists = listOf("""{"count":0,"bytes":0,"name":"a","folders":1}""", """{"count":20001,"bytes":0,"name":"a","folders":1}""",
            """{"count":1,"bytes":-1,"name":"a","folders":1}""", """{"count":1,"bytes":1,"name":"../a","folders":1}""", "7")
        until("both") { here.others().size == 1 }
        for (list in lists) here.client.send("""{"type":"MESSAGE","to":"${there.client.id}","body":{"op":"offer","transfer":"${UUID.randomUUID()}",
            "secret":"${Base64.getEncoder().encodeToString(ByteArray(32))}","files":[],"list":$list,"addresses":[],"port":0}}""")
        until("the answers") { hub.messages.count { it.contains("\"invalid\"") } == lists.size }
        assertTrue(there.transfers().isEmpty())
    }

    @Test fun anOlderAppOrServerIsNamed() {
        hub.words = false
        val here = Phone("here", key)
        val there = Phone("there", key)
        here.sendFolder(there, folder)
        here.ends("oldThere")
        assertEquals("false", (here.engine.state()["words"] as JsonPrimitive).content)
        assertTrue(there.transfers().isEmpty())
        hub.words = true
        hub.announce()
        until("the words") { here.engine.state()["words"] == JsonPrimitive(true) }
        assertEquals(JsonPrimitive(true), ((here.engine.state()["devices"] as JsonArray).single() as JsonObject)["folders"])
        here.sendFolder(there, folder)
        here.ends("done", 1)
    }

    @Test fun eachFileCostsALittleOnTheWayThroughTheServer() {
        hub.limit = 1_000
        val here = Phone("here", key, direct = false)
        val there = Phone("there", key, direct = false)
        here.sendFolder(there, List(8) { Memory(ByteArray(0), "x/$it") }, "x")
        here.ends("unreachable")
        here.sendFolder(there, List(7) { Memory(ByteArray(0), "x/$it") }, "x")
        here.ends("done", 1)
        // Its list goes the same way.
        here.sendFolder(there, List(4) { Memory(ByteArray(0), "x/${"a".repeat(150)}$it") }, "x")
        here.ends("unreachable", 2)
    }

    @Test fun aSlowDeviceDoesNotGetTooMuchAtOnce() {
        val here = Phone("here", null, direct = false)
        val there = Phone("there", null, direct = false)
        val files = List(9_000) { Memory(bytes(it % 3), "Ảnh Đà Lạt/${"đ".repeat(90)}/$it") }
        // The server counts so much for each record that waits, and closes a connection with more than 8 MiB.
        val waiting = java.util.concurrent.atomic.AtomicLong()
        hub.changeFrame = { _, frame ->
            if (ByteBuffer.wrap(frame).uuid().toString() == there.client.id) waiting.addAndGet(frame.size + 256L)
            listOf(frame)
        }
        val go = java.util.concurrent.CountDownLatch(1)
        there.keeping = { go.await() }
        here.sendFolder(there, files)
        until("the first file") { there.saved.isNotEmpty() }
        Thread.sleep(700)
        assertTrue("${waiting.get()} bytes wait", waiting.get() < 6_000_000)
        assertEquals("what the other one has", 0L, here.transfers().single().number("finishedFiles"))
        go.countDown()
        here.ends("done")
        there.has(files)
        assertEquals(9_000L, here.transfers().single().number("finishedFiles"))
    }

    @Test fun whatIsFinishedStaysWhenAFolderEndsEarly() {
        val here = Phone("here", key)
        val there = Phone("there", key)
        there.writing = { if (it > 0) Thread.sleep(20) }
        here.sendFolder(there, listOf(Memory(bytes(10), "x/a"), Memory(bytes(50_000_000), "x/b")), "x")
        until("the first one is there") { there.saved.size == 1 && there.parts.size == 1 }
        there.engine.cancel(there.transfers().single().text("id")!!)
        there.ends("cancelled")
        here.ends("cancelledThere")
        assertEquals(setOf("x/a"), there.saved.keys)
    }
}
