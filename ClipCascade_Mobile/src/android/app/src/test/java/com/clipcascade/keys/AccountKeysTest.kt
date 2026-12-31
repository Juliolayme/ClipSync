package com.clipcascade.keys

import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import java.io.File
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.longOrNull
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

internal val root = File(System.getProperty("clipcascade.root")!!)
internal val vectors = parseObject(File(root, "docs/v1/keys_vectors.json").readText())
internal fun JsonObject.list(name: String) = (this[name] as JsonArray).map { it as JsonObject }
internal fun bytes(text: String?): ByteArray = java.util.Base64.getUrlDecoder().decode(text)

/** Section 3 of docs/v1/KEYS.md against docs/v1/keys_vectors.json. */
class AccountKeysTest {
    private val key = bytes(vectors.text("accountKey"))
    private val keyId = vectors.text("keyId")!!

    @Test fun passwords() {
        for (one in vectors.list("passwords")) {
            val name = one.text("name")
            val rounds = (one["rounds"] as JsonPrimitive).longOrNull
            val stretched = AccountKeys.stretch(one.text("password")!!, AccountKeys.settings(one.text("salt"), rounds), rounds!!.toInt())
            assertArrayEquals(name, bytes(one.text("stretched")), stretched)
            assertEquals(name, one.text("proof"), AccountKeys.proof(stretched))
            assertEquals(name, one.text("wrapped"), AccountKeys.box(stretched, key, bytes(one.text("nonce"))))
            assertArrayEquals(name, key, AccountKeys.openBox(stretched, keyId, one.text("wrapped")!!))
        }
    }

    @Test fun theNameOfTheKey() = assertEquals(keyId, Letters.of(AccountKeys.keyId(key)))

    @Test fun boxesThatDoNotOpen() {
        val stretched = bytes(vectors.list("passwords")[0].text("stretched"))
        for (one in vectors.list("badBoxes")) {
            assertThrows(one.text("name"), Exception::class.java) {
                AccountKeys.openBox(stretched, one.text("keyId")!!, one.text("wrapped")!!)
            }
        }
    }

    @Test fun refusedSettings() {
        for (one in vectors.list("refusedSettings")) {
            val salt = (one["salt"] as JsonPrimitive).takeIf { it.isString }?.contentOrNull
            val rounds = (one["rounds"] as JsonPrimitive).takeIf { !it.isString }?.longOrNull
            assertThrows(one.text("name"), IllegalArgumentException::class.java) { AccountKeys.settings(salt, rounds) }
        }
    }

    @Test fun newPasswords() {
        val rules = NewPassword(NewPassword.common(File(root, "docs/v1/common_passwords.txt").readText()))
        for (one in vectors.list("newPasswords")) {
            val password = one.text("password")!!
            assertEquals(password, (one["refused"] as JsonPrimitive).contentOrNull, rules.refused(password))
            assertEquals(password, (one["warned"] as JsonPrimitive).boolean, NewPassword.warned(password))
        }
    }

    @Test fun theListInTheAppIsTheSharedOne() = assertArrayEquals(
        File(root, "docs/v1/common_passwords.txt").readBytes(),
        File(root, "ClipCascade_Mobile/src/android/app/src/main/assets/common_passwords.txt").readBytes(),
    )

    @Test fun generatedPasswords() {
        for (one in (vectors["generated"] as JsonObject).list("cases")) {
            val random = bytes(one.text("random")).iterator()
            assertEquals(one.text("password"), NewPassword.generate { random.next().toInt() and 255 })
        }
        val made = List(200) { NewPassword.generate() }
        assertEquals(200, made.toSet().size)
        assertTrue(made.all { Regex("[a-hjkmnp-z2-9]{16}").matches(it) })
    }

    @Test fun whatSigningInKeepsBetweenItsSteps() {
        val work = KeyWork()
        val one = vectors.list("passwords")[0]
        val first = work.password(one.text("password")!!, one.text("salt"), 1_000_000)
        assertEquals(one.text("proof"), first.proof)
        assertThrows(Exception::class.java) { work.key(first.id) }
        assertTrue(work.openBox(first.id, keyId, one.text("wrapped")!!))
        assertArrayEquals(key, work.key(first.id))
        assertFalse(work.openBox(first.id, keyId, vectors.list("badBoxes")[2].text("wrapped")!!))
        assertThrows(Exception::class.java) { work.key(first.id) }

        // A new password, and the other devices that open the box of it.
        val new = work.password("k7mvq2xw9thc4npz", null, null)
        assertEquals(AccountKeys.ROUNDS, new.rounds)
        val box = work.makeKey(new.id)
        val other = work.password("k7mvq2xw9thc4npz", new.salt, new.rounds.toLong())
        assertEquals(new.proof, other.proof)
        assertNotEquals(new.id, other.id)
        assertTrue(work.openBox(other.id, box.keyId, box.wrapped))
        assertArrayEquals(work.key(new.id), work.key(other.id))
        work.forget(new.id)
        assertThrows(Exception::class.java) { work.key(new.id) }
        assertEquals(32, work.key(other.id).size)
        assertThrows(Exception::class.java) { work.password("a", "AAEC", 1_000_000) }
    }
}
