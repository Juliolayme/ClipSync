package com.clipcascade.find

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.webkit.CookieManager
import com.clipcascade.AsyncStorageBridge
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import java.util.concurrent.Executors
import okhttp3.Interceptor
import okhttp3.OkHttpClient

/** The server at home on this phone. In the way of every connection the app makes, also those of React Native. */
internal object AndroidHomeServer {
    @Volatile private var home: HomeServer? = null

    fun install(context: Context) {
        val saved by lazy { AsyncStorageBridge(context) }
        home = HomeServer(
            object : HomeServer.Saved {
                override fun get(key: String) = saved.getValue(key).orEmpty()
                override fun set(key: String, value: String) { check(saved.setValue(key, value)) { "Could not save $key" } }
            },
            ServerSearch({ networks(context) }),
        )
    }

    fun get() = checkNotNull(home) { "Not installed" }

    /** Requests to the known server wait here for its proof, and fail like without a network when there is none. */
    private val guard = Interceptor { chain ->
        home?.guard(chain.request().url.host)
        chain.proceed(chain.request())
    }

    fun protect(builder: OkHttpClient.Builder) {
        if (guard !in builder.interceptors()) builder.addInterceptor(guard)
    }

    @Suppress("DEPRECATION") // What replaces it tells about changes, not about the moment.
    fun networks(context: Context): List<HomeNetwork> {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        val elsewhere = runCatching {
            manager.allNetworks.filter { network ->
                manager.getNetworkCapabilities(network)?.let {
                    it.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) || it.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
                } ?: false
            }.mapNotNull { manager.getLinkProperties(it)?.interfaceName }.toSet()
        }.getOrDefault(emptySet())
        return HomeNetwork.current(elsewhere)
    }
}

/** For ServerFinder.js and the sign-in screen. */
class AndroidHomeServerModule(context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    private val work = Executors.newCachedThreadPool { Thread(it, "HomeServer").apply { isDaemon = true } }

    override fun getName() = "HomeServer"

    private fun answer(promise: Promise, task: HomeServer.() -> Any?) = work.execute {
        try {
            promise.resolve(AndroidHomeServer.get().task())
        } catch (error: Exception) {
            promise.reject("HOME_SERVER", error.javaClass.simpleName, error)
        }
    }

    @ReactMethod
    fun check(promise: Promise) = answer(promise) { check() }

    @ReactMethod
    fun learn(promise: Promise) = answer(promise) { learn(); null }

    @ReactMethod
    fun forget(promise: Promise) = answer(promise) { forget(); null }

    @ReactMethod
    fun isStranger(url: String, promise: Promise) = answer(promise) { isStranger(url) }

    @ReactMethod
    fun findAgain(promise: Promise) = answer(promise) { findAgain() }

    /** The networks at home as one text, to see whether they have changed. Empty without any. */
    @ReactMethod
    fun networks(promise: Promise) = answer(promise) {
        AndroidHomeServer.networks(reactApplicationContext).joinToString { "${it.address.hostAddress}/${it.prefix}" }
    }

    @ReactMethod
    fun nearby(promise: Promise) = answer(promise) {
        Arguments.createArray().apply {
            nearby().forEach { server ->
                pushMap(Arguments.createMap().apply {
                    putString("name", server.name)
                    putString("url", server.url)
                    putBoolean("known", server.known)
                })
            }
        }
    }

    @ReactMethod
    fun moveTo(url: String, promise: Promise) = answer(promise) {
        moveTo(url) { from, to ->
            // Cookies belong to one address. This one has proved that it is the same server.
            val cookies = CookieManager.getInstance()
            val session = cookies.getCookie(from).orEmpty().split(';').map(String::trim).filter { it.contains('=') }
            session.forEach { cookies.setCookie(to, "$it; Path=/; HttpOnly") }
            if (Uri.parse(from).host != Uri.parse(to).host) {
                session.forEach { cookies.setCookie(from, "${it.substringBefore('=')}=; Path=/; Max-Age=0") }
            }
            cookies.flush()
        }
        null
    }

    override fun invalidate() {
        work.shutdown()
        super.invalidate()
    }
}
