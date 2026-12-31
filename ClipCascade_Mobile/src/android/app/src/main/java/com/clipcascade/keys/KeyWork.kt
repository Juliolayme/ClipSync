package com.clipcascade.keys

import com.clipcascade.files.FileCrypto

/**
 * What signing in and moving an account need between two steps: M and the account's key. They stay on this side, and
 * the screens only get a name for them, until they are kept or forgotten.
 */
internal class KeyWork {
    private class Work(val stretched: ByteArray?, var key: ByteArray? = null)

    private val all = HashMap<String, Work>()

    private fun add(work: Work): String = Letters.of(FileCrypto.randomBytes(16)).also { synchronized(this) { all[it] = work } }

    @Synchronized private fun get(id: String) = requireNotNull(all[id]) { "Forgotten" }

    class Password(val id: String, val proof: String, val salt: String, val rounds: Int)

    /** A typed password. Without a [salt] it is a new one, which gets its own. Takes seconds. */
    fun password(password: String, salt: String?, rounds: Long?): Password {
        val bytes = if (salt == null) AccountKeys.newSalt() else AccountKeys.settings(salt, rounds)
        val count = if (salt == null) AccountKeys.ROUNDS else requireNotNull(rounds).toInt()
        val stretched = AccountKeys.stretch(password, bytes, count)
        return Password(add(Work(stretched)), AccountKeys.proof(stretched), Letters.of(bytes), count)
    }

    /** A key that came without a password, in the box of a scanned code. */
    fun scanned(key: ByteArray): String = add(Work(null, key))

    class Box(val keyId: String, val wrapped: String)

    /** Makes a new key for the account, and its box. */
    fun makeKey(id: String): Box {
        val work = get(id)
        val key = AccountKeys.newKey()
        val wrapped = AccountKeys.box(requireNotNull(work.stretched) { "No password" }, key)
        synchronized(this) { work.key = key }
        return Box(Letters.of(AccountKeys.keyId(key)), wrapped)
    }

    /** False when the box does not open. */
    fun openBox(id: String, keyId: String, wrapped: String): Boolean {
        val work = get(id)
        val key = try {
            AccountKeys.openBox(requireNotNull(work.stretched) { "No password" }, keyId, wrapped)
        } catch (_: Exception) {
            null
        }
        synchronized(this) { work.key = key }
        return key != null
    }

    @Synchronized fun key(id: String): ByteArray = requireNotNull(get(id).key) { "No key" }.copyOf()

    @Synchronized fun forget(id: String) {
        val work = all.remove(id) ?: return
        work.stretched?.fill(0)
        work.key?.fill(0)
    }
}
