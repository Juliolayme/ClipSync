// android\app\src\main\java\com\clipcascade\MainApplication.kt
package com.clipcascade

import android.app.Application
import com.clipcascade.find.AndroidHomeServer
import com.clipcascade.reading.AndroidReadingService
import com.facebook.react.PackageList
import com.facebook.react.ReactApplication
import com.facebook.react.ReactHost
import com.facebook.react.ReactNativeHost
import com.facebook.react.ReactPackage
import com.facebook.react.common.assets.ReactFontManager
import com.facebook.react.defaults.DefaultNewArchitectureEntryPoint.load
import com.facebook.react.defaults.DefaultReactHost.getDefaultReactHost
import com.facebook.react.defaults.DefaultReactNativeHost
import com.facebook.react.soloader.OpenSourceMergedSoMapping
import com.facebook.soloader.SoLoader

class MainApplication : Application(), ReactApplication {

  override val reactNativeHost: ReactNativeHost =
      object : DefaultReactNativeHost(this) {
        override fun getPackages(): List<ReactPackage> =
            PackageList(this).packages.apply {
              add(ClipboardListenerPackage())
              add(NativeBridgePackage())
            }

        override fun getJSMainModuleName(): String = "index"

        override fun getUseDeveloperSupport(): Boolean = BuildConfig.DEBUG

        override val isNewArchEnabled: Boolean = BuildConfig.IS_NEW_ARCHITECTURE_ENABLED
        override val isHermesEnabled: Boolean = BuildConfig.IS_HERMES_ENABLED
      }

  override val reactHost: ReactHost
    get() = getDefaultReactHost(applicationContext, reactNativeHost)

  override fun onCreate() {
    super.onCreate()
    if (AndroidReadingService.isItsProcess()) return
    // Android 8 can make this only on a thread like this one and keeps it. React asks for it on another
    // thread first, and the app would end right after its start.
    getSystemService(CLIPBOARD_SERVICE)
    AndroidHomeServer.install(this)
    ServerTls.install()
    SoLoader.init(this, OpenSourceMergedSoMapping)
    // By this name in theme.js, with all its weights. Letters that it lacks come from Android's own.
    ReactFontManager.getInstance().addCustomFont(this, "Be Vietnam Pro", R.font.be_vietnam_pro)
    if (BuildConfig.IS_NEW_ARCHITECTURE_ENABLED) {
      load()
    }
  }
}
