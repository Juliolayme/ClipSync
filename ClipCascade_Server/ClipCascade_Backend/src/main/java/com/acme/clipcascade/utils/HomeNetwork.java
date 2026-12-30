package com.acme.clipcascade.utils;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.SocketException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** An IPv4 network with home addresses (10.*, 172.16-31.*, 192.168.*) that this computer is in. */
public record HomeNetwork(Inet4Address address, int prefix) {

    public static boolean isHomeAddress(InetAddress address) {
        return address instanceof Inet4Address && address.isSiteLocalAddress();
    }

    /** Whether this is a computer in the network. Its broadcast address is none: what is sent there reaches everybody. */
    public boolean contains(InetAddress other) {
        if (!isHomeAddress(other) || (bits(address) ^ bits(other)) >>> 32 - prefix != 0) {
            return false;
        }
        int everybody = -1 >>> prefix;
        int host = bits(other) & everybody;
        return host != 0 && host != everybody;
    }

    private static int bits(InetAddress address) {
        byte[] bytes = address.getAddress();
        return (bytes[0] & 0xFF) << 24 | (bytes[1] & 0xFF) << 16 | (bytes[2] & 0xFF) << 8 | bytes[3] & 0xFF;
    }

    /** Those of the moment. They change with cables, Wi-Fi and VPNs. */
    public static List<HomeNetwork> current() throws SocketException {
        List<HomeNetwork> found = new ArrayList<>();
        for (NetworkInterface one : Collections.list(NetworkInterface.getNetworkInterfaces())) {
            if (!one.isUp() || one.isLoopback()) {
                continue;
            }
            for (InterfaceAddress own : one.getInterfaceAddresses()) {
                int prefix = own.getNetworkPrefixLength();
                if (own.getAddress() instanceof Inet4Address address && isHomeAddress(address) && prefix >= 8 && prefix <= 30) {
                    found.add(new HomeNetwork(address, prefix));
                }
            }
        }
        return found;
    }
}
