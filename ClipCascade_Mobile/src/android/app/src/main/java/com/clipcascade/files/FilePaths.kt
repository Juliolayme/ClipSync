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
     * Names that only become the same by the rules of this phone get a number.
     */
    fun check(paths: List<String>): List<String> {
        val files = HashSet<String>()
        val folders = HashSet<String>()
        for (path in paths) {
            require(fits(path) && Normalizer.isNormalized(path, Normalizer.Form.NFC)) { "Bad path" }
            val name = path.lowercase(Locale.ROOT)
            require(files.add(name)) { "Twice" }
            var end = name.lastIndexOf('/')
            while (end > 0 && folders.add(name.substring(0, end))) end = name.lastIndexOf('/', end - 1)
        }
        require(files.none(folders::contains)) { "A file and a folder" }
        val top = Place("")
        return paths.map { path ->
            val parts = path.split('/')
            var folder = top
            for (part in parts.dropLast(1)) folder = folder.inside.getOrPut(part) { Place("${folder.path}${folder.names.received(part)}/") }
            folder.path + folder.names.received(parts.last())
        }
    }

    /** A folder as it is called here. [inside]: its folders, by what they are called over there. */
    private class Place(val path: String) {
        val names = Names()
        val inside = HashMap<String, Place>()
    }

    fun top(path: String) = path.substringBefore('/')

    fun isInFolder(path: String) = '/' in path

    /** The top folders of these paths. */
    fun tops(paths: List<String>): List<String> = paths.filter(::isInFolder).map(::top).distinct()

    /** Whether it may travel at all: neither too long nor too deep. */
    fun fits(path: String) = path.count { it == '/' } < MAX_PARTS && path.toByteArray().size <= MAX_BYTES

    fun isClutter(name: String) = name.lowercase(Locale.ROOT) in clutter

    /** The names in one folder, as they travel or as they are saved. No two are the same. */
    class Names {
        private val taken = HashMap<String, Int>()

        fun next(name: String) = unique(requireNotNull(withDots(Normalizer.normalize(name, Normalizer.Form.NFC), FileNames::outgoing)))

        fun received(name: String) = unique(requireNotNull(withDots(name, FileNames::received)) { "Bad part" })

        /** In a folder a name keeps the dots it begins with. Alone, .gitignore would become _file.gitignore. */
        private fun withDots(name: String, change: (String) -> String?): String? {
            val rest = name.trimStart('.')
            return if (rest.isEmpty()) change(name) else change(rest)?.let { FileNames.shortened(name.dropLast(rest.length) + it) }
        }

        private fun unique(name: String): String {
            var candidate = name
            // The same but for upper and lower case is the same to Windows and to a memory card.
            while (candidate.lowercase(Locale.ROOT) in taken) {
                val number = taken.getValue(name.lowercase(Locale.ROOT))
                taken[name.lowercase(Locale.ROOT)] = number + 1
                candidate = FileNames.numbered(name, number)
            }
            taken[candidate.lowercase(Locale.ROOT)] = 1
            return candidate
        }
    }
}
