package com.clipcascade.scan

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.ImageFormat
import android.graphics.SurfaceTexture
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CameraMetadata
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.util.Log
import android.util.Size
import android.view.Surface
import java.util.concurrent.atomic.AtomicBoolean

/**
 * The camera from opening to closing, once: its picture on [texture] and the
 * texts of the QR codes in it. All of these share one thread, so a camera is
 * always closed before the next one opens. Nothing of the pictures is kept.
 */
internal class AndroidCodeCamera(context: Context, private val texture: SurfaceTexture, private val events: Events) {
    /** On the main thread. After onFailed the camera is closed. */
    interface Events {
        fun onOpened(picture: Picture)
        fun onText(text: String)
        fun onFailed()
    }

    companion object {
        private const val TAG = "ClipCascade"
        private val main = Handler(Looper.getMainLooper())
        private val camera by lazy { thread("QR camera") }
        private val decoder by lazy { thread("QR decoder") }

        private fun thread(name: String) = Handler(HandlerThread(name).apply { start() }.looper)

        /** For what a closing camera may still use. */
        fun afterClosing(action: () -> Unit) {
            camera.post(action)
        }
    }

    private val manager = context.getSystemService(CameraManager::class.java)

    // Used on the camera thread only.
    private var over = false
    private var torch = false
    private var device: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var images: ImageReader? = null
    private var preview: Surface? = null
    private var focusMode: Int? = null

    // Belongs to the decoder while it is busy, else to the camera thread.
    private val decoding = AtomicBoolean()
    private val reader = CodeReader()
    private var luma = ByteArray(0)

    fun open() {
        camera.post { orFail(::start) }
    }

    fun setTorch(on: Boolean) {
        camera.post {
            if (torch != on) {
                torch = on
                if (session != null) orFail(::show)
            }
        }
    }

    fun close() {
        camera.post {
            over = true
            release()
        }
    }

    // The camera can be taken away at any time, and each phone says so in its own way.
    private fun orFail(action: () -> Unit) {
        if (over) return
        try {
            action()
        } catch (error: Exception) {
            fail("${error.javaClass.simpleName}: ${error.message}")
        }
    }

    private fun fail(reason: String) {
        if (over) return
        Log.w(TAG, "The camera cannot be used: $reason")
        over = true
        release()
        main.post { events.onFailed() }
    }

    private fun release() {
        for (close in listOf({ session?.close() }, { device?.close() }, { images?.close() }, { preview?.release() })) {
            try {
                close()
            } catch (error: Exception) {
                Log.w(TAG, "The camera did not close cleanly: ${error.javaClass.simpleName}")
            }
        }
        session = null
        device = null
        images = null
        preview = null
    }

    /** At the back if there is one. */
    private fun choose(): Pair<String, CameraCharacteristics>? {
        val usable = manager.cameraIdList.map { it to manager.getCameraCharacteristics(it) }.filter { (_, traits) ->
            traits[CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES]
                ?.contains(CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_BACKWARD_COMPATIBLE) == true
        }
        return usable.firstOrNull { (_, traits) ->
            traits[CameraCharacteristics.LENS_FACING] == CameraMetadata.LENS_FACING_BACK
        } ?: usable.firstOrNull()
    }

    @SuppressLint("MissingPermission") // AndroidScannerView looks first; if it is taken back meanwhile, this fails.
    private fun start() {
        val (id, traits) = choose() ?: return fail("none")
        val sizes = requireNotNull(traits[CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP]) { "No sizes" }
        val shown: List<Size> = sizes.getOutputSizes(SurfaceTexture::class.java).orEmpty().toList()
        val (width, height) = bestSize(sizes.getOutputSizes(ImageFormat.YUV_420_888).orEmpty()
            .filter { it in shown }.map { it.width to it.height }) ?: return fail("no common size")
        val modes = traits[CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES] ?: IntArray(0)
        focusMode = listOf(CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_PICTURE, CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO)
            .firstOrNull { it in modes }
        val picture = Picture(width, height, traits[CameraCharacteristics.SENSOR_ORIENTATION] ?: 0,
            traits[CameraCharacteristics.FLASH_INFO_AVAILABLE] == true)

        manager.openCamera(id, object : CameraDevice.StateCallback() {
            override fun onOpened(opened: CameraDevice) {
                if (over) {
                    opened.close()
                    return
                }
                device = opened
                orFail { connect(opened, picture) }
            }

            override fun onDisconnected(lost: CameraDevice) {
                lost.close()
                fail("another app uses it")
            }

            override fun onError(broken: CameraDevice, error: Int) {
                broken.close()
                fail("error $error")
            }
        }, camera)
    }

    @Suppress("DEPRECATION") // The newer way needs Android 9.
    private fun connect(opened: CameraDevice, picture: Picture) {
        texture.setDefaultBufferSize(picture.width, picture.height)
        val shown = Surface(texture).also { preview = it }
        val read = ImageReader.newInstance(picture.width, picture.height, ImageFormat.YUV_420_888, 2).also { images = it }
        read.setOnImageAvailableListener({ orFail { look(it) } }, camera)
        opened.createCaptureSession(listOf(shown, read.surface), object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(configured: CameraCaptureSession) = orFail {
                session = configured
                show()
                main.post { events.onOpened(picture) }
            }

            override fun onConfigureFailed(configured: CameraCaptureSession) = fail("no picture")
        }, camera)
    }

    private fun show() {
        val request = device!!.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW)
        request.addTarget(preview!!)
        request.addTarget(images!!.surface)
        focusMode?.let { request.set(CaptureRequest.CONTROL_AF_MODE, it) }
        request.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON)
        request.set(CaptureRequest.FLASH_MODE, if (torch) CameraMetadata.FLASH_MODE_TORCH else CameraMetadata.FLASH_MODE_OFF)
        session!!.setRepeatingRequest(request.build(), null, camera)
    }

    // The newest picture, and only while nobody looks at an older one. The
    // others go back at once, or the picture on the screen would falter.
    private fun look(source: ImageReader) {
        val image = source.acquireLatestImage() ?: return
        val (width, height) = image.width to image.height
        val rowStride = image.use {
            if (!decoding.compareAndSet(false, true)) return
            val plane = it.planes[0]
            val bytes = plane.buffer
            if (luma.size != bytes.remaining()) luma = ByteArray(bytes.remaining())
            bytes.get(luma)
            plane.rowStride
        }
        decoder.post {
            try {
                reader.read(luma, rowStride, width, height)?.let { text -> main.post { events.onText(text) } }
            } finally {
                decoding.set(false)
            }
        }
    }
}
