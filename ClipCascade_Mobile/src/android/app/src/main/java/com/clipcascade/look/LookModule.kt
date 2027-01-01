package com.clipcascade.look

import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.modules.core.DeviceEventManagerModule
import com.facebook.react.uimanager.ThemedReactContext
import com.facebook.react.uimanager.ViewGroupManager
import com.facebook.react.uimanager.annotations.ReactProp
import org.json.JSONObject

/** How much of the window Android's own bars cover, in dp, because the app draws behind them. See Look.js. */
internal class LookModule(context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    companion object {
        private var edges = "{}"

        fun edges(left: Float, top: Float, right: Float, bottom: Float, keyboard: Boolean, react: ReactContext?) {
            val now = JSONObject()
                .put("left", left.toDouble()).put("top", top.toDouble())
                .put("right", right.toDouble()).put("bottom", bottom.toDouble())
                .put("keyboard", keyboard).toString()
            if (now == edges) return
            edges = now
            if (react?.hasActiveReactInstance() == true) {
                react.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit("LOOK_EDGES", now)
            }
        }
    }

    override fun getName() = "AppLook"

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun getEdgesSync(): String = edges

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun getFlagsSync(): String = Look.flags
}

internal class GlassHostManager : ViewGroupManager<GlassHost>() {
    override fun getName() = "ClipGlassHost"

    override fun createViewInstance(context: ThemedReactContext) = GlassHost(context)

    @ReactProp(name = "dark")
    fun setDark(view: GlassHost, dark: Boolean) { view.isDark = dark }
}

internal class PaneManager : ViewGroupManager<PaneView>() {
    override fun getName() = "ClipPane"

    override fun createViewInstance(context: ThemedReactContext) = PaneView(context)

    @ReactProp(name = "kind")
    fun setKind(view: PaneView, kind: String?) { view.kind = kind ?: "tile" }

    @ReactProp(name = "corner")
    fun setCorner(view: PaneView, corner: Float) { view.corner = corner }

    @ReactProp(name = "dark")
    fun setDark(view: PaneView, dark: Boolean) { view.isDark = dark }

    @ReactProp(name = "dims")
    fun setDims(view: PaneView, dims: Boolean) { view.dims = dims }

    @ReactProp(name = "flat")
    fun setFlat(view: PaneView, flat: Boolean) { view.isFlat = flat }

    @ReactProp(name = "tone", customType = "Color")
    fun setTone(view: PaneView, tone: Int?) { view.tone = tone ?: 0 }
}
