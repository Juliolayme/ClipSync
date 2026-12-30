package com.clipcascade.files

/** Something in a folder, as the app that keeps the folder describes it. [size] is null when it cannot tell. */
internal class FolderEntry(val id: String, val name: String, val isFolder: Boolean, val size: Long?)

/** A file somewhere in a chosen folder: [id] opens it, [path] is what it is called on the other device. */
internal class FoundFile(val id: String, val path: String, val size: Long)

/** What is in a chosen folder. [leftOut] could not be read, or lies too deep. */
internal class FolderContent(val name: String, val files: List<FoundFile>, val leftOut: Int) {
    val bytes = files.sumOf { it.size }
}

internal class TooManyFiles : Exception()

/**
 * Goes through a folder with everything in it. [list] answers what one folder holds, or throws
 * when it may not be read. [progress] hears how many files there are so far, and ends it with an exception.
 */
internal class FolderCount(
    private val limit: Int = MAX_LISTED, private val progress: (Int) -> Unit = {}, private val list: (String) -> List<FolderEntry>,
) {
    private val files = ArrayList<FoundFile>()
    private var leftOut = 0

    // A folder that leads back to itself must not be followed forever.
    private val seen = HashSet<String>()

    fun of(id: String, name: String): FolderContent {
        val top = FilePaths.Names().next(name)
        enter(id, top)
        return FolderContent(top, files, leftOut)
    }

    private fun enter(id: String, path: String) {
        if (!seen.add(id)) return
        val entries = try {
            list(id)
        } catch (_: SecurityException) {
            leftOut++
            return
        } catch (_: IllegalArgumentException) {
            leftOut++
            return
        } catch (_: java.io.IOException) {
            leftOut++
            return
        }
        val names = FilePaths.Names()
        for (entry in entries.filterNot { it.name.isEmpty() || (!it.isFolder && FilePaths.isClutter(it.name)) }.sortedBy { it.name }) {
            val place = "$path/${names.next(entry.name)}"
            when {
                entry.isFolder && FilePaths.fits("$place/x") -> enter(entry.id, place)
                entry.isFolder || !FilePaths.fits(place) || entry.size == null || entry.size < 0 -> leftOut++
                files.size == limit -> throw TooManyFiles()
                else -> files.add(FoundFile(entry.id, place, entry.size))
            }
        }
        progress(files.size)
    }
}
