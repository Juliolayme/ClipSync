package com.acme.clipcascade.config;

import java.io.IOException;
import java.util.Set;

import org.apache.coyote.CloseNowException;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.lang.NonNull;
import org.springframework.web.filter.OncePerRequestFilter;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletInputStream;
import jakarta.servlet.ServletOutputStream;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

/**
 * For the public addresses of links, see docs/v1/HELD.md, section 6. Pages of other sites are turned away, nothing is
 * read that nobody here wants, and errors are answered with their status alone, because an error page would leave a
 * session behind.
 */
class HeldLinksFilter extends OncePerRequestFilter {

    /** Spring would unpack others by itself, however large, before anybody here has a look. */
    private static final Set<String> TYPES = Set.of(MediaType.APPLICATION_JSON_VALUE, MediaType.APPLICATION_OCTET_STREAM_VALUE);

    @Override
    protected void doFilterInternal(@NonNull HttpServletRequest request, @NonNull HttpServletResponse response,
            @NonNull FilterChain chain) throws ServletException, IOException {
        boolean hasBody = !request.getInputStream().isFinished();
        boolean isReading = HttpMethod.GET.matches(request.getMethod()) || HttpMethod.HEAD.matches(request.getMethod());
        if (!ShareHandshake.isOwnPage(request.getHeader(HttpHeaders.ORIGIN), request.getHeader(HttpHeaders.HOST),
                request.getServerName(), request.getServerPort())) {
            response.setStatus(HttpServletResponse.SC_FORBIDDEN);
        } else if (hasBody && (isReading || request.getContentType() == null || !TYPES.contains(request.getContentType()))) {
            response.setStatus(HttpServletResponse.SC_UNSUPPORTED_MEDIA_TYPE);
        } else {
            chain.doFilter(request, hasBody ? new LastAnswer(request, response) : new StatusOnly(response));
        }
        if (hasBody) {
            cutWhenUnread(request, response);
        }
    }

    /**
     * When the answer came before the body was read. Tomcat would go on reading, and somebody who sends slowly would
     * keep a thread for that. What is here already can go, so that a small body does not cost the connection.
     */
    static void cutWhenUnread(HttpServletRequest request, HttpServletResponse response) throws IOException {
        if (isUnread(request)) {
            response.setHeader(HttpHeaders.CONNECTION, "close"); // Or the next request might still use this one.
            response.getOutputStream().close(); // All of the answer goes out first.
            throw new CloseNowException();
        }
    }

    private static boolean isUnread(HttpServletRequest request) throws IOException {
        ServletInputStream body = request.getInputStream();
        byte[] some = new byte[8 << 10];
        for (int i = 0; i < 8 && !body.isFinished() && body.available() > 0; i++) {
            body.read(some);
        }
        return !body.isFinished();
    }

    /** One with a text begins to go out before the filter is asked again, so it says here already that it is the last one. */
    private static final class LastAnswer extends StatusOnly {
        private final HttpServletRequest request;

        private LastAnswer(HttpServletRequest request, HttpServletResponse response) {
            super(response);
            this.request = request;
        }

        @Override
        public ServletOutputStream getOutputStream() throws IOException {
            if (!isCommitted() && isUnread(request)) {
                setHeader(HttpHeaders.CONNECTION, "close");
            }
            return super.getOutputStream();
        }
    }
}
