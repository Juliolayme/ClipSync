package com.clipcascade.keys

import com.clipcascade.files.FileCrypto
import java.text.Normalizer

/** What a new password has to be like, docs/v1/KEYS.md, section 3. [common] has the lines of common_passwords.txt. */
internal class NewPassword(private val common: Set<String>) {
    /** Null, or why it is refused: "characters", "short", "long" or "common". */
    fun refused(password: String): String? {
        if (hasHalfAPair(password)) return "characters"
        val normal = Normalizer.normalize(password, Normalizer.Form.NFC)
        val length = normal.codePointCount(0, normal.length)
        return when {
            length < SHORTEST -> "short"
            length > LONGEST -> "long"
            normal.map { if (it in 'A'..'Z') it + 32 else it }.joinToString("") in common -> "common"
            else -> null
        }
    }

    companion object {
        private const val SHORTEST = 10
        private const val LONGEST = 200
        private const val LENGTH = 16
        private const val SIGNS = "abcdefghjkmnpqrstuvwxyz23456789" // Without i, l, o, 0 and 1.
        private val EASY = Regex("[!-~]([ -~]*[!-~])?")

        fun common(text: String): Set<String> = text.lineSequence().filterTo(HashSet()) { it.isNotEmpty() }

        /** Whether it is easy to mistype on another device. Looked at only when nothing refused it. */
        fun warned(password: String) = !EASY.matches(password)

        fun generate(random: () -> Int = { FileCrypto.randomBytes(1)[0].toInt() and 255 }): String {
            val password = StringBuilder()
            while (password.length < LENGTH) {
                val value = random()
                if (value < 8 * SIGNS.length) password.append(SIGNS[value % SIGNS.length])
            }
            return password.toString()
        }

        private fun hasHalfAPair(text: String): Boolean {
            var index = 0
            while (index < text.length) {
                val isPair = Character.isHighSurrogate(text[index]) && index + 1 < text.length && Character.isLowSurrogate(text[index + 1])
                if (!isPair && Character.isSurrogate(text[index])) return true
                index += if (isPair) 2 else 1
            }
            return false
        }
    }
}
