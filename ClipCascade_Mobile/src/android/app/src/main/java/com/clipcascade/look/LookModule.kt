package com.clipcascade.look

import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.UiThreadUtil
import com.facebook.react.modules.core.DeviceEventManagerModule
import com.facebook.react.uimanager.ThemedReactContext
import com.facebook.react.uimanager.ViewGroupManager
import com.facebook.react.uimanager.annotations.ReactProp
import org.json.JSONObject

/**
 * How much of the window Android's own bars cover, in dp, because the app draws behind them, and whether there are
 * fewer effects. See Look.js.
 */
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
            tell(react, "LOOK_EDGES", now)
        }

        fun effectsChanged(react: ReactContext?) = tell(react, "LOOK_EFFECTS", effects())

        /** `byItself`: this phone decided it, and nobody has chosen yet. */
        private fun effects() = JSONObject().put("less", Look.isLess).put("byItself", Look.isLess && !Look.isChosen).toString()

        private fun tell(react: ReactContext?, what: String, now: String) {
            if (react?.hasActiveReactInstance() == true) {
                react.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit(what, now)
            }
        }
    }

    override fun getName() = "AppLook"

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun getEdgesSync(): String = edges

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun getEffectsSync(): String {
        Look.read(reactApplicationContext)
        return effects()
    }

    @ReactMethod
    fun setFewerEffects(less: Boolean) {
        UiThreadUtil.runOnUiThread {
            Look.choose(reactApplicationContext, less)
            GlassHost.current?.effectsChanged()
            effectsChanged(reactApplicationContext)
        }
    }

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
