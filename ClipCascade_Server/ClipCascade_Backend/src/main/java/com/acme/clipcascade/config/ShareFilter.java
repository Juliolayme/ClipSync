package com.acme.clipcascade.config;

import java.io.IOException;

import org.apache.tomcat.websocket.server.WsHttpUpgradeHandler;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.lang.NonNull;
import org.springframework.web.filter.OncePerRequestFilter;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletRequestWrapper;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpServletResponseWrapper;
import jakarta.servlet.http.HttpUpgradeHandler;

/**
 * For the public addresses of the Share page. They can only be read, and every refusal is answered
 * right here with its status alone: an error page would leave a session behind.
 */
class ShareFilter extends OncePerRequestFilter {

    @Override
    protected void doFilterInternal(@NonNull HttpServletRequest request, @NonNull HttpServletResponse response,
            @NonNull FilterChain chain) throws ServletException, IOException {
        if (!HttpMethod.GET.matches(request.getMethod()) && !HttpMethod.HEAD.matches(request.getMethod())) {
            response.setHeader(HttpHeaders.ALLOW, HttpMethod.GET.name());
            response.setStatus(HttpServletResponse.SC_METHOD_NOT_ALLOWED);
            return;
        }
        chain.doFilter(new WithOwnUpgrade(request), new HttpServletResponseWrapper(response) {
            @Override
            public void sendError(int status) {
                setStatus(status);
            }

            @Override
            public void sendError(int status, String message) {
                setStatus(status);
            }
        });
    }

    /** Puts {@link ShareUpgradeHandler} in the place of the one that Tomcat asks for. */
    private static class WithOwnUpgrade extends HttpServletRequestWrapper {

        private WithOwnUpgrade(HttpServletRequest request) {
            super(request);
        }

        @Override
        public <T extends HttpUpgradeHandler> T upgrade(Class<T> type) throws IOException, ServletException {
            if (type != WsHttpUpgradeHandler.class || !(getAttribute(ShareHandshake.LINE) instanceof ShareLine line)) {
                return super.upgrade(type);
            }
            ShareUpgradeHandler own = super.upgrade(ShareUpgradeHandler.class);
            own.belongsTo(line);
            return type.cast(own);
        }
    }
}
