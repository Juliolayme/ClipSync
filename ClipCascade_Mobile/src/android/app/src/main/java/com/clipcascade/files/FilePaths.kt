package com.clipcascade.files

import java.text.Normalizer
import java.util.Locale

/**
 * Where the files of a folder lie in it, such as "Ảnh Đà Lạt/Ngày 1/a.jpg".
 * The rules are in docs/v1/NEXT3.md, with examples in next3_vectors.json.
 */
internal object FilePaths {
    private const val MAX_PARTS = 32
    private const val MAX_BYTES = 1000

    /** Left out when a folder is sent: they mean something only where they lie. */
    private val clutter = setOf(".ds_store", "thumbs.db", "desktop.ini")

    /**
     * The paths to save received files under, in the same order. All of them belong to one
     * transfer. Throws an IllegalArgumentException when even one is not as it has to be.
     */
    fun check(paths: List<String>): List<String> {
        val files = HashSet<String>()
        val folders = HashSet<String>()
        return paths.map { path ->
            require(fits(path) && Normalizer.isNormalized(path, Normalizer.Form.NFC)) { "Bad path" }
            val parts = path.split('/').map { part -> requireNotNull(FileNames.received(part)) { "Bad part" } }
            var folder = ""
            for (part in parts.dropLast(1)) {
                folder += fold(part)
                folders.add(folder)
                folder += "/"
            }
            require(files.add(folder + fold(parts.last()))) { "Twice" }
            parts.joinToString("/")
        }.also { require(files.none(folders::contains)) { "A file and a folder" } }
    }

    fun top(path: String) = path.substringBefore('/')

    fun isInFolder(path: String) = '/' in path

    /** The top folders of these paths. */
    fun tops(paths: List<String>): List<String> = paths.filter(::isInFolder).map(::top).distinct()

    /** Whether it may travel at all: neither too long nor too deep. */
    fun fits(path: String) = path.count { it == '/' } < MAX_PARTS && path.toByteArray().size <= MAX_BYTES

    fun isClutter(name: String) = name.lowercase(Locale.ROOT) in clutter

    /** Names that differ only in this way are the same to Windows and to a memory card. */
    private fun fold(name: String) = name.uppercase(Locale.ROOT).lowercase(Locale.ROOT)

    /** The names in one folder of this phone, as they travel. No two are the same. */
    class Names {
        private val taken = HashSet<String>()

        fun next(name: String): String {
            val whole = FileNames.outgoing(Normalizer.normalize(name, Normalizer.Form.NFC))
            var candidate = whole
            var number = 0
            while (!taken.add(fold(candidate))) candidate = FileNames.numbered(whole, ++number)
            return candidate
        }
    }
}
