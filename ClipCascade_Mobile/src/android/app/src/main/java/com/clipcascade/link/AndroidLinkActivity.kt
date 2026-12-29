package com.clipcascade.link

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.util.Log
import com.clipcascade.MainActivity
import com.clipcascade.MainApplication
import com.facebook.react.modules.core.DeviceEventManagerModule

/**
 * Takes clipcascade://link and opens the app without it. Any app or page can
 * send such a link; the screen asks before anything happens.
 */
class AndroidLinkActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val fromHistory = intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0
        val link = intent.dataString?.takeIf { intent.action == Intent.ACTION_VIEW }
        if (link != null && savedInstanceState == null && !fromHistory) {
            PendingLink.put(link)
            try {
                (application as MainApplication).reactNativeHost.reactInstanceManager.currentReactContext
                    ?.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java)
                    ?.emit("LINK_AVAILABLE", null)
            } catch (_: Exception) {
                Log.d("ClipCascade", "The link waits until the screen has started")
            }
        }
        // As if tapped on the home screen, so that this is all Recents can repeat.
        startActivity(
            Intent(this, MainActivity::class.java).setAction(Intent.ACTION_MAIN)
                .addCategory(Intent.CATEGORY_LAUNCHER).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        finish()
    }
}
