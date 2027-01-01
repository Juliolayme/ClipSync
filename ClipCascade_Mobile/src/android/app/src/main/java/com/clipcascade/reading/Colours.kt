package com.clipcascade.reading

/** From the colours of Android (and of Java) to grey levels. */
internal object Colours {
    /**
     * Writes the first [count] of [colours] into [grey], beginning at the point [at]. What is see-through lets
     * the level [behind] shine through. Counts as in Pillow.
     */
    fun toGrey(colours: IntArray, count: Int, grey: Grey, at: Int, behind: Int) {
        for (i in 0 until count) {
            val colour = colours[i]
            val cover = colour ushr 24
            fun part(shift: Int): Int {
                val level = (colour shr shift) and 0xff
                if (cover == 255) return level
                val sum = level * cover + behind * (255 - cover) + 128
                return (sum + (sum shr 8)) shr 8
            }
            grey.levels[at + i] = ((part(16) * 19595 + part(8) * 38470 + part(0) * 7471 + 0x8000) shr 16).toByte()
        }
    }
}
