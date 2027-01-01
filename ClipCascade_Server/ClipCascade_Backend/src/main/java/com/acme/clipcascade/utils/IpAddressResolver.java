package com.acme.clipcascade.utils;

import java.net.InetAddress;
import java.net.UnknownHostException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.regex.Pattern;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletRequestWrapper;
import jakarta.servlet.http.HttpServletRequest;

/**
 * Where a request comes from. Everything that counts tries by address asks here.
 *
 * Anybody can write any address into a header, and with a new one for each try no limit would ever
 * be reached. So a header counts only when a proxy passed the request on, only X-Forwarded-For, and
 * only the part that proxy added itself, which is the last. Which callers are proxies:
 * - by default this computer, and with SERVER_FORWARD_HEADERS_STRATEGY, which every server behind a
 *   proxy needs anyway, also the private network, where a proxy container is. Of one proxy only.
 * - with CC_TRUSTED_PROXIES exactly those named there, also several in a row.
 */
@Component
public class IpAddressResolver {

    private static final Logger logger = LoggerFactory.getLogger(IpAddressResolver.class);

    public static final String HEADER = "X-Forwarded-For";
    private static final Pattern IPV4 = Pattern.compile("(?:(?:25[0-5]|2[0-4]\\d|1?\\d?\\d)(?:\\.(?!$)|$)){4}");
    // Only what cannot be a name, because a name would be looked up.
    private static final Pattern IPV6 = Pattern.compile("[0-9a-fA-F]{0,4}:[0-9a-fA-F:.]*");
    private static final Pattern WITH_PORT = Pattern.compile("\\[(.+)\\](?::\\d+)?|(\\d[\\d.]*):\\d+");

    /** An address, or with fewer bits all that begin like it. */
    private record Range(byte[] start, int bits) {
        private boolean contains(InetAddress address) {
            byte[] bytes = address.getAddress();
            if (bytes.length != start.length) {
                return false;
            }
            for (int bit = 0; bit < bits; bit++) {
                if (((bytes[bit / 8] ^ start[bit / 8]) & 0x80 >> bit % 8) != 0) {
                    return false;
                }
            }
            return true;
        }
    }

    private final boolean named; // CC_TRUSTED_PROXIES says who is a proxy
    private final boolean privateNetwork;
    private final List<Range> proxies = new ArrayList<>();
    private final AtomicBoolean told = new AtomicBoolean();

    public IpAddressResolver(
            @Value("${CC_TRUSTED_PROXIES:}") String trustedProxies,
            @Value("${server.forward-headers-strategy:none}") String forwardHeadersStrategy) {

        named = !trustedProxies.isBlank();
        boolean behindProxy = !forwardHeadersStrategy.isBlank() && !"none".equalsIgnoreCase(forwardHeadersStrategy.strip());
        boolean privateNamed = false;
        for (String word : trustedProxies.split(",")) {
            String proxy = word.strip();
            if ("private".equalsIgnoreCase(proxy)) {
                privateNamed = true;
            } else if (!proxy.isEmpty() && !"none".equalsIgnoreCase(proxy)) {
                proxies.add(range(proxy));
            }
        }
        privateNetwork = named ? privateNamed : behindProxy;
    }

    /** The address to show to an administrator. */
    public String getUserIpAddress() {
        HttpServletRequest request = currentRequest();
        return request == null ? "0.0.0.0" : text(visitor(request));
    }

    /** The key under which tries of the current request count, see {@link #limitKey(HttpServletRequest)}. */
    public String limitKey() {
        HttpServletRequest request = currentRequest();
        return request == null ? "0.0.0.0" : limitKey(request);
    }

    /** One connection to the Internet gets a whole /64 of IPv6 addresses, so all of these count as one. */
    public String limitKey(HttpServletRequest request) {
        return key(visitor(request), 4);
    }

