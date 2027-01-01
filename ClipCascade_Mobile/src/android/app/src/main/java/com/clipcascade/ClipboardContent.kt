package com.clipcascade

import android.content.ClipData
import android.content.ClipDescription
import android.content.ContentResolver
import android.content.Intent
import android.net.Uri
import android.os.PersistableBundle
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.WritableMap

/**
 * Keep URI collections structured: commas are valid characters inside a URI.
 * [sensitive] is what the copying app declared; apps are free not to declare it.
 */
data class ClipboardContent(val type: String, val values: List<String>, val sensitive: Boolean = false) {
    fun toMap(): WritableMap = Arguments.createMap().apply {
        putString("type", type)
        putBoolean("sensitive", sensitive)
        if (type == "files") {
            putArray("content", Arguments.fromList(values))
        } else {
            putString("content", values.first())
        }
    }

    companion object {
        private fun isImage(uri: Uri, resolver: ContentResolver, fallback: Boolean): Boolean {
            val mime = try { resolver.getType(uri) } catch (_: Exception) { null }
            return mime?.startsWith("image/") ?: fallback
        }

        // ClipDescription.EXTRA_IS_SENSITIVE exists from Android 13 on. Password
        // managers set the same key on older versions, so read it everywhere.
        private const val SENSITIVE_KEY = "android.content.extra.IS_SENSITIVE"

        // What this app wrote itself has that hint only so that Android hides it in its preview.
        private fun isSensitive(description: ClipDescription): Boolean = description.extras?.let {
            it.getBoolean(SENSITIVE_KEY, false) && !it.containsKey(ClipboardObservations.OWN_WRITE_KEY)
        } ?: false

        /** For Android's own preview of the clipboard, and for keyboards and other apps that show it. */
        fun asSensitive(clip: ClipData): ClipData = clip.apply {
            description.extras = PersistableBundle().apply { putBoolean(SENSITIVE_KEY, true) }
        }

        fun fromClipboard(clip: ClipData, resolver: ContentResolver): ClipboardContent? {
            val sensitive = isSensitive(clip.description)
            val items = (0 until clip.itemCount).map { clip.getItemAt(it) }
            // A content/file URI identifies an attachment. A web link accompanying
            // text does not turn copied text into a file transfer.
            val uris = items.mapNotNull { it.uri }
                .filter { it.scheme == "content" || it.scheme == "file" }
            if (uris.isNotEmpty()) {
                val image = uris.size == 1 && isImage(
                    uris.first(), resolver, clip.description.hasMimeType("image/*")
                )
                return ClipboardContent(if (image) "image" else "files", uris.map(Uri::toString), sensitive)
            }
            val text = items.mapNotNull { it.text?.toString() ?: it.uri?.toString() }.joinToString("\n")
            return text.takeIf { it.isNotEmpty() }?.let { ClipboardContent("text", listOf(it), sensitive) }
        }

        @Suppress("DEPRECATION")
        fun fromIntent(intent: Intent, resolver: ContentResolver): ClipboardContent? {
            if (intent.action == Intent.ACTION_PROCESS_TEXT) {
                return intent.getCharSequenceExtra(Intent.EXTRA_PROCESS_TEXT)?.toString()
                    ?.let { ClipboardContent("text", listOf(it)) }
            }
            if (intent.action != Intent.ACTION_SEND && intent.action != Intent.ACTION_SEND_MULTIPLE) return null
            val streams = if (intent.action == Intent.ACTION_SEND_MULTIPLE) {
                intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)?.toList().orEmpty()
            } else {
                listOfNotNull(intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM))
            }
            val uris = streams.ifEmpty {
                intent.clipData?.let { clip ->
                    (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).uri }
                }.orEmpty()
            }.distinct()
            if (uris.isNotEmpty()) {
                // ACTION_SEND_MULTIPLE deliberately transfers images as files.
                val image = intent.action == Intent.ACTION_SEND && uris.size == 1 &&
                    isImage(uris.first(), resolver, intent.type?.startsWith("image/") == true)
                return ClipboardContent(if (image) "image" else "files", uris.map(Uri::toString))
            }
            val text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()
                ?: intent.clipData?.let { clip ->
                    (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).text?.toString() }
                        .joinToString("\n").takeIf { it.isNotEmpty() }
                }
            return text?.let { ClipboardContent("text", listOf(it)) }
        }
    }
}
