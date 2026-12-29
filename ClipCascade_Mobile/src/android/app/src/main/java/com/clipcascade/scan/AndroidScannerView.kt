package com.clipcascade.scan

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Matrix
import android.graphics.SurfaceTexture
import android.hardware.display.DisplayManager
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.TextureView
import android.view.View
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.LifecycleEventListener
import com.facebook.react.bridge.WritableMap
import com.facebook.react.uimanager.SimpleViewManager
import com.facebook.react.uimanager.ThemedReactContext
import com.facebook.react.uimanager.UIManagerHelper
import com.facebook.react.uimanager.annotations.ReactProp
import com.facebook.react.uimanager.events.Event

/**
 * The picture of the camera, which reports every QR code in it. See
 * components/CodeScanner.js. The camera is open only while this is on the
 * screen; asking for the permission is left to the screen around it.
 */
internal class AndroidScannerView(private val react: ThemedReactContext) :
    TextureView(react), TextureView.SurfaceTextureListener, LifecycleEventListener, DisplayManager.DisplayListener {

    private companion object {
        const val SAME_TEXT_MS = 1000L // How often a code that stays in the picture is reported.
    }

    private inner class Connection(texture: SurfaceTexture) : AndroidCodeCamera.Events {
        val camera = AndroidCodeCamera(react.applicationContext, texture, this)
        private var last: String? = null
        private var lastAt = 0L

        override fun onOpened(picture: Picture) {
            if (connection !== this) return
            this@AndroidScannerView.picture = picture
            fill()
            tell("topCameraReady", Arguments.createMap().apply { putBoolean("torch", picture.hasTorch) })
        }

        override fun onText(text: String) {
            val now = SystemClock.uptimeMillis()
            if (connection !== this || (text == last && now - lastAt < SAME_TEXT_MS)) return
            last = text
            lastAt = now
            tell("topCodeRead", Arguments.createMap().apply { putString("text", text) })
        }

        override fun onFailed() {
            if (connection !== this) return
            connection = null
            failed = true
            tell("topCameraFailed", Arguments.createMap())
        }
    }

    private val displays = react.getSystemService(DisplayManager::class.java)
    private var connection: Connection? = null
    private var picture: Picture? = null
    private var filledFor = 0 // The way the screen was turned then.
    private var torch = false
    private var attached = false
    private var onScreen = false
    private var resumed = false
    private var failed = false

    init {
        surfaceTextureListener = this
        keepScreenOn = true
        react.addLifecycleEventListener(this)
    }

    fun useTorch(on: Boolean) {
        torch = on
        connection?.camera?.setTorch(on)
    }

    fun drop() {
        react.removeLifecycleEventListener(this)
        attached = false
        update()
    }

    /** Opens or closes the camera, whatever has changed. */
    private fun update() {
        val texture = surfaceTexture
        // Beside another app this one may be paused and still be looked at.
        val inUse = resumed || react.currentActivity?.isInMultiWindowMode == true
        val wanted = attached && onScreen && inUse && !failed && texture != null &&
            react.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
        if (!wanted) {
            connection?.camera?.close()
            connection = null
        } else if (connection == null) {
            connection = Connection(texture!!).also {
                it.camera.setTorch(torch)
                it.camera.open()
            }
        }
    }

    private fun fill() {
        val picture = picture ?: return
        if (width == 0 || height == 0) return
        filledFor = display?.rotation ?: 0
        val fit = fillView(width, height, picture, filledFor)
        setTransform(Matrix().apply {
            setScale(fit.scaleX, fit.scaleY, width / 2f, height / 2f)
            postRotate(fit.degrees, width / 2f, height / 2f)
        })
    }

    private fun tell(name: String, data: WritableMap) {
        UIManagerHelper.getEventDispatcherForReactTag(react, id)
            ?.dispatchEvent(ScannerEvent(UIManagerHelper.getSurfaceId(this), id, name, data))
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        attached = true
        displays.registerDisplayListener(this, Handler(Looper.getMainLooper()))
        update()
    }

    override fun onDetachedFromWindow() {
        attached = false
        displays.unregisterDisplayListener(this)
        update()
        super.onDetachedFromWindow()
    }

    override fun onWindowVisibilityChanged(visibility: Int) {
        super.onWindowVisibilityChanged(visibility)
        onScreen = visibility == View.VISIBLE
        update()
    }

    override fun onHostResume() {
        resumed = true
        failed = false // Another app may have had the camera.
        update()
    }

    override fun onHostPause() {
        resumed = false
        update()
    }

    override fun onHostDestroy() = onHostPause()

    override fun onSurfaceTextureAvailable(texture: SurfaceTexture, width: Int, height: Int) {
        fill()
        update()
    }

    override fun onSurfaceTextureSizeChanged(texture: SurfaceTexture, width: Int, height: Int) {
        // The view has just set its own size, which no camera has.
        picture?.let { texture.setDefaultBufferSize(it.width, it.height) }
        fill()
    }

    override fun onSurfaceTextureDestroyed(texture: SurfaceTexture): Boolean {
        connection?.camera?.close()
        connection = null
        AndroidCodeCamera.afterClosing { texture.release() }
        return false
    }

    // Android can tell of a turn while the display still gives the old one, and
    // nothing else changes when the phone is turned upside down.
    override fun onSurfaceTextureUpdated(texture: SurfaceTexture) {
        if ((display?.rotation ?: 0) != filledFor) fill()
    }

    override fun onDisplayChanged(displayId: Int) = fill()
    override fun onDisplayAdded(displayId: Int) = Unit
    override fun onDisplayRemoved(displayId: Int) = Unit
}

private class ScannerEvent(surfaceId: Int, viewTag: Int, private val name: String, private val data: WritableMap) :
    Event<ScannerEvent>(surfaceId, viewTag) {
    override fun getEventName() = name
    override fun getEventData() = data
    override fun canCoalesce() = false
}

internal class AndroidScannerManager : SimpleViewManager<AndroidScannerView>() {
    override fun getName() = "CodeScannerView"
    override fun createViewInstance(context: ThemedReactContext) = AndroidScannerView(context)

    @ReactProp(name = "torch")
    fun setTorch(view: AndroidScannerView, on: Boolean) = view.useTorch(on)

    override fun onDropViewInstance(view: AndroidScannerView) {
        view.drop()
        super.onDropViewInstance(view)
    }

    // React Native goes on writing into these maps.
    override fun getExportedCustomDirectEventTypeConstants(): MutableMap<String, Any> {
        val events = super.getExportedCustomDirectEventTypeConstants() ?: mutableMapOf()
        for (name in listOf("CodeRead", "CameraReady", "CameraFailed")) {
            events["top$name"] = mutableMapOf("registrationName" to "on$name")
        }
        return events
    }
}
