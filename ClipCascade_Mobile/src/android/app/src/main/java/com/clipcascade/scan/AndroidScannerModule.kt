package com.clipcascade.scan

import android.content.pm.PackageManager
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod

class AndroidScannerModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    override fun getName() = "CodeScanner"

    /** At the front, at the back or plugged in. */
    @ReactMethod(isBlockingSynchronousMethod = true)
    fun hasCameraSync(): Boolean = context.packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)
}
