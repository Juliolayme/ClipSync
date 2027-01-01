package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicBoolean;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.web.embedded.tomcat.TomcatServletWebServerFactory;
import org.springframework.boot.web.server.WebServerFactoryCustomizer;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.test.util.ReflectionTestUtils;

import com.acme.clipcascade.config.SlowVisitors;

/** People who send or read as slowly as they can, against a server that only lives here and has all its threads. */
class SlowVisitorsTests {

    private static final int SOCKETS = 600; // Half as many again as there are threads.
    private static final String LOGIN = "POST /login HTTP/1.1\r\nContent-Type: application/x-www-form-urlencoded\r\n";
    private static final String HEALTH = "GET /health HTTP/1.1\r\n";

    /** Megabytes are on their way at once within one computer, but not to somebody far away. */
    static class LikeOnTheInternet {
        @Bean
        WebServerFactoryCustomizer<TomcatServletWebServerFactory> littleOnItsWay() {
            return factory -> factory.addConnectorCustomizers(connector -> connector.setProperty("socket.txBufSize", "40000"));
        }
    }

    private ConfigurableApplicationContext server;
    private final List<Socket> sockets = new ArrayList<>();
    private final AtomicBoolean isOver = new AtomicBoolean();
    private Thread dripping;

    @AfterEach
    void stop() throws Exception {
        letGo();
        if (server != null) {
            server.close();
        }
    }

    private void letGo() throws Exception {
        isOver.set(true);
        if (dripping != null) {
            dripping.join();
        }
        for (Socket socket : sockets) {
            socket.close();
        }
        sockets.clear();
    }