    /**
     * For a request of which nothing but its head is known yet: who called, and the lines of X-Forwarded-For. This is
     * about places that only a few can have at a time. A line at home often gets hundreds of /64 and a rented server
     * thousands, so a whole /48 counts as one.
     */
    public String placeKey(String caller, List<String> lines) {
        return key(visitor(caller, lines), 3);
    }

    /** Of an IPv6 address so many groups of 16 bits. */
    private static String key(InetAddress visitor, int groups) {
        if (visitor == null || visitor.getAddress().length == 4) {
            return text(visitor);
        }
        String[] all = text(visitor).split(":");
        return String.join(":", List.of(all).subList(0, groups)) + "::/" + 16 * groups;
    }

    private static HttpServletRequest currentRequest() {
        return RequestContextHolder.getRequestAttributes() instanceof ServletRequestAttributes attributes
                ? attributes.getRequest()
                : null;
    }

    private InetAddress visitor(HttpServletRequest wrapped) {
        // Spring hides the header and puts its first entry, which anybody may have written, in place
        // of the caller. The request below Spring's still has both.
        ServletRequest request = wrapped;
        while (request instanceof ServletRequestWrapper wrapper) {
            request = wrapper.getRequest();
        }
        HttpServletRequest http = (HttpServletRequest) request;
        return visitor(http.getRemoteAddr(), Collections.list(http.getHeaders(HEADER)));
    }

    /** Null when not even the server knows. */
    private InetAddress visitor(String caller, List<String> lines) {
        InetAddress address = parse(caller);
        // Some proxies add a line of their own instead of adding to the one that is there.
        String[] entries = String.join(",", lines).split(",", -1);
        for (int i = entries.length - 1; i >= 0; i--) {
            InetAddress before = parse(entries[i]);
            if (address == null || before == null) {
                break;
            }
            if (!isProxy(address)) {
                if (!named && isPrivate(address)) {
                    tell("A proxy at a private address passes visitors on, but this server is not told about it, so they "
                            + "all count as one when wrong passwords are counted. Set SERVER_FORWARD_HEADERS_STRATEGY=framework, "
                            + "or CC_TRUSTED_PROXIES to the address of the proxy. Without a proxy, ignore this.");
                }
                break;
            }
            address = before;
            if (!named) {
                if (i > 0 && isPrivate(address)) {
                    tell("Visitors seem to come through more than one proxy. If so, set CC_TRUSTED_PROXIES to their "
                            + "addresses, or they all count as one when wrong passwords are counted.");
                }
                break;
            }
        }
        return address;
    }

    /** Once, because anybody can cause it. */
    private void tell(String message) {
        if (told.compareAndSet(false, true)) {
            logger.warn(message);
        }
    }

    private boolean isProxy(InetAddress address) {
        return !named && address.isLoopbackAddress() || privateNetwork && isPrivate(address)
                || proxies.stream().anyMatch(range -> range.contains(address));
    }

    private static boolean isPrivate(InetAddress address) {
        byte[] bytes = address.getAddress();
        return address.isLoopbackAddress() || address.isSiteLocalAddress() || address.isLinkLocalAddress()
                || bytes.length == 16 && (bytes[0] & 0xFE) == 0xFC;
    }

    private static String text(InetAddress address) {
        return address == null ? "unknown" : address.getHostAddress();
    }

    private static Range range(String text) {
        int slash = text.indexOf('/');
        InetAddress start = parse(slash < 0 ? text : text.substring(0, slash));
        int most = start == null ? 0 : start.getAddress().length * 8;
        String bits = slash < 0 ? String.valueOf(most) : text.substring(slash + 1);
        if (start == null || !bits.matches("\\d{1,3}") || Integer.parseInt(bits) > most) {
            throw new IllegalArgumentException("CC_TRUSTED_PROXIES: \"" + text + "\" is not an address. Use addresses "
                    + "like 172.18.0.2 or 172.18.0.0/16, the word private, or none, with commas in between.");
        }
        return new Range(start.getAddress(), Integer.parseInt(bits));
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
