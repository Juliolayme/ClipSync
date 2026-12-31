package com.clipcascade.held

import java.io.IOException

/** What a phone keeps of its links. [broken] is a disk that takes nothing more. */
internal class TestVault(override var server: String = "https://clip.example.org", override var user: String = "an") : HeldLinks.Vault {
    @Volatile var text: String? = null
    @Volatile var broken = false

    override fun read() = text
    override fun write(text: String) {
        if (broken) throw IOException("No space")
        this.text = text
    }
}
