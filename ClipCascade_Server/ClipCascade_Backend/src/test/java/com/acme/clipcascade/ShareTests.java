package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.Socket;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.WebSocket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;

/** The Share page on a running server, see docs/v1/SHARE.md. What needs a clock is in ShareWebSocketHandlerTests. */
class ShareTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final String HOST = "{\"type\":\"HOST\",\"version\":1}";

    private final String database = "jdbc:h2:mem:share" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL";
    private ConfigurableApplicationContext server;

    @AfterEach
    void stop() {
        if (server != null) {
            server.close();
        }
    }

    private void start(String... settings) {
        startAgain(settings);
        assertNotNull(server.getBean(FacadeUserService.class)
                .registerUser(new Users("lan", hash(PASSWORD), RoleConstants.USER)));
    }

    /** With what is in the database already. */
    private void startAgain(String... settings) {
        List<String> args = new ArrayList<>(List.of(
                "--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD,
                "--CC_SERVER_DB_URL=" + database));
        Arrays.stream(settings).map(setting -> "--" + setting).forEach(args::add);
        server = new SpringApplication(ClipCascadeApplication.class).run(args.toArray(String[]::new));
    }

    private int port() {
        return Integer.parseInt(server.getEnvironment().getProperty("local.server.port"));
    }

    private String url(String path) {
        return "http://localhost:" + port() + path;
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    private int sessionRows() {
        return server.getBean(JdbcTemplate.class).queryForObject("SELECT COUNT(*) FROM SPRING_SESSION", Integer.class);
    }

    private class Browser {
        private final HttpClient client = HttpClient.newBuilder()
                .cookieHandler(new CookieManager(null, CookiePolicy.ACCEPT_ALL))
                .followRedirects(HttpClient.Redirect.NEVER).build();

        HttpResponse<String> call(String method, String path, String... headers) throws Exception {
            HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(url(path)))
                    .method(method, HttpRequest.BodyPublishers.noBody());
            if (headers.length > 0) {
                request.headers(headers);
            }
            return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
        }

        HttpResponse<String> get(String path) throws Exception {
            return call("GET", path);
        }

        Browser signIn() throws Exception {
            return signIn("lan");
        }

        Browser signIn(String username) throws Exception {
            Matcher csrf = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"").matcher(get("/login").body());
            assertTrue(csrf.find());
            String form = "username=" + username + "&password=" + hash(PASSWORD)
                    + "&_csrf=" + URLEncoder.encode(csrf.group(1), StandardCharsets.UTF_8);
            client.send(HttpRequest.newBuilder(URI.create(url("/login")))
                    .header("Content-Type", "application/x-www-form-urlencoded")
                    .POST(HttpRequest.BodyPublishers.ofString(form)).build(), HttpResponse.BodyHandlers.ofString());
            assertEquals(200, get("/whoami").statusCode());
            return this;
        }

        void signOut() throws Exception {
            JsonNode csrf = MAPPER.readTree(get("/csrf-token").body());
            assertEquals(302, call("POST", "/logout", csrf.get("headerName").asText(), csrf.get("token").asText()).statusCode());
        }

        Visitor connect() {
            Visitor visitor = new Visitor();
            visitor.socket = client.newWebSocketBuilder()
                    .buildAsync(URI.create(url("/sharing").replace("http", "ws")), visitor).join();
            return visitor;
        }
    }

    private static class Visitor implements WebSocket.Listener {
        private final BlockingQueue<String> texts = new LinkedBlockingQueue<>();
        private final BlockingQueue<byte[]> records = new LinkedBlockingQueue<>();
        private final CompletableFuture<Integer> closed = new CompletableFuture<>();
        private final StringBuilder text = new StringBuilder();
        private final ByteBuffer binary = ByteBuffer.allocate(300 << 10);
        private volatile boolean reads = true;
        private WebSocket socket;

        Visitor say(String text) {
            socket.sendText(text, true).join();
            return this;
        }

        JsonNode next(String type) throws Exception {
            String text = texts.poll(10, TimeUnit.SECONDS);
            assertNotNull(text, "no " + type);
            JsonNode frame = MAPPER.readTree(text);
            assertEquals(type, frame.get("type").asText());
            return frame;
        }

        JsonNode host() throws Exception {
            return say(HOST).next("ROOM");
        }

        Visitor join(JsonNode room) {
            return say("{\"type\":\"JOIN\",\"version\":1,\"id\":\"" + room.get("id").asText() + "\"}");
        }

        int closed() throws Exception {
            return closed.get(20, TimeUnit.SECONDS);
        }

        @Override
        public CompletionStage<?> onText(WebSocket socket, CharSequence data, boolean last) {
            text.append(data);
            if (last) {
                texts.add(text.toString());
                text.setLength(0);
            }
            socket.request(1);
            return null;
        }

        @Override
        public CompletionStage<?> onBinary(WebSocket socket, ByteBuffer data, boolean last) {
            binary.put(data);
            if (last) {
                records.add(Arrays.copyOf(binary.array(), binary.position()));
                binary.clear();
            }
            if (reads) {
                socket.request(1);
            }
            return null;
        }

        @Override
        public CompletionStage<?> onClose(WebSocket socket, int code, String reason) {
            closed.complete(code);
            return null;
        }

        @Override
        public void onError(WebSocket socket, Throwable error) {
            closed.complete(-1);
        }
    }

    /** The status of an upgrade with any headers, which java.net.http would not let a test choose. */
    private int upgrade(String method, String... headers) throws Exception {
        try (Socket socket = new Socket("localhost", port())) {
            socket.setSoTimeout(10_000);
            StringBuilder request = new StringBuilder(method + " /sharing HTTP/1.1\r\nHost: localhost:" + port() + "\r\n"
                    + "Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nContent-Length: 0\r\n");
            for (String header : headers) {
                if (header.startsWith("Upgrade: ")) {
                    request.setLength(0);
                    request.append("GET /sharing HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\n");
                }
                request.append(header).append("\r\n");
            }
            socket.getOutputStream().write(request.append("\r\n").toString().getBytes(StandardCharsets.US_ASCII));
            BufferedReader answer = new BufferedReader(new InputStreamReader(socket.getInputStream(), StandardCharsets.US_ASCII));
            String status = answer.readLine();
            for (String line; (line = answer.readLine()) != null && !line.isEmpty();) {
                assertFalse(line.toLowerCase().startsWith("set-cookie"), line);
            }
            return Integer.parseInt(status.split(" ")[1]);
        }
    }

    private static final String KEY = "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==";

    @Test
    void switchedOffItIsNotThere() throws Exception {
        start();
        Browser visitor = new Browser();
        assertEquals("{\"version\":1,\"enabled\":false,\"stunUrl\":\"\"}", visitor.get("/share-info").body());
        HttpResponse<String> page = visitor.get("/share");
        assertEquals(200, page.statusCode());
        assertTrue(page.body().contains("data-i18n=\"share.offHeading\""));
        assertFalse(page.body().contains("share-core.js"));
        assertEquals(404, upgrade("GET", KEY));
        assertFalse(visitor.get("/login").body().contains("href=\"/share\""));
        assertTrue(visitor.get("/share/").statusCode() == 302 && visitor.get("/shares").statusCode() == 302);
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void nothingHereMakesASessionAndNothingElseIsPublic(boolean persistent) throws Exception {
        start("CC_SHARE_ENABLED=true", "CC_SESSION_PERSISTENCE_ENABLED=" + persistent);
        Browser visitor = new Browser();
        Browser member = new Browser().signIn();
        int before = persistent ? sessionRows() : 0;

        for (Browser browser : List.of(visitor, member)) {
            HttpResponse<String> info = browser.get("/share-info");
            assertEquals("{\"version\":1,\"enabled\":true,\"stunUrl\":\"stun:stun.l.google.com:19302\"}", info.body());
            HttpResponse<String> page = browser.get("/share");
            assertTrue(Pattern.compile("src=\"/assets/js/share-core-[0-9a-f]{32}\\.js\"").matcher(page.body()).find());
            assertFalse(page.body().contains("_csrf"));
            assertFalse(page.body().toLowerCase().contains("bad credentials"));
            for (HttpResponse<String> answer : List.of(info, page, browser.call("HEAD", "/share"),
                    browser.call("GET", "/share-info", "Accept", "image/png"), browser.call("POST", "/share"),
                    browser.call("DELETE", "/share-info"), browser.call("POST", "/sharing"), browser.get("/sharing"))) {
                assertTrue(answer.headers().allValues("Set-Cookie").isEmpty(), answer.toString());
                assertTrue(answer.headers().firstValue("Cache-Control").orElse("").contains("no-store"), answer.toString());
            }
            assertEquals("no-referrer", page.headers().firstValue("Referrer-Policy").orElse(""));
            assertEquals("DENY", page.headers().firstValue("X-Frame-Options").orElse(""));
            assertTrue(page.headers().firstValue("Permissions-Policy").orElse("").contains("microphone=()"));
            String policy = page.headers().firstValue("Content-Security-Policy").orElse("");
            assertTrue(policy.startsWith("default-src 'self'; connect-src 'self' ws://localhost:" + port() + " wss://localhost:"), policy);
            assertEquals(405, browser.call("POST", "/share").statusCode());
            assertEquals(405, browser.call("POST", "/sharing").statusCode());
            assertEquals(406, browser.call("GET", "/share-info", "Accept", "image/png").statusCode());
            assertEquals(400, browser.get("/sharing").statusCode(), "not an upgrade");
        }
        assertEquals(400, upgrade("GET"), "without a key");
        assertEquals(400, upgrade("GET", "Sec-WebSocket-Key: x"));
        assertEquals(405, upgrade("POST", KEY));

        Visitor host = visitor.connect();
        Visitor guest = member.connect();
        guest.join(host.host()).next("PEER");
        host.next("PEER");
        assertEquals(before, persistent ? sessionRows() : 0);
        assertEquals(200, member.get("/whoami").statusCode());

        for (String path : List.of("/share/", "/share/x", "/share-info/", "/share-info/x", "/sharing/", "/sharing/x", "/share.html",
                "/share-info.json", "/whoami", "/stun-url", "/file-sharing", "/filesharing", "/")) {
            HttpResponse<String> response = visitor.get(path);
            assertEquals(302, response.statusCode(), path);
            assertTrue(response.headers().firstValue("Location").orElse("").endsWith("/login"), path);
        }
        assertTrue(new Browser().get("/login").body().contains("href=\"/share\""));
        assertTrue(visitor.get("/link").body().contains("href=\"/share\""), "what an iPhone can do instead");
        Matcher files = Pattern.compile("(?:src|href)=\"(/assets/[^\"#?]+)").matcher(visitor.get("/share").body());
        int count = 0;
        while (files.find()) {
            HttpResponse<String> file = visitor.get(files.group(1));
            assertEquals(200, file.statusCode(), files.group(1));
            // For good when its name says what is in it, or a month. Never so that a page meets older scripts.
            boolean isNamed = files.group(1).matches(".+-[0-9a-f]{32}\\.(js|css)");
            assertEquals(isNamed, files.group(1).matches(".+\\.(js|css)"), files.group(1));
            assertEquals(isNamed ? "public, max-age=31536000, immutable" : files.group(1).endsWith("webmanifest") ? "no-cache" : "public, max-age=2592000",
                    file.headers().firstValue("Cache-Control").orElse(""), files.group(1));
            assertTrue(file.headers().allValues("Set-Cookie").isEmpty());
            count++;
        }
        assertTrue(count > 8);
        Matcher letters = Pattern.compile("url\\(\"?(?:\\.\\./|/assets/)(fonts/[^\")]+)").matcher(visitor.get("/assets/css/app.css").body());
        int fonts = 0;
        while (letters.find()) {
            HttpResponse<String> font = visitor.get("/assets/" + letters.group(1));
            assertEquals(200, font.statusCode(), letters.group(1));
            assertEquals("font/woff2", font.headers().firstValue("Content-Type").orElse(""), letters.group(1));
            assertEquals("public, max-age=2592000", font.headers().firstValue("Cache-Control").orElse(""), letters.group(1));
            fonts++;
        }
        assertEquals(9, fonts);
        HttpResponse<String> plain = visitor.get("/assets/js/share-core.js");
        assertEquals("no-cache", plain.headers().firstValue("Cache-Control").orElse(""), "the home page names it like this");
        String changed = plain.headers().firstValue("Last-Modified").orElseThrow();
        assertEquals(304, visitor.call("GET", "/assets/js/share-core.js", "If-Modified-Since", changed).statusCode());
        HttpResponse<String> missing = visitor.get("/assets/js/share-core-" + "0".repeat(32) + ".js");
        assertNotEquals(200, missing.statusCode());
        assertTrue(missing.headers().firstValue("Cache-Control").orElse("").contains("no-store"), "nobody keeps that it is not there");
        assertTrue(visitor.client.send(HttpRequest.newBuilder(URI.create(url("/assets/images/logo.png"))).build(),
                HttpResponse.BodyHandlers.ofByteArray()).body().length < 300_000);
    }

    @Test
    void onlyThePageOfThisServerMayConnectWhateverTheOtherSettingSays() throws Exception {
        start("CC_SHARE_ENABLED=true", "CC_ALLOWED_ORIGINS=*");
        assertEquals(101, upgrade("GET", KEY));
        assertEquals(101, upgrade("GET", KEY, "Origin: http://localhost:" + port()));
        assertEquals(101, upgrade("GET", KEY, "Origin: https://localhost:" + port()));
        for (String origin : List.of("http://localhost", "https://evil.example", "null", "http://localhost:" + port() + ".evil.example")) {
            assertEquals(403, upgrade("GET", KEY, "Origin: " + origin), origin);
        }
    }

    @ParameterizedTest
    @ValueSource(booleans = { false, true })
    void twoVisitorsReachEachOtherInBothModes(boolean p2p) throws Exception {
        start("CC_SHARE_ENABLED=true", "CC_SHARE_GUEST_RELAY_MiB=1", "CC_P2P_ENABLED=" + p2p);
        Visitor host = new Browser().connect();
        Visitor guest = new Browser().connect();
        JsonNode room = host.host();
        guest.say("{\"type\":\"JOIN\",\"version\":1,\"code\":\"" + room.get("code").asText() + "\"}");
        assertEquals(1 << 20, guest.next("PEER").get("relayLimitBytes").asLong());
        host.next("PEER");

        // Longer than the buffers of the server, with letters of several bytes across every border.
        String long_ = "a" + "ế🙂".repeat(2_000);
        guest.say("{\"type\":\"SIGNAL\",\"body\":{\"text\":\"" + long_ + "\"}}");
        assertEquals(long_, host.next("SIGNAL").path("body").path("text").asText());

        byte[] record = new byte[300 << 10];
        for (int i = 0; i < record.length; i++) {
            record[i] = (byte) (i * 31);
        }
        host.socket.sendBinary(ByteBuffer.wrap(record), true).join();
        host.socket.sendBinary(ByteBuffer.wrap(record, 0, 100), true).join();
        assertArrayEquals(record, guest.records.poll(10, TimeUnit.SECONDS));
        assertArrayEquals(Arrays.copyOf(record, 100), guest.records.poll(10, TimeUnit.SECONDS));
        guest.socket.sendBinary(ByteBuffer.wrap(record, 0, 70), true).join();
        assertEquals(70, host.records.poll(10, TimeUnit.SECONDS).length);

        guest.socket.sendClose(WebSocket.NORMAL_CLOSURE, "").join();
        host.next("LEFT");
        host.host();

        Visitor big = new Browser().connect();
        big.host();
        big.socket.sendText("a".repeat(70_000), true);
        assertTrue(List.of(1009, -1).contains(big.closed()));
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void aLoginCountsWhileItLastsAndEndsItsSocket(boolean persistent) throws Exception {
        start("CC_SHARE_ENABLED=true", "CC_FILE_RELAY_LIMIT_MiB=7", "CC_SESSION_PERSISTENCE_ENABLED=" + persistent);
        Browser member = new Browser().signIn();
        Visitor host = member.connect();
        Visitor guest = new Browser().connect();
        guest.join(host.host());
        assertEquals(7 << 20, guest.next("PEER").get("relayLimitBytes").asLong());
        assertEquals("{\"count\":0}", new Browser().signIn().get("/connected-devices").body(), "not a device of the clipboard");

        member.signOut();
        assertEquals(1008, host.closed());
        guest.next("AWAY"); // The page connects again by itself, as a guest.
        Visitor again = member.connect();
        Visitor other = new Browser().connect();
        other.join(again.host());
        assertEquals(0, other.next("PEER").get("relayLimitBytes").asLong(), "now a guest like everybody");
        again.say("{\"type\":\"LEAVE\"}");
        other.next("LEFT");

        // A login that was ended from elsewhere still has its cookie.
        Browser ended = new Browser().signIn();
        JsonNode csrf = MAPPER.readTree(member.signIn().get("/csrf-token").body());
        assertEquals(200, member.call("DELETE", "/logout-session", csrf.get("headerName").asText(), csrf.get("token").asText()).statusCode());
        Visitor stale = ended.connect();
        other.join(stale.host());
        assertEquals(0, other.next("PEER").get("relayLimitBytes").asLong());
    }

    @Test
    void aVisitorCannotPretendToComeFromElsewhere() throws Exception {
        start("CC_SHARE_ENABLED=true");
        // The test itself is next door, like a proxy, so only the last address counts.
        List<Socket> open = new ArrayList<>();
        try {
            for (int i = 0; i < 40; i++) {
                assertEquals(0x81, firstByteAfterHost(open, "X-Forwarded-For: 10.9.8." + i + ", 203.0.113.9"));
            }
            assertEquals(429, upgrade("GET", KEY, "X-Forwarded-For: 10.9.8.77, 203.0.113.9"), "refused before it is a WebSocket");
            assertEquals(0x81, firstByteAfterHost(open, "X-Forwarded-For: 203.0.113.10"));
            // The page asks why, with a request of the same address.
            JsonNode why = MAPPER.readTree(new Browser().call("GET", "/share-info", "X-Forwarded-For", "10.1.1.1, 203.0.113.9").body());
            assertEquals("crowded", why.get("refuses").asText());
            assertEquals(1, why.get("minutes").asInt());
            assertFalse(MAPPER.readTree(new Browser().get("/share-info").body()).has("refuses"));
        } finally {
            for (Socket socket : open) {
                socket.close();
            }
        }
    }

    /** 0x81 is a text, here the ROOM, and 0x88 the end of the connection. */
    private int firstByteAfterHost(List<Socket> open, String header) throws Exception {
        Socket socket = new Socket("localhost", port());
        open.add(socket);
        socket.setSoTimeout(10_000);
        socket.getOutputStream().write(("GET /sharing HTTP/1.1\r\nHost: localhost:" + port() + "\r\nConnection: Upgrade\r\n"
                + "Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\n" + KEY + "\r\n" + header + "\r\n\r\n")
                .getBytes(StandardCharsets.US_ASCII));
        for (int ends = 0; ends < 4;) {
            int next = socket.getInputStream().read();
            assertNotEquals(-1, next);
            ends = next == '\r' || next == '\n' ? ends + 1 : 0;
        }
        byte[] text = HOST.getBytes(StandardCharsets.US_ASCII);
        ByteBuffer frame = ByteBuffer.allocate(6 + text.length).put((byte) 0x81).put((byte) (0x80 | text.length)).putInt(0).put(text);
        socket.getOutputStream().write(frame.array());
        return socket.getInputStream().read();
    }

    @Test
    void theHostGetsItsCodeBackOnAnotherLine() throws Exception {
        start("CC_SHARE_ENABLED=true");
        Visitor host = new Browser().connect();
        JsonNode room = host.host();
        host.socket.abort();
        Thread.sleep(500);
        Visitor guest = new Browser().connect().join(room);
        guest.next("AWAY");
        Visitor again = new Browser().connect()
                .say("{\"type\":\"HOST\",\"version\":1,\"resume\":\"" + room.get("resume").asText() + "\"}");
        assertEquals(room.get("id"), again.next("ROOM").get("id"));
        again.next("PEER");
        guest.next("PEER");
    }

    @Test
    void whoeverReadsSlowlySlowsTheSenderDownAndStillGetsEverything() throws Exception {
        start("CC_SHARE_ENABLED=true", "CC_SHARE_GUEST_RELAY_MiB=-1", "CC_FILE_RELAY_DAILY_MiB=-1");
        List<Visitor> visitors = new ArrayList<>();
        for (int i = 0; i < 2; i++) {
            Visitor host = new Browser().connect();
            Visitor guest = new Browser().connect().join(host.host());
            host.next("PEER");
            guest.next("PEER");
            visitors.addAll(List.of(host, guest));
        }
        Visitor sender = visitors.get(0);
        Visitor slow = visitors.get(1);
        slow.reads = false;
        int sent = 0;
        CompletableFuture<WebSocket> last;
        // Far more than the 8 MiB for which a slow visitor would once have been thrown out.
        do {
            last = sender.socket.sendBinary(ByteBuffer.allocate(300 << 10).putInt(0, sent++), true);
            try {
                last.get(2, TimeUnit.SECONDS);
            } catch (java.util.concurrent.TimeoutException e) {
                // Now it has to wait.
            }
        } while (last.isDone() && sent < 1_000);
        assertTrue(sent > 10 && sent < 1_000, "sent " + sent);

        visitors.get(2).socket.sendBinary(ByteBuffer.allocate(100), true).join();
        assertNotNull(visitors.get(3).records.poll(5, TimeUnit.SECONDS), "others go on");
        slow.reads = true;
        slow.socket.request(1);
        last.get(20, TimeUnit.SECONDS);
        for (int i = 0; i < sent; i++) {
            byte[] record = slow.records.poll(20, TimeUnit.SECONDS);
            assertNotNull(record, "record " + i + " of " + sent);
            assertEquals(i, ByteBuffer.wrap(record).getInt());
        }
        assertFalse(sender.closed.isDone() || slow.closed.isDone());
    }

    @Test
    void whatWasPassedOnOutlastsARestartAndTheAdministratorSeesIt() throws Exception {
        String[] settings = { "CC_SHARE_ENABLED=true", "CC_FILE_RELAY_DAILY_MiB=1", "CC_RELAY_MONTHLY_GiB=3" };
        start(settings);
        Visitor host = new Browser().signIn().connect();
        Visitor guest = new Browser().connect().join(host.host());
        guest.next("PEER");
        guest.say("{\"type\":\"SIGNAL\",\"body\":1}");
        guest.socket.sendBinary(ByteBuffer.allocate(300 << 10), true).join();
        assertNotNull(host.next("PEER"));
        assertNotNull(host.next("SIGNAL"));
        assertNotNull(host.records.poll(10, TimeUnit.SECONDS));
        server.close();

        startAgain(settings);
        assertEquals("Forbidden", new Browser().signIn().get("/admin/relay-usage").body());
        JsonNode usage = MAPPER.readTree(new Browser().signIn("admin").get("/admin/relay-usage").body());
        // And a little for what the two said to find each other.
        assertEquals(2 * (300 << 10), usage.get("usedBytes").asLong(), 5_000);
        assertTrue(usage.get("usedBytes").asLong() > 2 * (300 << 10));
        assertEquals(3L << 30, usage.get("limitBytes").asLong());
        assertTrue(usage.get("month").asText().matches("\\d{4}-\\d{2}"));
        host = new Browser().signIn().connect();
        guest = new Browser().connect().join(host.host());
        // The rest of the day: 1 MiB less 600 KiB, by two, less what surrounds the files.
        assertEquals(151_000, guest.next("PEER").get("relayLimitBytes").asLong());
    }

    @Test
    void nothingAboutVisitorsIsLogged() throws Exception {
        start("CC_SHARE_ENABLED=true", "CC_SHARE_GUEST_RELAY_MiB=1");
        Logger root = (Logger) LoggerFactory.getLogger(Logger.ROOT_LOGGER_NAME);
        Logger own = (Logger) LoggerFactory.getLogger("com.acme.clipcascade");
        Level level = own.getLevel();
        ListAppender<ILoggingEvent> log = new ListAppender<>();
        log.start();
        root.addAppender(log);
        own.setLevel(Level.TRACE);
        List<String> secrets = new ArrayList<>(List.of("SECRET-MARKER", "127.0.0.1", "0:0:0:0:0:0:0:1"));
        try {
            Visitor host = new Browser().connect();
            Visitor guest = new Browser().connect();
            JsonNode room = host.host();
            secrets.addAll(List.of(room.get("code").asText(), room.get("id").asText(), room.get("resume").asText()));
            guest.join(room).next("PEER");
            host.next("PEER");
            guest.say("{\"type\":\"SIGNAL\",\"body\":\"SECRET-MARKER\"}");
            host.next("SIGNAL");
            host.socket.sendBinary(ByteBuffer.wrap("SECRET-MARKER".getBytes(StandardCharsets.US_ASCII)), true).join();
            assertNotNull(guest.records.poll(10, TimeUnit.SECONDS));
            guest.say("{\"SECRET-MARKER").say("{\"type\":\"SECRET-MARKER\"}").say("{\"type\":\"JOIN\",\"code\":\"SECRET-MARKER\"}");
            Visitor wrong = new Browser().connect();
            wrong.say("{\"type\":\"JOIN\",\"version\":1,\"code\":\"SECRET-MARKER\"}").next("NO_ROOM");
            wrong.say("{\"type\":\"HOST\",\"version\":\"SECRET-MARKER\"}");
            assertEquals(1008, wrong.closed());
            assertEquals(400, upgrade("GET", "Upgrade: SECRET-MARKER"));
            assertEquals(400, upgrade("GET", "Sec-WebSocket-Key: SECRET-MARKER"));
            assertEquals(403, upgrade("GET", KEY, "Origin: https://SECRET-MARKER.example"));
            guest.socket.abort();
            host.next("LEFT");
            server.getBean(com.acme.clipcascade.config.ShareWebSocketHandler.class).logCounts();
        } finally {
            root.detachAppender(log);
            own.setLevel(level);
        }
        boolean counted = false;
        for (ILoggingEvent event : List.copyOf(log.list)) {
            String message = event.getFormattedMessage();
            for (String secret : secrets) {
                assertFalse(message.contains(secret), message);
            }
            assertFalse(event.getLevel().isGreaterOrEqual(Level.WARN)
                    && event.getLoggerName().matches("(com\\.acme|org\\.apache|org\\.springframework\\.web).*"), message);
            counted |= message.startsWith("Share page in the last 10 minutes: 1 codes, 1 pairs");
        }
        assertTrue(counted);
    }
}
