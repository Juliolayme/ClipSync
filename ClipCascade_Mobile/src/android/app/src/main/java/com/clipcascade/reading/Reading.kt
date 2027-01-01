package com.clipcascade.reading

import kotlin.math.max
import kotlin.math.min

/**
 * Reads the text on a picture. The same as ClipCascade_Desktop/src/ocr/reading.py, where the numbers were tried
 * out; docs/v1/ocr_trial measures both with the same 40 pictures.
 */
internal object Reading {
    private const val MAX_CHARS = 100_000 // More than can be read on a picture of the size allowed.
    private const val SURE = 75 // Tesseract's own confidence. Text it reads correctly nearly always has more than 90.
    private const val WELL_READ = 88 // Below this for the whole picture, it is prepared in another way and read once more.
    private const val SURE_OF_NUMBER = 30
    private const val SPECK = 0.45 // Of the height of a line. A digit has about 0.6, an accent 0.2.
    private const val VERY_SURE = 85 // For what is found only when the rest is looked at once more.
    private const val LEFT_OVER = 0.01 // Of all that is dark. Less than this can only be specks.
    private const val NOT_GRAIN = 60 // Grass or grain, read as if it were scattered words, gives 20 to 40.
    private const val FEW = 4
    private const val FEW_SURE = 70 // A line with fewer letters has to be this sure: often it is an icon or a corner.

    /**
     * The text on a picture, "" if there is none. [onBlack] gives the same picture for a dark page if parts of it
     * are see-through, and null otherwise.
     */
    fun read(finder: WordFinder, picture: Grey, onBlack: () -> Grey? = { null }): String {
        fun prepared(oneSurface: Boolean) =
            Preparation.prepare(picture, oneSurface) ?: onBlack()?.let { Preparation.prepare(it, oneSurface) }

        var best = Result(finder, prepared(false))
        if (best.sure < WELL_READ) {
            val again = Result(finder, prepared(true))
            if (again.weight > best.weight || best.picture == null) best = again
        }
        var found = withoutSpecks(best.found)
        // To Tesseract a few short words are not a page, and a narrow column of numbers may be a drawing.
        best.whatIsLeft()?.let { rest ->
            val more = Result(finder, rest, sparse = true, atLeast = if (found.isEmpty()) 0 else VERY_SURE)
            if (found.isNotEmpty()) found = found + worthAdding(more.found, found) else if (more.sure > NOT_GRAIN) found = more.found
        }
        // A number that is hard to read is still better than one that is missing without a word.
        val numbers = if (found.isEmpty()) emptyList()
            else worthAdding(best.numbers, found).filter { number -> found.any(number::beside) }
        return Layout.asText(found + numbers).take(MAX_CHARS)
    }

    private fun bare(text: String) = text.replace(" ", "")

    private fun lineHeight(found: List<Piece>) = found.map { it.height }.median()

    /** Leaves out short pieces much smaller than the rest: marks of letters, taken for letters of their own. */
    fun withoutSpecks(found: List<Piece>): List<Piece> {
        if (found.isEmpty()) return found
        val line = lineHeight(found)
        return found.filter { bare(it.text).length > 2 * FEW || it.height > SPECK * line }
    }

    /**
     * What of a second look is text. Not one letter, which is more often a corner, though a digit can be how many
     * of something. Not the marks of letters that were read already: they are much smaller than a line, or read
     * as many signs and few letters.
     */
    fun worthAdding(more: List<Piece>, found: List<Piece>): List<Piece> {
        val line = lineHeight(found)
        return more.filter { piece ->
            val chars = bare(piece.text)
            piece.height > SPECK * line && (chars.length > 1 || chars.all(Char::isDigit)) &&
                chars.count(Char::isLetterOrDigit) > chars.length / 2.0
        }
    }

    /** The words of a line, without what was a frame, an icon or a speck and not a letter. */
    fun withoutMarks(line: List<Word>): List<Word> {
        fun isMark(word: Word) = word.sure < SURE && word.text.none(Char::isLetterOrDigit)
        val kept = line.dropWhile(::isMark).dropLastWhile(::isMark)
        val letters = kept.map { word -> word.text.count(Char::isLetterOrDigit) }
        val count = letters.sum()
        if (count == 0) return emptyList()
        val sure = kept.zip(letters) { word, size -> size * word.sure }.sum() / count
        return if (sure >= (if (count < FEW) FEW_SURE.toDouble() else SURE / 2.0)) kept else emptyList()
    }

    /** What was seen on a prepared picture. Lines that Tesseract is less sure of than [atLeast] do not count. */
    private class Result(finder: WordFinder, val picture: Grey?, sparse: Boolean = false, atLeast: Int = 0) {
        val found = mutableListOf<Piece>() // The pieces of text that are worth showing.
        val numbers = mutableListOf<Piece>() // Pieces that were not sure enough, but are numbers.
        private val seen: List<Word> // Every word, whatever it was.

        init {
            val lines = if (picture == null) emptyList() else finder.lines(picture, sparse)
            seen = lines.flatten()
            for (line in lines) {
                val kept = withoutMarks(line)
                if (kept.isNotEmpty() && kept.minOf { it.sure } >= atLeast) {
                    found += Layout.pieces(kept)
                } else if (line.size == 1 && line[0].sure >= SURE_OF_NUMBER && line[0].text.any(Char::isDigit)) {
                    numbers += Layout.pieces(line)
                }
            }
        }

        val sure: Double = seen.sumOf { it.text.length }.let { letters ->
            if (letters == 0) 0.0 else seen.sumOf { it.text.length * it.sure } / letters
        }
        val weight get() = found.sumOf { it.text.length } * sure

        /** The picture without the words that were seen, or null if hardly anything is left on it. */
        fun whatIsLeft(): Grey? {
            if (picture == null) return null
            val rest = Grey(picture.width, picture.height, picture.levels.copyOf())
            for ((_, _, box) in seen) {
                val (left, right) = max(0, box.left - 3) to min(rest.width, box.right + 4)
                for (y in max(0, box.top - 3) until min(rest.height, box.bottom + 4)) {
                    if (left < right) rest.levels.fill(-1, y * rest.width + left, y * rest.width + right)
                }
            }
            fun dark(grey: Grey) = grey.levels.count { it >= 0 } // Below 128.
            return rest.takeIf { dark(rest) > LEFT_OVER * dark(picture) }
        }
    }
}
