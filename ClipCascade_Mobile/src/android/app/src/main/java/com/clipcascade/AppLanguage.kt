package com.clipcascade

import android.app.LocaleManager
import android.content.Context
import android.content.res.Configuration
import android.os.Build
import android.os.LocaleList
import java.util.Locale

/**
 * The language chosen in Settings. Android 13 and newer keep it as the per-app
 * language, which people can also change in the system settings. Older versions
 * have no such setting, so the app stores it and applies it itself.
 */
internal object AppLanguage {
    private const val PREFERENCE = "app_language"
    private const val SYSTEM = "system"
    private val supported = setOf("en", "vi")

    /** "system", "en" or "vi". */
    fun chosen(context: Context): String {
        val language = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val locales = context.getSystemService(LocaleManager::class.java).applicationLocales
            if (locales.isEmpty) null else locales.get(0).language
        } else {
            AsyncStorageBridge(context).getValue(PREFERENCE)
        }
        return language?.takeIf { it in supported } ?: SYSTEM
    }

    fun set(context: Context, language: String) {
        require(language == SYSTEM || language in supported) { "Unsupported language" }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            context.getSystemService(LocaleManager::class.java).applicationLocales =
                if (language == SYSTEM) LocaleList.getEmptyLocaleList() else LocaleList.forLanguageTags(language)
        } else {
            check(AsyncStorageBridge(context).setValue(PREFERENCE, language)) { "Could not save the language" }
        }
    }

    /** A context whose texts are in the chosen language. */
    fun wrap(context: Context): Context {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) return context
        val language = chosen(context)
        if (language == SYSTEM) return context
        val configuration = Configuration(context.resources.configuration)
        configuration.setLocale(Locale(language))
        return context.createConfigurationContext(configuration)
    }

    /** The language the native texts really use, so JavaScript shows the same. */
    fun current(context: Context): String {
        // The system applies a new per-app language a moment later; do not wait.
        val language = chosen(context)
        return if (language != SYSTEM) language else wrap(context).getString(R.string.language_code)
    }
}
