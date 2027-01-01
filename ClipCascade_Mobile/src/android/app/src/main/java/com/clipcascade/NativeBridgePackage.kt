// android\app\src\main\java\com\clipcascade\NativeBridgePackage.kt
package com.clipcascade

import com.clipcascade.files.AndroidFileSharingModule
import com.clipcascade.find.AndroidHomeServerModule
import com.clipcascade.keys.AndroidAccountKeyModule
import com.clipcascade.link.AndroidLinkModule
import com.clipcascade.look.GlassHostManager
import com.clipcascade.look.LookModule
import com.clipcascade.look.PaneManager
import com.clipcascade.pause.AndroidPauseModule
import com.clipcascade.reading.AndroidReadingModule
import com.clipcascade.report.AndroidReportModule
import com.clipcascade.scan.AndroidScannerManager
import com.clipcascade.scan.AndroidScannerModule
import com.clipcascade.share.AndroidShareModule
import com.facebook.react.ReactPackage
import com.facebook.react.bridge.NativeModule
import com.facebook.react.uimanager.ViewManager
import com.facebook.react.bridge.ReactApplicationContext

class NativeBridgePackage : ReactPackage {
    override fun createNativeModules(reactContext: ReactApplicationContext): List<NativeModule> {
        return listOf(
            NativeBridgeModule(reactContext), ServerTlsModule(reactContext), ShizukuPermissionsModule(reactContext),
            HistoryModule(reactContext), AppToolsModule(reactContext), AndroidFileSharingModule(reactContext),
            AndroidLinkModule(reactContext), AndroidScannerModule(reactContext),
            AndroidShareModule(reactContext), AndroidHomeServerModule(reactContext), AndroidPauseModule(reactContext),
            SnippetsModule(reactContext), AndroidAccountKeyModule(reactContext), AndroidReadingModule(reactContext),
            AndroidReportModule(reactContext), LookModule(reactContext),
        )
    }

    override fun createViewManagers(reactContext: ReactApplicationContext): List<ViewManager<*, *>> {
        return listOf(AndroidScannerManager(), GlassHostManager(), PaneManager())
    }
}
