package com.clipcascade.share

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.util.Log

/**
 * Tells when the phone is in another network than before, for example mobile data instead of Wi-Fi, or in one
 * again. Connections over the old one would look alive for a while. feat/n3-android has AndroidNetworkWatch for the same.
 */
internal class AndroidShareNetwork(context: Context, private val changed: () -> Unit) : ConnectivityManager.NetworkCallback() {
    private val manager = context.getSystemService(ConnectivityManager::class.java)
    private var last: Network? = null

    fun start() {
        // Right after this Android names the network that is used already.
        last = manager.activeNetwork
        runCatching { manager.registerDefaultNetworkCallback(this) }
            .onFailure { Log.w("Share", "The network cannot be watched (${it.javaClass.simpleName})") }
    }

    fun stop() {
        runCatching { manager.unregisterNetworkCallback(this) }
    }

    override fun onAvailable(network: Network) {
        if (network != last) changed()
        last = network
    }

    override fun onLost(network: Network) {
        last = null
    }
}
