package com.clipcascade.held

import android.content.Context
import android.util.Log
import com.clipcascade.AsyncStorageBridge
import com.clipcascade.EncryptedFolder
import java.io.IOException
import javax.crypto.AEADBadTagException

/** The secrets of links, encrypted like the history, in a folder of their own. */
internal class AndroidLinkVault(private val context: Context, private val saved: AsyncStorageBridge) : HeldLinks.Vault {
    override val server get() = saved.getValue("server_url").orEmpty().trim().trimEnd('/')
    override val user get() = saved.getValue("username").orEmpty()

    override fun read(): String? = opening {
        try {
            files.readText(context, LIST)
        } catch (error: Exception) {
            if (error !is AEADBadTagException && error !is IllegalStateException) throw error
            // The key is gone, and with it the secrets. Others still have the links, which can be deleted here.
            files.clear(context)
            null
        }
    }

    override fun write(text: String) = opening { files.writeText(context, LIST, text) }

    /** The phone's store for keys has errors of its own. Some of them pass. */
    private fun <T> opening(action: () -> T): T = try {
        action()
    } catch (error: Exception) {
        Log.w("FileSharing", "The links cannot be opened (${error.javaClass.simpleName})")
        throw error as? IOException ?: IOException(error)
    }

    private companion object {
        const val LIST = "list"
        val files = EncryptedFolder("links", "ClipCascade.links.v1")
    }
}
