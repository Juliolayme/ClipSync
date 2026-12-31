package com.clipcascade.held

import java.io.IOException

/** What a phone keeps of its links. [broken] is a disk that takes nothing more, [locked] a phone that cannot open it. */
internal class TestVault(override var server: String = "https://clip.example.org", override var user: String = "an") : HeldLinks.Vault {
    @Volatile var text: String? = null
    @Volatile var broken = false
    @Volatile var locked = false

    override fun read(): String? {
        if (locked) throw IOException("No key")
        return text
    }

    override fun write(text: String) {
        if (broken) throw IOException("No space")
        this.text = text
    }
}
