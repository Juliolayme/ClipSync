package com.acme.clipcascade.config;

import java.io.IOException;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Set;
import java.util.regex.Pattern;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.lang.NonNull;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import com.acme.clipcascade.utils.IpAddressResolver;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletOutputStream;
import jakarta.servlet.WriteListener;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpServletResponseWrapper;

/**
 * What everybody can load without an account: how much of it one address gets, because a rented server
 * has only so much traffic, and how long browsers keep it.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
class PublicPagesFilter extends OncePerRequestFilter {

    /**
     * At one moment 140 people who open a page for the first time: the largest one, /share, needs about 0.5 MB with its letters
     * and pictures, /login 0.36 MB. Or 120 who also sign in, about 0.6 MB. As many again every two hours. See PageLettersTests.
     */
    static final long AT_ONCE = 72L << 20;
    static final Duration AGAIN_AFTER = Duration.ofHours(2);
    /** The heads of both directions and the encryption, also when nothing else is sent. */
    private static final int REQUEST_COST = 1 << 10;

    private static final Set<String> PUBLIC = Set.of("/login", "/logout", "/signup", "/captcha", "/help", "/donate", "/share",
            "/share-info", "/get", "/give", "/link", "/health", "/ping", "/server-identity", "/favicon.ico");

    // With what is in it in its name, see spring.web.resources.chain in application.properties.
    private static final Pattern NEVER_CHANGES = Pattern.compile("/assets/.+-[0-9a-f]{32}\\.(?:js|css)");
    private static final Pattern RARELY_CHANGES = Pattern.compile("/assets/(?:fonts|images)/.+");
    /** What people do with links, see HeldLinks. All of it counts, but for the files themselves the account pays. */
    private static final String OPEN = "/open/";

    private final IpAddressResolver ipAddressResolver;
    private final Allowance allowance;

    @Autowired
    PublicPagesFilter(IpAddressResolver ipAddressResolver) {
        this(ipAddressResolver, new Allowance(AT_ONCE, AGAIN_AFTER, () -> System.nanoTime() / 1_000_000));
    }

    PublicPagesFilter(IpAddressResolver ipAddressResolver, Allowance allowance) {
        this.ipAddressResolver = ipAddressResolver;
        this.allowance = allowance;
    }

    @Override
    protected void doFilterInternal(@NonNull HttpServletRequest request, @NonNull HttpServletResponse response,
            @NonNull FilterChain chain) throws ServletException, IOException {
        // As the server understands it, or /%6cogin would be another page here.
        String path = request.getServletPath();
        boolean isReading = HttpMethod.GET.matches(request.getMethod()) || HttpMethod.HEAD.matches(request.getMethod());
        boolean isAsset = path.startsWith("/assets/");
        boolean isOpen = path.startsWith(OPEN);
        // Whoever is signed in brings a cookie. What the apps ask then is not limited here.
        if (!isOpen && (!isReading || !isAsset && !PUBLIC.contains(path) && request.getHeader(HttpHeaders.COOKIE) != null)) {
            chain.doFilter(request, response);
            return;
        }
        String address = ipAddressResolver.limitKey(request);
        if (allowance.left(address, 1) <= 0) {
            refuse(response, allowance.minutesUntil(address, REQUEST_COST, 1), isOpen);
            if (isOpen) {
                HeldLinksFilter.cutWhenUnread(request, response);
            }
            return;
        }
        if (!SlowVisitors.letIn(request)) {
            response.setStatus(HttpStatus.SERVICE_UNAVAILABLE.value());
            response.setHeader(HttpHeaders.RETRY_AFTER, SlowVisitors.RETRY_AFTER_SECONDS);
            return;
        }
        if (isAsset) {
            // Spring adds the time of the last change, so asking whether there is something new costs little.
            response.setHeader(HttpHeaders.CACHE_CONTROL, NEVER_CHANGES.matcher(path).matches() ? "public, max-age=31536000, immutable"
                    : RARELY_CHANGES.matcher(path).matches() ? "public, max-age=2592000" : "no-cache");
        }
        Counting counted = new Counting(response);
        try {
            chain.doFilter(request, counted);
        } finally {
            boolean isFile = isOpen && MediaType.APPLICATION_OCTET_STREAM_VALUE.equals(response.getContentType());
            allowance.spend(address, REQUEST_COST + (isFile ? 0 : counted.bytes), 1);
        }
    }

    private static void refuse(HttpServletResponse response, int minutes, boolean isOpen) throws IOException {
        response.setStatus(HttpStatus.TOO_MANY_REQUESTS.value());
        response.setHeader(HttpHeaders.RETRY_AFTER, String.valueOf(60 * minutes));
        response.setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
        if (isOpen) { // Asked by a script.
            response.setContentType(MediaType.APPLICATION_JSON_VALUE);
            response.getOutputStream().print("{\"reason\":\"wait\",\"minutes\":" + minutes + "}");
            return;
        }
        response.setContentType("text/plain;charset=UTF-8");
        response.getOutputStream().write(("Mạng của bạn vừa tải trang này quá nhiều. Hãy thử lại sau " + minutes + " phút.\n"
                + "Your network has loaded this page too often. Try again in " + minutes + " min.\n").getBytes(StandardCharsets.UTF_8));
    }

    /** Counts the bytes of the answer. */
    private static class Counting extends HttpServletResponseWrapper {
        private long bytes;
        private ServletOutputStream stream;
        private PrintWriter writer;

        private Counting(HttpServletResponse response) {
            super(response);
        }

        /** Nobody keeps that a file is not there. */
        @Override
        public void sendError(int status) throws IOException {
            setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
            super.sendError(status);
        }

        @Override
        public void sendError(int status, String message) throws IOException {
            setHeader(HttpHeaders.CACHE_CONTROL, "no-store");
            super.sendError(status, message);
        }

        @Override
        public ServletOutputStream getOutputStream() throws IOException {
            if (stream == null) {
                ServletOutputStream real = super.getOutputStream();
                stream = new ServletOutputStream() {
                    @Override
                    public void write(int one) throws IOException {
                        bytes++;
                        real.write(one);
                    }

                    @Override
                    public void write(@NonNull byte[] some, int offset, int length) throws IOException {
                        bytes += length;
                        real.write(some, offset, length);
                    }

                    @Override
                    public void flush() throws IOException {
                        real.flush();
                    }

                    @Override
                    public void close() throws IOException {
                        real.close();
                    }

                    @Override
                    public boolean isReady() {
                        return real.isReady();
                    }

                    @Override
                    public void setWriteListener(WriteListener listener) {
                        real.setWriteListener(listener);
                    }
                };
            }
            return stream;
        }

        /** The pages hold few letters that need more than one byte, so letters are counted here. */
        @Override
        public PrintWriter getWriter() throws IOException {
            if (writer == null) {
                writer = new PrintWriter(super.getWriter()) {
                    @Override
                    public void write(int one) {
                        bytes++;
                        super.write(one);
                    }

                    @Override
                    public void write(@NonNull char[] some, int offset, int length) {
                        bytes += length;
                        super.write(some, offset, length);
                    }

                    @Override
                    public void write(@NonNull String some, int offset, int length) {
                        bytes += length;
                        super.write(some, offset, length);
                    }
                };
            }
            return writer;
        }
    }
}
