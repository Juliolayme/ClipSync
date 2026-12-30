package com.clipcascade.files

/** Names of files that travel between devices, with the same rules as BinaryProtocol.js. */
internal object FileNames {
    private const val MAX_BYTES = 255
    private val control = Regex("[/\\\\:\\u0000-\\u001f\\u007f]")
    private val direction = Regex("[\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]")
    private val unsupported = Regex("[<>\"|?*]")
    private val trailing = Regex("[ .]+$")
    private val reserved = Regex(
        "(CON|PRN|AUX|NUL|CONIN\\$|CONOUT\\$|COM[1-9\\u00b9\\u00b2\\u00b3]|LPT[1-9\\u00b9\\u00b2\\u00b3])",
        RegexOption.IGNORE_CASE,
    )

    /** The name to save a received file under, or null for a name nobody sends by accident. */
    fun received(name: String): String? {
        if (name.isEmpty() || name == "." || name == ".." || hasLoneSurrogate(name)) return null
        if (control.containsMatchIn(name) || direction.containsMatchIn(name)) return null
        return presentable(name)
    }

    /** What to call one of this phone's files on the other device. */
    fun outgoing(name: String): String {
        val whole = if (hasLoneSurrogate(name)) String(name.toByteArray(Charsets.UTF_8), Charsets.UTF_8) else name
        return presentable(whole.replace(control, "_").replace(direction, "").ifEmpty { "file" })
    }

    /** "photo (2).jpg", still within the allowed length. */
    fun numbered(name: String, number: Int): String {
        val dot = name.lastIndexOf('.')
        val ending = if (dot > 0 && dot < name.length - 1) name.substring(dot).takeIf { size(it) < MAX_BYTES / 2 }.orEmpty() else ""
        val suffix = " ($number)$ending"
        return cut(name.removeSuffix(ending), maxOf(1, MAX_BYTES - size(suffix))) + suffix
    }

    private fun presentable(name: String): String {
        var result = name.replace(unsupported, "_").replace(trailing, "").ifEmpty { "file" }
        val dot = result.indexOf('.').let { if (it < 0) result.length else it }
        val stem = result.substring(0, dot).trimEnd(' ')
        if (stem.isEmpty() || reserved.matches(stem)) result = "_" + stem.ifEmpty { "file" } + result.substring(dot)
        return shortened(result)
    }

    /** Within the allowed length, with its ending. */
    fun shortened(name: String): String {
        if (size(name) <= MAX_BYTES) return name
        val end = name.lastIndexOf('.')
        val ending = if (end > 0 && size(name.substring(end)) < MAX_BYTES) name.substring(end) else ""
        return cut(name.removeSuffix(ending), MAX_BYTES - size(ending)) + ending
    }

    private fun size(text: String) = text.toByteArray(Charsets.UTF_8).size

    /** Never cuts a character in two. */
    private fun cut(text: String, bytes: Int): String {
        var end = 0
        var used = 0
        while (end < text.length) {
            val next = end + Character.charCount(text.codePointAt(end))
            used += size(text.substring(end, next))
            if (used > bytes) break
            end = next
        }
        return text.substring(0, end).replace(trailing, "").ifEmpty { "f" }
    }

    private fun hasLoneSurrogate(text: String): Boolean {
        var index = 0
        while (index < text.length) {
            val point = text.codePointAt(index)
            if (point in 0xd800..0xdfff) return true
            index += Character.charCount(point)
        }
        return false
    }
}
