package com.acme.clipcascade.config;

import java.net.InetAddress;
import java.net.UnknownHostException;
import java.util.Arrays;
import java.util.regex.Pattern;

/** Where a visitor of the Share page comes from, as a key for counting. */
final class ShareAddress {

    private static final Pattern IPV4 = Pattern.compile("(?:(?:25[0-5]|2[0-4]\\d|1?\\d?\\d)(?:\\.(?!$)|$)){4}");
    // Without a zone. Only what cannot be a name, because a name would be looked up.
    private static final Pattern IPV6 = Pattern.compile("[0-9a-fA-F]{0,4}:[0-9a-fA-F:.]*");
    private static final Pattern WITH_PORT = Pattern.compile("\\[(.+)\\](?::\\d+)?|(\\d[\\d.]*):\\d+");

    private ShareAddress() {
    }

    /**
     * What a visitor wrote into X-Forwarded-For must not count, or everybody could pretend to be new
     * each time. So it is only read when a proxy next door passed the request on, and then only the
     * part this proxy added itself, which is the last one.
     */
    static String of(String remoteAddress, String forwardedFor) {
        InetAddress remote = parse(remoteAddress);
        if (forwardedFor != null && remote != null && isNextDoor(remote)) {
            InetAddress visitor = parse(forwardedFor.substring(forwardedFor.lastIndexOf(',') + 1));
            if (visitor != null) {
                return key(visitor);
            }
        }
        return remote == null ? "unknown" : key(remote);
    }

    /** One connection to the Internet gets a whole /64 of IPv6 addresses, so all of these count as one. */
    private static String key(InetAddress address) {
        byte[] bytes = address.getAddress();
        return Arrays.toString(bytes.length == 16 ? Arrays.copyOf(bytes, 8) : bytes);
    }

    private static boolean isNextDoor(InetAddress address) {
        byte[] bytes = address.getAddress();
        return address.isLoopbackAddress() || address.isSiteLocalAddress() || address.isLinkLocalAddress()
                || bytes.length == 16 && (bytes[0] & 0xFE) == 0xFC;
    }

    private static InetAddress parse(String text) {
        String address = text == null ? "" : text.strip();
        var withPort = WITH_PORT.matcher(address);
        if (withPort.matches()) {
            address = withPort.group(1) != null ? withPort.group(1) : withPort.group(2);
        }
        int zone = address.indexOf('%');
        if (zone >= 0) {
            address = address.substring(0, zone);
        }
        if (!IPV4.matcher(address).matches() && !IPV6.matcher(address).matches()) {
            return null;
        }
        try {
            return InetAddress.getByName(address);
        } catch (UnknownHostException e) {
            return null;
        }
    }
}
