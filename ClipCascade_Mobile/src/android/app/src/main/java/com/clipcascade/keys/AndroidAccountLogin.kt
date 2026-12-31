package com.clipcascade.keys

import com.clipcascade.AsyncStorageBridge
import com.clipcascade.ProtectedStorage
import java.util.concurrent.ConcurrentHashMap

/** The login of an account with its own key, as this phone keeps it. */
internal class AndroidAccountLogin(val keyId: String, val key: ByteArray) {
    companion object {
        /** Null for an account without one. Throws when the login has ended and its key is gone. */
        fun login(storage: AsyncStorageBridge): AndroidAccountLogin? {
            val keyId = ProtectedStorage.read(storage, ProtectedStorage.ACCOUNT_KEY_ID)
            if (keyId.isNullOrEmpty()) return null
            return AndroidAccountLogin(keyId, Letters.read(ProtectedStorage.read(storage, ProtectedStorage.ACCOUNT_KEY), KEY_LENGTH))
        }

        /** In one step, so that a phone never has half of a login. */
        fun keep(storage: AsyncStorageBridge, key: ByteArray) = ProtectedStorage.write(
            storage, mapOf(
                ProtectedStorage.ACCOUNT_KEY to Letters.of(key), ProtectedStorage.ACCOUNT_KEY_ID to Letters.of(AccountKeys.keyId(key)),
                "hashed_password" to "", "password" to "",
            )
        )
    }
}

/** The connections of the sync service that carry sealed packets. File sharing has its own. */
internal object AndroidSealedLines {
    private val lines = ConcurrentHashMap<String, SealedLine>()

    /** What the other devices call it, which is also what it is called here. */
    fun open(key: ByteArray): String = SealedLine(key).also { lines[it.name] = it }.name

    fun get(name: String): SealedLine = checkNotNull(lines[name]) { "This connection has ended" }

    fun close(name: String) {
        lines.remove(name)
    }

    fun closeAll() = lines.clear()
}