    private void start() {
        server = new SpringApplication(ClipCascadeApplication.class, LikeOnTheInternet.class).run("--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026",
                "--CC_SERVER_DB_URL=jdbc:h2:mem:slow" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL");
    }

    /** This computer passes for a proxy, so it can say where somebody comes from. */
    private Socket ask(String address, String head, String body) throws Exception {
        Socket socket = new Socket();
        socket.setReceiveBufferSize(4 << 10); // Before it connects, so that little fits on the way.
        socket.setSoTimeout(10_000);
        socket.connect(new InetSocketAddress("127.0.0.1",
                Integer.parseInt(server.getEnvironment().getProperty("local.server.port"))));
        socket.getOutputStream().write((head + "Host: localhost\r\nX-Forwarded-For: " + address + "\r\n\r\n" + body)
                .getBytes(StandardCharsets.US_ASCII));
        return socket;
    }

    /** All that the server says until it closes the connection. */
    private static String said(Socket socket) {
        StringBuilder said = new StringBuilder();
        byte[] some = new byte[8192];
        try {
            for (int got; (got = socket.getInputStream().read(some)) >= 0;) {
                said.append(new String(some, 0, got, StandardCharsets.ISO_8859_1));
            }
        } catch (SocketTimeoutException e) {
            return "still open: " + said;
        } catch (IOException e) {
            // Cut while something was still on its way to the server.
        }
        return said.toString();
    }

    private void answersAtOnce(String status, String address, String head, String body) throws Exception {
        long began = System.nanoTime();
        try (Socket socket = ask(address, head + "Connection: close\r\n", body)) {
            String said = said(socket);
            assertTrue(said.startsWith("HTTP/1.1 " + status), said);
        }
        long milliseconds = Duration.ofNanos(System.nanoTime() - began).toMillis();
        assertTrue(milliseconds < 2_000, "it took " + milliseconds + " ms");
    }

    /** Each of them says one more letter every half second. */
    private void drip() {
        dripping = new Thread(() -> {
            while (!isOver.get()) {
                for (Socket socket : sockets) {
                    try {
                        socket.getOutputStream().write('x');
                    } catch (IOException e) {
                        // Cut.
                    }
                }
                try {
                    Thread.sleep(500);
                } catch (InterruptedException e) {
                    return;
                }
            }
        });
        dripping.start();
    }

    @ParameterizedTest
    @ValueSource(strings = { LOGIN + "Content-Length: 1000000\r\n",
            "PUT /held/AAAAAAAAAAAAAAAAAAAAAA/records/0 HTTP/1.1\r\nConnection: close\r\nContent-Type: application/octet-stream\r\nContent-Length: 8000000\r\n",
            "GET /health HTTP/1.1\r\nContent-Length: 1000000\r\n",
            "OPTIONS * HTTP/1.1\r\nContent-Length: 1000000\r\n", // Tomcat answers this by itself.
            "POST /sign-in-parameters HTTP/1.1\r\nTransfer-Encoding: chunked\r\n" })
    void whoeverSendsSlowlyTakesNobodyTheServer(String head) throws Exception {
        start();
        for (int i = 0; i < SOCKETS; i++) {
            sockets.add(ask("203.0.113.1", head, head.contains("chunked") ? "5;" : "x"));
        }
        drip();
        for (int i = 0; i < 4; i++) {
            Thread.sleep(1_000);
            answersAtOnce("200", "192.0.2.1", HEALTH, "");
            answersAtOnce("302", "192.0.2.1", LOGIN + "Content-Length: 3\r\n", "a=b"); // Read, and without a token.
        }
    }

    static List<String> requestsWithLongAnswers() {
        return List.of("GET /assets/images/logo.png HTTP/1.1\r\nHost: localhost\r\n",
                // Any cookie passes for a sign-in at first, and the way to the sign-in page names the host.
                "GET /held HTTP/1.1\r\nCookie: a=b\r\nHost: " + "a".repeat(6_000) + "\r\n");
    }

    @ParameterizedTest
    @MethodSource("requestsWithLongAnswers")
    void whoeverNeverReadsTakesNobodyTheServer(String request) throws Exception {
        start();
        String one = request + "X-Forwarded-For: 203.0.113.1\r\n\r\n";
        for (int i = 0; i < SOCKETS; i++) {
            sockets.add(ask("203.0.113.1", one.repeat(20) + HEALTH, ""));
        }
        for (int i = 0; i < 4; i++) {
            Thread.sleep(1_000);
            answersAtOnce("200", "192.0.2.1", HEALTH, "");
        }
    }

    @Test
    void aHeadThatNeverEndsAndAConnectionThatIsOnlyOpenKeepNoThread() throws Exception {
        start();
        for (int i = 0; i < SOCKETS; i++) {
            sockets.add(ask("203.0.113.1", HEALTH, ""));
        }
        for (int i = 0; i < SOCKETS; i++) {
            Socket socket = ask("203.0.113.1", HEALTH, "");
            socket.getOutputStream().write("GET /health HTTP/1.1\r\nX-A: ".getBytes(StandardCharsets.US_ASCII));
            sockets.add(socket);
        }
        drip();
        Thread.sleep(1_000);
        answersAtOnce("200", "192.0.2.1", HEALTH, "");
    }

    /** With enough addresses all places can be taken. What needs none goes on, and soon everybody can come again. */
    @Test
    void someThreadsAreAlwaysFree() throws Exception {
        start();
        for (int i = 0; i < SOCKETS; i++) {
            sockets.add(ask("203.0." + i / 200 + "." + i % 200, LOGIN + "Content-Length: 1000000\r\n", "x"));
        }
        drip();
        Thread.sleep(2_000);
        answersAtOnce("503", "192.0.2.1", HEALTH, "");
        answersAtOnce("302", "192.0.2.1", "GET /validate-session HTTP/1.1\r\nCookie: a=b\r\n", "");
        letGo();
        Thread.sleep(1_000);
        answersAtOnce("200", "192.0.2.1", HEALTH, "");
        assertEquals(0, ReflectionTestUtils.getField(server.getBean(SlowVisitors.class), "takenByAll"));
    }

    /** A line at home often gets 256 networks of IPv6, and a rented server even more. All of them are one visitor here. */
    @Test
    void manyNetworksOfOneLineAreOneAddress() throws Exception {
        start();
        for (int i = 0; i < SOCKETS; i++) {
            sockets.add(ask("2001:db8:0:" + Integer.toHexString(i) + "::1", LOGIN + "Content-Length: 1000000\r\n", "x"));
        }
        drip();
        Thread.sleep(2_000);
        answersAtOnce("200", "192.0.2.1", HEALTH, "");
        answersAtOnce("200", "2001:db8:1::1", HEALTH, "");
    }

    /** People in one mobile network, whose body comes a moment after the head. */
    @Test
    void aCrowdBehindOneAddressIsServed() throws Exception {
        start();
        ExecutorService people = Executors.newFixedThreadPool(80);
        try {
            List<Future<String>> answers = new ArrayList<>();
            for (int i = 0; i < 800; i++) {
                boolean isLogin = i % 2 == 0;
                answers.add(people.submit(() -> {
                    try (Socket socket = ask("198.51.100.1", (isLogin ? LOGIN + "Content-Length: 3\r\n" : HEALTH)
                            + "Connection: close\r\n", "")) {
                        if (isLogin) {
                            Thread.sleep(100);
                            socket.getOutputStream().write("a=b".getBytes(StandardCharsets.US_ASCII));
                        }
                        return said(socket);
                    }
                }));
            }
            for (int i = 0; i < 800; i++) {
                String said = answers.get(i).get();
                assertTrue(said.startsWith(i % 2 == 0 ? "HTTP/1.1 302" : "HTTP/1.1 200"), said);
            }
        } finally {
            people.shutdownNow();
        }
    }

    /** The times are shorter here: two seconds in all, or as long as 4 KiB a second need. */
    @Test
    void aBodyMayTakeItsTimeWhenItComesSteadily() throws Exception {
        start();
        ReflectionTestUtils.setField(server.getBean(SlowVisitors.class), "longestWait", Duration.ofSeconds(2).toNanos());
        try (Socket slow = ask("192.0.2.1", LOGIN + "Content-Length: 40000\r\nConnection: close\r\n", "");
                Socket crawling = ask("192.0.2.2", LOGIN + "Content-Length: 40000\r\n", "")) {
            sockets.add(crawling);
            drip();
            for (int i = 0; i < 20; i++) { // 8 KiB a second.
                slow.getOutputStream().write("x".repeat(2_000).getBytes(StandardCharsets.US_ASCII));
                Thread.sleep(250);
            }
            String said = said(slow);
            assertTrue(said.startsWith("HTTP/1.1 302"), said);
            assertEquals("", said(crawling), "cut like a line that breaks");
        }
    }

    /** Around the pieces of a body there is room for words that nobody needs. Those are read in one go, however slowly they come. */
    @ParameterizedTest
    @ValueSource(strings = { "1;", "1\r\na\r\n0\r\nX-A: " })
    void whatStandsAroundABodyMayNotTakeLongerThanTheBody(String beginning) throws Exception {
        start();
        ReflectionTestUtils.setField(server.getBean(SlowVisitors.class), "longestWait", Duration.ofSeconds(2).toNanos());
        try (Socket crawling = ask("192.0.2.1", LOGIN + "Transfer-Encoding: chunked\r\n", beginning)) {
            sockets.add(crawling);
            drip();
            String said = said(crawling);
            assertFalse(said.startsWith("still open"), said);
        }
    }

    /** An app that is still sending learns why its body is not wanted, and goes on with the same connection. */
    @Test
    void whoeverSendsAWholeBodyThatNobodyWantsHearsTheAnswer() throws Exception {
        start();
        try (Socket socket = ask("192.0.2.1", "PUT /held/AAAAAAAAAAAAAAAAAAAAAA/records/0 HTTP/1.1\r\nContent-Length: 8000000\r\n", "")) {
            Thread.sleep(500); // It is refused by now.
            socket.getOutputStream().write(new byte[8_000_000]);
            socket.getOutputStream().write((HEALTH + "Host: localhost\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            String said = said(socket);
            assertTrue(said.startsWith("HTTP/1.1 302") && said.contains("HTTP/1.1 200"), said);
        }
        long began = System.nanoTime();
        try (Socket socket = ask("192.0.2.1", "PUT /held/AAAAAAAAAAAAAAAAAAAAAA/records/0 HTTP/1.1\r\nContent-Length: 8000000\r\n", "")) {
            sockets.add(socket);
            socket.setSoTimeout(30_000);
            drip();
            assertTrue(said(socket).startsWith("HTTP/1.1 302"));
        }
        long seconds = Duration.ofNanos(System.nanoTime() - began).toSeconds();
        assertTrue(seconds >= 9 && seconds < 15, "it was read for " + seconds + " s");
    }

    /** So many of these may be on their way to somebody who asks one after the other, see server.tomcat.max-keep-alive-requests. */
    @Test
    void answersWithoutABodyFitOnTheirWay() throws Exception {
        start();
        String one = "GET /held HTTP/1.1\r\nCookie: a=b\r\n";
        try (Socket socket = ask("192.0.2.1", (one + "Host: localhost\r\n\r\n").repeat(19) + one, "")) {
            String said = said(socket);
            assertEquals(20, said.split("HTTP/1.1 302", -1).length - 1);
            assertTrue(said.length() < 28 << 10, said.length() + " bytes");
        }
    }
}
