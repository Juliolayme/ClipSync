package com.clipcascade.share

/** Something in a folder, as the app that keeps the folder describes it. [size] is null when it cannot tell. */
internal class ShareEntry(val id: String, val name: String, val isFolder: Boolean, val size: Long?)

/** [path] begins with the name of the chosen folder. share-core.js makes names of it that every device can save. */
internal class ShareFound(val id: String, val path: String, val size: Long)

/**
 * Everything in a chosen folder. [list] answers what one folder holds. It ends with one file more than [limit],
 * because then the folder is too large in any case. feat/n3-android has FolderCount for the same.
 */
internal class ShareFolderList(private val limit: Int, private val list: (String) -> List<ShareEntry>) {
    val files = ArrayList<ShareFound>()

    /** Could not be read, or lies too deep. */
    var leftOut = 0
        private set

    // A folder that leads back to itself must not be followed forever.
    private val seen = HashSet<String>()

    fun read(id: String, path: String, depth: Int = 1) {
        if (!seen.add(id) || files.size > limit) return
        val entries = try {
            list(id)
        } catch (error: Exception) {
            if (depth == 1) throw error
            leftOut++
            return
        }
        for (entry in entries.sortedBy { it.name }) {
            if (entry.name.isEmpty() || entry.name.lowercase() in CLUTTER) continue
            val place = "$path/${entry.name.replace('/', '_')}"
            when {
                files.size > limit -> return
                depth == MAX_DEPTH || (!entry.isFolder && (entry.size == null || entry.size < 0)) -> leftOut++
                entry.isFolder -> read(entry.id, place, depth + 1)
                else -> files.add(ShareFound(entry.id, place, entry.size!!))
            }
        }
    }

    private companion object {
        const val MAX_DEPTH = 32
        val CLUTTER = setOf(".ds_store", "thumbs.db", "desktop.ini")
    }
}
