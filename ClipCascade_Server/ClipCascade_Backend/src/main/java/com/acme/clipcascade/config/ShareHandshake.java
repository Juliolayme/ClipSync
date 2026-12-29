package com.acme.clipcascade.config;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;
import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.http.server.ServerHttpRequest;
import org.springframework.http.server.ServerHttpResponse;
import org.springframework.http.server.ServletServerHttpRequest;
import org.springframework.lang.NonNull;
import org.springframework.lang.Nullable;
import org.springframework.security.core.session.SessionInformation;
import org.springframework.security.core.session.SessionRegistry;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketHandler;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.server.HandshakeInterceptor;

import com.acme.clipcascade.utils.IpAddressResolver;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;

/**
 * Looks at a request for /sharing before it becomes a socket: which page it comes from, from which
 * address, and whether its cookie still belongs to a login. A login is not needed.
 */
@Component
class ShareHandshake implements HandshakeInterceptor {

    static final String ADDRESS = ShareHandshake.class.getName() + ".address";
    static final String USERNAME = ShareHandshake.class.getName() + ".username";

    private final SessionRegistry sessionRegistry;
    private final IpAddressResolver ipAddressResolver;

    ShareHandshake(SessionRegistry sessionRegistry, IpAddressResolver ipAddressResolver) {
        this.sessionRegistry = sessionRegistry;
        this.ipAddressResolver = ipAddressResolver;
    }

    /** Null for guests. */
    static String username(WebSocketSession session) {
        return (String) session.getAttributes().get(USERNAME);
    }

    @Override
    public boolean beforeHandshake(@NonNull ServerHttpRequest request, @NonNull ServerHttpResponse response,
            @NonNull WebSocketHandler handler, @NonNull Map<String, Object> attributes) {
        if (!(request instanceof ServletServerHttpRequest servletRequest)) {
            response.setStatusCode(HttpStatus.BAD_REQUEST);
            return false;
        }
        HttpServletRequest http = servletRequest.getServletRequest();
        if (!isUpgrade(http)) {
            response.setStatusCode(HttpStatus.BAD_REQUEST);
            return false;
        }
        if (!isOwnPage(http.getHeader("Origin"), http.getHeader("Host"), http.getServerName(), http.getServerPort())) {
            response.setStatusCode(HttpStatus.FORBIDDEN);
            return false;
        }
        attributes.put(ADDRESS, ipAddressResolver.limitKey(http));
        if (http.getUserPrincipal() != null && isSignedIn(http.getSession(false))) {
            attributes.put(USERNAME, http.getUserPrincipal().getName());
        }
        return true;
    }

    /** Spring would write what is wrong into the log as an error, with words the visitor chose. */
    private static boolean isUpgrade(HttpServletRequest request) {
        String connection = request.getHeader("Connection");
        String key = request.getHeader("Sec-WebSocket-Key");
        return "websocket".equalsIgnoreCase(request.getHeader("Upgrade"))
                && connection != null && connection.toLowerCase(Locale.ROOT).contains("upgrade")
                && "13".equals(request.getHeader("Sec-WebSocket-Version"))
                && key != null && key.matches("[A-Za-z0-9+/]{22}==");
    }

    /** A login that was ended keeps its session until its next request, which is not one to this address. */
    private boolean isSignedIn(HttpSession session) {
        SessionInformation login = session == null ? null : sessionRegistry.getSessionInformation(session.getId());
        return login != null && !login.isExpired();
    }

    /**
     * Apps send no Origin, browsers always do. The scheme is left out, because a proxy that adds
     * HTTPS may not tell. The host is what the browser asked for, or what a proxy says it was.
     */
    static boolean isOwnPage(String origin, String host, String serverName, int serverPort) {
        if (origin == null) {
            return true;
        }
        try {
            URI page = new URI(origin);
            if (page.getHost() == null || page.getScheme() == null) {
                return false;
            }
            int usual = "https".equalsIgnoreCase(page.getScheme()) ? 443 : 80;
            int port = page.getPort() == -1 ? usual : page.getPort();
            String asked = host == null ? "" : host.toLowerCase(Locale.ROOT);
            String name = page.getHost().toLowerCase(Locale.ROOT);
            return asked.equals(name + ":" + port) || port == usual && asked.equals(name)
                    || name.equalsIgnoreCase(serverName) && port == serverPort;
        } catch (URISyntaxException e) {
            return false;
        }
    }

    @Override
    public void afterHandshake(@NonNull ServerHttpRequest request, @NonNull ServerHttpResponse response,
            @NonNull WebSocketHandler handler, @Nullable Exception exception) {
        // Nothing to do.
    }
}
