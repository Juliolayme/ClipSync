package com.clipcascade.files

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network as PhoneNetwork
import android.util.Log

/**
 * Tells at once when the phone loses its network or changes to another one, for example from Wi-Fi to mobile
 * data. Connections over the old one would look alive for minutes. Android calls, nothing here asks.
 */
internal class AndroidNetworkWatch(context: Context, private val changed: (isThere: Boolean) -> Unit) : ConnectivityManager.NetworkCallback() {
    private val manager = context.getSystemService(ConnectivityManager::class.java)
    private var current: PhoneNetwork? = null
    private var isFirst = true

    @Volatile var isOffline = false
        private set

    fun start() {
        isOffline = manager.activeNetwork == null
        runCatching { manager.registerDefaultNetworkCallback(this) }
            .onFailure { Log.w("FileSharing", "The network cannot be watched (${it.javaClass.simpleName})") }
    }

    fun stop() {
        runCatching { manager.unregisterNetworkCallback(this) }
    }

    override fun onAvailable(network: PhoneNetwork) {
        val isNew = network != current
        current = network
        // Right after the start Android names the network that is used already.
        val isNews = isNew && (!isFirst || isOffline)
        isFirst = false
        isOffline = false
        if (isNews) changed(true)
    }

    override fun onLost(network: PhoneNetwork) {
        if (network != current) return
        current = null
        isFirst = false
        isOffline = true
        changed(false)
    }
}
