package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.net.InetSocketAddress;
import java.net.StandardSocketOptions;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.nio.channels.SocketChannel;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;

/** People who want to bring the Share page down, against a server that only lives here. */
class ShareAttackTests {

    private ConfigurableApplicationContext server;
    private final List<Line> lines = new ArrayList<>();

    @AfterEach
    void stop() throws Exception {
        for (Line line : lines) {
            line.channel.close();
        }
        if (server != null) {
            server.close();
        }
    }

    private void start() {
        server = new SpringApplication(ClipCascadeApplication.class).run("--server.port=0",
                "--CC_SHARE_ENABLED=true",
                "--CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026",
                "--CC_SERVER_DB_URL=jdbc:h2:mem:attack" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL");
    }

    private int port() {
        return Integer.parseInt(server.getEnvironment().getProperty("local.server.port"));
    }

    /** A connection without any library, so that it can be as rude as it wants. */
    private class Line {
        private final SocketChannel channel = SocketChannel.open();
        private String status = "";

        Line(String address) throws Exception {
            lines.add(this);
            channel.setOption(StandardSocketOptions.SO_RCVBUF, 4 << 10); // Before it connects, so that little fits on the way.
            channel.connect(new InetSocketAddress("127.0.0.1", port()));
            channel.write(ByteBuffer.wrap(("GET /sharing HTTP/1.1\r\nHost: localhost:" + port() + "\r\nConnection: Upgrade\r\n"
                    + "Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                    + "X-Forwarded-For: " + address + "\r\n\r\n").getBytes(StandardCharsets.US_ASCII)));
            channel.socket().setSoTimeout(10_000);
            StringBuilder head = new StringBuilder();
            while (!head.toString().endsWith("\r\n\r\n")) {
                int next = channel.socket().getInputStream().read();
                if (next < 0) {
                    break;
                }
                head.append((char) next);
            }
            status = head.toString().split(" ")[1];
            channel.configureBlocking(false);
        }

        /** Whatever fits right now, without ever waiting. */
        int push(ByteBuffer bytes) {
            try {
                return channel.write(bytes);
            } catch (java.io.IOException e) {
                return -1; // The server has had enough.
            }
        }
    }

    private static final int PING = 0x89;

    private static ByteBuffer frames(int opcode, int length, int count) {
        ByteBuffer frames = ByteBuffer.allocate((6 + length) * count);
        for (int i = 0; i < count; i++) {
            frames.put((byte) opcode).put((byte) (0x80 | length)).putInt(0).position(frames.position() + length);
        }
        return frames.flip();
    }

    private long secondsForAnAnswer() throws Exception {
        long began = System.nanoTime();
        HttpResponse<String> answer = HttpClient.newHttpClient().send(HttpRequest.newBuilder(
                URI.create("http://127.0.0.1:" + port() + "/health")).timeout(Duration.ofSeconds(25)).build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, answer.statusCode());
        return Duration.ofNanos(System.nanoTime() - began).toSeconds();
    }

    /** The answers to a ping are written on the thread that reads it, and there are only 200 of those. */
    @Test
    void whoeverSendsPingsAndNeverReadsTakesNobodyTheServer() throws Exception {
        start();
        for (int i = 0; i < 240; i++) {
            assertEquals("101", new Line("203.0.113." + i / 40).status);
        }
        ByteBuffer pings = frames(PING, 125, 500);
        long[] sent = new long[lines.size()];
        for (int round = 0; round < 100; round++) {
            for (int i = 0; i < sent.length; i++) {
                sent[i] += Math.max(0, lines.get(i).push(pings.rewind()));
            }
            Thread.sleep(20);
        }
        System.out.println("Pings that fitted on each line: " + java.util.Arrays.stream(sent).summaryStatistics());
        long blocked = Thread.getAllStackTraces().values().stream().filter(stack -> java.util.Arrays.stream(stack)
                .anyMatch(frame -> frame.getMethodName().equals("sendPong"))).count();
        System.out.println("Threads that wait to answer a ping: " + blocked);
        long seconds = secondsForAnAnswer();
        System.out.println("Seconds for somebody else: " + seconds);
        assertTrue(seconds < 3, "somebody else waited " + seconds + " s");
    }

    private String get(String path, String address) throws Exception {
        return HttpClient.newHttpClient().send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port() + path))
                .header("X-Forwarded-For", address).build(), HttpResponse.BodyHandlers.ofString()).body();
    }

    /** What the server says until it closes the connection. Null when it is still open after that many seconds. */
    private static String readsToTheEnd(Line line, int seconds) throws Exception {
        long until = System.nanoTime() + Duration.ofSeconds(seconds).toNanos();
        StringBuilder said = new StringBuilder();
        ByteBuffer some = ByteBuffer.allocate(64 << 10);
        while (System.nanoTime() < until) {
            some.clear();
            int read;
            try {
                read = line.channel.read(some);
            } catch (java.io.IOException e) {
                read = -1;
            }
            if (read < 0) {
                return said.toString();
            }
            if (read == 0) {
                Thread.sleep(5);
            }
            said.append(new String(some.array(), 0, read, StandardCharsets.ISO_8859_1));
        }
        return null;
    }

    /** Whoever only wants to use up the traffic of the server, with frames for nobody or with pings. */
    @Test
    void whatNobodyGetsIsReadOnlyForAMoment() throws Exception {
        start();
        for (int opcode : new int[] { 0x82, PING }) {
            Line line = new Line("198.51.100." + opcode);
            ByteBuffer frames = frames(opcode, 125, 4_000);
            long sent = 0;
            long until = System.nanoTime() + Duration.ofSeconds(10).toNanos();
            StringBuilder said = new StringBuilder();
            ByteBuffer some = ByteBuffer.allocate(256 << 10);
            boolean isOpen = true;
            while (isOpen && System.nanoTime() < until) {
                int pushed = line.push(frames.hasRemaining() ? frames : frames.rewind());
                some.clear();
                int read = -1;
                try {
                    read = pushed < 0 ? -1 : line.channel.read(some);
                } catch (java.io.IOException e) {
                    // Closed.
                }
                isOpen = read >= 0;
                sent += Math.max(0, pushed);
                said.append(new String(some.array(), 0, Math.max(0, read), StandardCharsets.ISO_8859_1));
            }
            assertFalse(isOpen, "still open after " + sent + " bytes");
            System.out.println("Bytes that went into a line for nobody, opcode " + opcode + ": " + sent);
            assertTrue(said.toString().contains("Too much data"), "the reason");
            // What waits in the buffers of the system, and what Tomcat reads before the next look at the pings.
            assertTrue(sent < (opcode == PING ? 200L << 20 : 30L << 20), "sent " + sent);
        }
    }

    /** Whoever does not answer the goodbye holds its place, but not for long. */
    @Test
    void aClosedConnectionCountsUntilItIsReallyGone() throws Exception {
        start();
        String address = "192.0.2.33";
        List<Line> stubborn = new ArrayList<>();
        for (int i = 0; i < 40; i++) {
            Line line = new Line(address);
            assertEquals("101", line.status);
            byte[] other = "{\"type\":\"HOST\",\"version\":2}".getBytes(StandardCharsets.US_ASCII);
            line.push(ByteBuffer.allocate(6 + other.length).put((byte) 0x81).put((byte) (0x80 | other.length)).putInt(0).put(other).flip());
            stubborn.add(line);
        }
        Thread.sleep(1_000); // By now the server has said goodbye to all of them.
        assertEquals("429", new Line(address).status);
        assertTrue(get("/share-info", address).contains("\"refuses\":\"crowded\",\"minutes\":1"));
        assertEquals("101", new Line("192.0.2.34").status);
        long began = System.nanoTime();
        for (Line line : stubborn) {
            String said = readsToTheEnd(line, 15);
            assertNotNull(said, "Tomcat still holds it");
            assertTrue(said.contains("Another version"));
        }
        long seconds = Duration.ofNanos(System.nanoTime() - began).toSeconds();
        System.out.println("Seconds until the last one was gone: " + seconds);
        assertTrue(seconds < 10, "it took " + seconds + " s");
        Thread.sleep(1_500);
        assertEquals("101", new Line(address).status);
    }

    @Test
    void anAddressCannotOpenOneConnectionAfterTheOther() throws Exception {
        start();
        int opened = 0;
        for (int i = 0; i < 130; i++) {
            Line line = new Line("192.0.2.40");
            opened += "101".equals(line.status) ? 1 : 0;
            line.channel.close();
            lines.remove(line);
            for (int wait = 0; i % 20 == 19 && wait < 50; wait++) {
                Thread.sleep(20); // Until the server has noticed, so that it is not about how many are open.
            }
        }
        assertEquals(120, opened);
        assertTrue(get("/share-info", "192.0.2.40").contains("\"refuses\":\"often\""));
    }
}
