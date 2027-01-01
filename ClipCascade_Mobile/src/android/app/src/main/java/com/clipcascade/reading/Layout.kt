package com.clipcascade.reading

import kotlin.math.max
import kotlin.math.min

internal data class Box(val left: Int, val top: Int, val right: Int, val bottom: Int)

/** Words of one line that stand close together. */
internal data class Piece(val box: Box, val text: String) {
    val height get() = box.bottom - box.top

    fun sharedHeight(other: Piece) = min(box.bottom, other.box.bottom) - max(box.top, other.box.top)

    /** On the same row. Numbers are lower than letters like Ấ and g, so compare what they have in common. */
    fun beside(other: Piece) = sharedHeight(other) > 0.6 * min(height, other.height)
}

internal fun List<Int>.median(): Double = sorted().let { (it[(size - 1) / 2] + it[size / 2]) / 2.0 }

/**
 * Puts the pieces of text found on a picture in the order a person reads them. Tesseract finds the words, but
 * reads straight across a list and the page next to it when their lines happen to be level.
 * The same as ClipCascade_Desktop/src/ocr/layout.py.
 */
internal object Layout {
    private const val MANY = 500 // More pieces than on a full screen of small text. They are read row by row, to stay quick.
    private const val FEW_WORDS = 4 // Vietnamese syllables count as words. The lines of an article have more.
    private const val WIDE = 1.5 // Times the height of a line. Words of one sentence never stand this far apart.
    private val blank = Regex("\\s+")

    /** Cuts a line of words where there is a wide gap. */
    fun pieces(words: List<Word>): List<Piece> {
        val height = words.map { it.box.bottom - it.box.top }.median()
        val parts = mutableListOf(mutableListOf(words[0]))
        for ((before, word) in words.zipWithNext()) {
            if (word.box.left - before.box.right > WIDE * height) parts += mutableListOf<Word>()
            parts.last() += word
        }
        return parts.map { part ->
            val boxes = part.map { it.box }
            Piece(Box(boxes.minOf { it.left }, boxes.minOf { it.top }, boxes.maxOf { it.right }, boxes.maxOf { it.bottom }),
                part.joinToString(" ") { it.text })
        }
    }

    /** Cuts where nothing stands for at least this gap. [start] and [end] say along which direction. */
    private fun split(found: List<Piece>, gap: Double, start: (Piece) -> Int, end: (Piece) -> Int): List<List<Piece>> {
        val parts = mutableListOf<MutableList<Piece>>()
        var reached = 0
        for (piece in found.sortedBy(start)) {
            if (parts.isEmpty() || start(piece) - reached >= gap) {
                parts += mutableListOf<Piece>()
                reached = end(piece)
            }
            parts.last() += piece
            reached = max(reached, end(piece))
        }
        return parts
    }

    private fun countWords(text: String) = text.trim().split(blank).count { it.isNotEmpty() }

    /**
     * Whether these are the numbers next to the goods, which belong on their rows. A title or a total between
     * the columns may be among them, so look at what shares a row with the others.
     */
    private fun areAmounts(cells: List<Piece>, others: List<Piece>): Boolean {
        val level = cells.filter { cell -> others.any(cell::beside) }
        // A single 1 is easily taken for another sign.
        val numbers = cells.filter { it.text.length <= 2 || (it.text.any(Char::isDigit) && countWords(it.text) <= 3) }
        return level.size > 1 && numbers.count { it in level } >= max(0.5 * level.size, 0.6 * numbers.size)
    }

    /** Whether these are what was filled in next to the names of the fields, row for row and in a few words. */
    private fun areAnswers(cells: List<Piece>, others: List<Piece>): Boolean {
        fun fits(some: List<Piece>, rest: List<Piece>) = some.sumOf { countWords(it.text) } <= FEW_WORDS * some.size &&
            some.count { piece -> rest.any(piece::beside) } >= 0.8 * some.size
        return cells.size > 1 && fits(cells, others) && fits(others, cells)
    }

    /** Two columns, and not the messages of two people, who write below each other. */
    private fun sideBySide(one: List<Piece>, other: List<Piece>): Boolean {
        val (few, many) = if (other.size < one.size) other to one else one to other
        return few.count { piece -> many.any { piece.sharedHeight(it) > 0 } } >= max(2.0, 0.3 * few.size)
    }

    private fun columns(found: List<Piece>, height: Double): List<List<Piece>> {
        val result = mutableListOf<List<Piece>>()
        for (column in split(found, WIDE * height, { it.box.left }, { it.box.right })) {
            val before = result.lastOrNull()
            if (before != null && (areAmounts(column, before) || areAnswers(column, before) || !sideBySide(before, column))) {
                result[result.size - 1] = before + column
            } else {
                result += column
            }
        }
        return result
    }

    private fun gaps(rows: List<List<Piece>>) =
        rows.zipWithNext { above, below -> below.minOf { it.box.top } - above.maxOf { it.box.bottom } }

    /** Cuts in two at the widest gap between two rows. */
    private fun bands(found: List<Piece>): List<List<Piece>> {
        val rows = split(found, 1.0, { it.box.top }, { it.box.bottom })
        if (rows.size < 2) return listOf(found)
        val cut = gaps(rows).let { it.indexOf(it.max()) } + 1
        return listOf(rows.take(cut).flatten(), rows.drop(cut).flatten())
    }

    /** The parts that are read one after the other. None of them has columns any more. */
    private fun inOrder(found: List<Piece>, height: Double): List<List<Piece>> {
        if (found.size > MANY) return listOf(found)
        val waiting = mutableListOf(found)
        val result = mutableListOf<List<Piece>>()
        while (waiting.isNotEmpty()) {
            val part = waiting.removeAt(waiting.size - 1)
            val smaller = columns(part, height).takeIf { it.size > 1 } ?: bands(part)
            if (smaller.size == 1) result += part else waiting += smaller.asReversed()
        }
        return result
    }

    /** The text of all pieces. */
    fun asText(found: List<Piece>): String {
        if (found.isEmpty()) return ""
        val rows = mutableListOf<MutableList<Piece>>()
        for (part in inOrder(found, found.map { it.height }.median())) {
            val first = rows.size
            for (piece in part.sortedBy { it.box.top + it.box.bottom }) {
                if (rows.size > first && rows.last().last().beside(piece)) rows.last() += piece else rows += mutableListOf(piece)
            }
        }
        return write(rows.map { row -> row.sortedBy { it.box.left } })
    }

    /** One line for a row, and an empty one where there is more room than usual or another column begins. */
    private fun write(rows: List<List<Piece>>): String {
        val gaps = gaps(rows)
        val level = rows.map { it[0].height }.median()
        val usual = gaps.filter { it >= -level }.ifEmpty { listOf(0) }.median()
        val lines = rows.map { row -> row.joinToString(" ") { it.text } }
        return buildString {
            append(lines[0])
            for ((gap, line) in gaps.zip(lines.drop(1))) {
                append(if (gap < -level || gap > max(level, 1.8 * usual)) "\n\n" else "\n").append(line)
            }
        }
    }
}
