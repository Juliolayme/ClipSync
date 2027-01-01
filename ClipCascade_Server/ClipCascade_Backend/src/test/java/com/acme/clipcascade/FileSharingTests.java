package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.net.CookieManager;
import java.net.CookiePolicy;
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
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.StreamSupport;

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
import com.acme.clipcascade.service.LiveWebSocketService;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;

/** GET /file-sharing and the /filesharing WebSocket on a running server, see docs/v1/FILE_SHARE.md. */
class FileSharingTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final String HELD = "\"held\":{\"accountBytes\":2147483648,\"linkBytes\":1610612736,\"inboxBytes\":1610612736,"
            + "\"hours\":24,\"links\":false}";
    private static final int LARGEST_RECORD = 262144 + 17;
    // The connection can break before the client reads why.
    private static final Set<Integer> TOO_LONG = Set.of(1009, -1);

    private ConfigurableApplicationContext server;

    @AfterEach
    void stop() {
        if (server != null) {
            server.close();
        }
    }

    private void start(String... settings) {
        List<String> args = new ArrayList<>(List.of(
                "--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD,
                "--CC_SERVER_DB_URL=jdbc:h2:mem:files" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL"));
        Arrays.stream(settings).map(setting -> "--" + setting).forEach(args::add);
        server = new SpringApplication(ClipCascadeApplication.class).run(args.toArray(String[]::new));
        for (String username : List.of("lan", "minh")) {
            assertNotNull(server.getBean(FacadeUserService.class)
                    .registerUser(new Users(username, hash(PASSWORD), RoleConstants.USER)));
        }
    }

    private String url(String path) {
        return "http://localhost:" + server.getEnvironment().getProperty("local.server.port") + path;
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    /** One app with its own cookies. */
    private class App {
        private final HttpClient client = HttpClient.newBuilder()
                .cookieHandler(new CookieManager(null, CookiePolicy.ACCEPT_ALL))
                .followRedirects(HttpClient.Redirect.NEVER).build();

        HttpResponse<String> get(String path) throws Exception {
            return client.send(HttpRequest.newBuilder(URI.create(url(path))).build(), HttpResponse.BodyHandlers.ofString());
        }

        App signIn(String username) throws Exception {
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

        int send(String method, String path, Map<String, String> body) throws Exception {
            JsonNode csrf = MAPPER.readTree(get("/csrf-token").body());
            return client.send(HttpRequest.newBuilder(URI.create(url(path)))
                    .header("Content-Type", "application/json")
                    .header(csrf.get("headerName").asText(), csrf.get("token").asText())
                    .method(method, HttpRequest.BodyPublishers.ofString(MAPPER.writeValueAsString(body)))
                    .build(), HttpResponse.BodyHandlers.ofString()).statusCode();
        }

        Socket open(String path) {
            Socket socket = new Socket();
            socket.socket = client.newWebSocketBuilder()
                    .buildAsync(URI.create(url(path).replace("http", "ws")), socket).join();
            return socket;
        }

        /** Connects as a device that can send and receive files. */
        Socket device(String name) throws Exception {
            Socket socket = open("/filesharing");
            socket.text(hello(name));
            socket.id = socket.next("WELCOME").get("id").asText();
            assertEquals(socket.id, UUID.fromString(socket.id).toString());
            return socket;
        }

        /** Asks until the server has noticed what just happened. */
        void sees(int devices) throws Exception {
            String body = null;
            for (int i = 0; i < 50; i++) {
                body = get("/connected-devices").body();
                if (body.equals("{\"count\":" + devices + "}")) {
                    return;
                }
                Thread.sleep(100);
            }
            fail("expected " + devices + ", got " + body);
        }
    }

    private static class Socket implements WebSocket.Listener {
        private final BlockingQueue<String> texts = new LinkedBlockingQueue<>();
        private final BlockingQueue<byte[]> records = new LinkedBlockingQueue<>();
        private final CompletableFuture<Integer> closed = new CompletableFuture<>();
        private final StringBuilder text = new StringBuilder();
        private final ByteBuffer binary = ByteBuffer.allocate(300 << 10);
        private volatile boolean reads = true;
        private WebSocket socket;
        private String id;

        void text(String text) {
            socket.sendText(text, true).join();
        }

        void message(String to, String body) {
            text("{\"type\":\"MESSAGE\",\"to\":\"" + to + "\",\"from\":\"" + UUID.randomUUID() + "\",\"body\":" + body + "}");
        }

        void record(String to, UUID transfer, byte[] record) {
            socket.sendBinary(frame(UUID.fromString(to), transfer, record), true).join();
        }

        void tooLong(int characters) throws Exception {
            socket.sendText("a".repeat(characters), true);
            assertTrue(TOO_LONG.contains(closed()));
        }

        /** The next frame of a type. Others that come first are skipped. */
        JsonNode next(String type) throws Exception {
            for (String text; (text = texts.poll(10, TimeUnit.SECONDS)) != null;) {
                JsonNode frame = MAPPER.readTree(text);
                if (type.equals(frame.path("type").asText())) {
                    return frame;
                }
            }
            return fail("no " + type);
        }

        /** Waits for the list that has exactly these devices. */
        JsonNode devices(Socket... expected) throws Exception {
            Set<String> ids = Arrays.stream(expected).map(device -> device.id).collect(Collectors.toSet());
            while (true) {
                JsonNode devices = next("DEVICES").get("devices");
                if (ids.equals(StreamSupport.stream(devices.spliterator(), false)
                        .map(device -> device.get("id").asText()).collect(Collectors.toSet()))) {
                    return devices;
                }
            }
        }

        int closed() throws Exception {
            return closed.get(20, TimeUnit.SECONDS);
        }

        private void more(WebSocket socket) {
            if (reads) {
                socket.request(1);
            }
        }

        @Override
        public CompletionStage<?> onText(WebSocket socket, CharSequence data, boolean last) {
            text.append(data);
            if (last) {
                texts.add(text.toString());
                text.setLength(0);
            }
            more(socket);
            return null;
        }

        @Override
        public CompletionStage<?> onBinary(WebSocket socket, ByteBuffer data, boolean last) {
            binary.put(data);
            if (last) {
                records.add(Arrays.copyOf(binary.array(), binary.position()));
                binary.clear();
            }
            more(socket);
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

    private static String hello(String name) {
        return "{\"type\":\"HELLO\",\"version\":1,\"name\":\"" + name + "\",\"kind\":\"windows\"}";
    }

    private static ByteBuffer frame(UUID device, UUID transfer, byte[] record) {
        return ByteBuffer.allocate(32 + record.length)
                .putLong(device.getMostSignificantBits()).putLong(device.getLeastSignificantBits())
                .putLong(transfer.getMostSignificantBits()).putLong(transfer.getLeastSignificantBits())
                .put(record).flip();
    }

    @ParameterizedTest
    @ValueSource(booleans = { false, true })
    void devicesOfOneUserFindAndReachEachOtherInBothModes(boolean p2p) throws Exception {
        start("CC_P2P_ENABLED=" + p2p);
        App stranger = new App();
        HttpResponse<String> refused = stranger.get("/file-sharing");
        assertEquals(302, refused.statusCode());
        assertTrue(refused.headers().firstValue("Location").orElse("").contains("/login"));
        assertThrows(CompletionException.class, () -> stranger.open("/filesharing"));

        App browser = new App().signIn("lan");
        assertEquals("{\"version\":1,\"relayLimitBytes\":104857600," + HELD + "}", browser.get("/file-sharing").body());

        Socket laptop = new App().signIn("lan").device("  Máy\\n của Lan " + "x".repeat(80));
        Socket phone = new App().signIn("lan").device("\\u0007 ");
        Socket tablet = new App().signIn("minh").device("tablet");

        JsonNode devices = laptop.devices(laptop, phone);
        for (JsonNode device : devices) {
            boolean own = device.get("id").asText().equals(laptop.id);
            assertEquals(own ? ("Máy của Lan " + "x".repeat(80)).substring(0, 64) : "windows", device.get("name").asText());
            assertEquals("windows", device.get("kind").asText());
        }
        tablet.devices(tablet);

        // The largest text also shows that the limit of 8 KiB that P2P mode would have does not apply.
        String body = "{\"sealed\":\"" + "A".repeat(65_000) + "\"}";
        laptop.message(phone.id, body);
        JsonNode message = phone.next("MESSAGE");
        assertEquals(laptop.id, message.get("from").asText(), "whatever the sender wrote there");
        assertEquals(MAPPER.readTree(body), message.get("body"));

        UUID transfer = UUID.randomUUID();
        byte[] record = new byte[LARGEST_RECORD];
        Arrays.fill(record, (byte) 7);
        laptop.record(phone.id, transfer, record);
        laptop.record(phone.id, transfer, new byte[] { 1, 2, 3 });
        assertArrayEquals(frame(UUID.fromString(laptop.id), transfer, record).array(), phone.records.poll(10, TimeUnit.SECONDS));
        assertArrayEquals(frame(UUID.fromString(laptop.id), transfer, new byte[] { 1, 2, 3 }).array(),
                phone.records.poll(10, TimeUnit.SECONDS));

        // Nobody else's device can be reached, or even told apart from one that does not exist.
        tablet.message(phone.id, "\"hi\"");
        assertEquals(phone.id, tablet.next("GONE").get("id").asText());
        tablet.record(phone.id, transfer, record);
        assertEquals(phone.id, tablet.next("GONE").get("id").asText());
        assertTrue(tablet.records.isEmpty());
        assertNull(phone.records.poll(300, TimeUnit.MILLISECONDS));
        assertTrue(phone.texts.isEmpty());

        // These sockets are not devices of the clipboard.
        browser.sees(0);
        assertEquals("{}", new App().signIn("admin").get("/admin/online-users").body());

        phone.socket.sendClose(WebSocket.NORMAL_CLOSURE, "").join();
        laptop.devices(laptop);
        laptop.message(phone.id, "1");
        assertEquals(phone.id, laptop.next("GONE").get("id").asText());
    }

    @Test
    void appsHearWhatTheOthersCanDo() throws Exception {
        start();
        Socket old = new App().signIn("lan").open("/filesharing");
        old.text(hello("old"));
        old.id = old.next("WELCOME").get("id").asText();
        Socket able = new App().signIn("lan").open("/filesharing");
        able.text(hello("new").replace("}", ",\"features\":\"resume folders\"}"));
        able.id = able.next("WELCOME").get("id").asText();
        Socket odd = new App().signIn("lan").open("/filesharing");
        odd.text(hello("odd").replace("}", ",\"features\":\"<b>Resume</b>\"}"));
        odd.id = odd.next("WELCOME").get("id").asText();

        for (JsonNode device : old.devices(old, able, odd)) {
            boolean named = device.get("id").asText().equals(able.id);
            assertEquals(named ? "resume folders" : "", device.path("features").asText());
            assertEquals(named, device.has("features"));
        }
    }

    @Test
    void clipboardAndFileConnectionsHaveTheirOwnLimits() throws Exception {
        start("CC_P2P_ENABLED=true", "CC_MAX_WS_CONNECTIONS_PER_USER=1");
        App laptop = new App().signIn("lan");
        Socket signaling = laptop.open("/p2psignaling");
        signaling.next("ASSIGNED_ID");
        Socket files = laptop.device("laptop");

        assertEquals(1008, laptop.open("/filesharing").closed());
        assertEquals(1008, laptop.open("/p2psignaling").closed());
        assertFalse(signaling.closed.isDone());
        files.message(files.id, "1");
        files.next("MESSAGE");

        new App().signIn("lan").sees(1);
        assertEquals("{\"lan\":1}", new App().signIn("admin").get("/admin/online-users").body());
    }

    @Test
    void aTransferOverTheRelayLimitIsRefusedOnce() throws Exception {
        start("CC_FILE_RELAY_LIMIT_MiB=1");
        App app = new App().signIn("lan");
        assertEquals("{\"version\":1,\"relayLimitBytes\":1048576," + HELD + "}", app.get("/file-sharing").body());
        Socket laptop = app.device("laptop");
        Socket phone = new App().signIn("lan").device("phone");
        UUID transfer = UUID.randomUUID();

        // Exactly 1 MiB of file, with the records around it.
        laptop.record(phone.id, transfer, new byte[30]);
        for (int i = 0; i < 4; i++) {
            laptop.record(phone.id, transfer, new byte[LARGEST_RECORD]);
        }
        laptop.record(phone.id, transfer, new byte[49]);
        for (int i = 0; i < 6; i++) {
            assertNotNull(phone.records.poll(10, TimeUnit.SECONDS));
        }

        laptop.record(phone.id, transfer, new byte[LARGEST_RECORD]);
        JsonNode refused = laptop.next("RELAY_REFUSED");
        assertEquals(transfer.toString(), refused.get("transfer").asText());
        assertEquals(1048576, refused.get("limitBytes").asLong());
        laptop.record(phone.id, transfer, new byte[20]);

        UUID next = UUID.randomUUID();
        laptop.record(phone.id, next, new byte[20]);
        assertArrayEquals(frame(UUID.fromString(laptop.id), next, new byte[20]).array(),
                phone.records.poll(10, TimeUnit.SECONDS), "nothing more of the refused one, but the next one");
        laptop.message(laptop.id, "1");
        assertEquals("MESSAGE", MAPPER.readTree(laptop.texts.poll(10, TimeUnit.SECONDS)).get("type").asText(),
                "refused only once");
    }

    @Test
    void whatAnAccountMayPassOnInADayIsUsedUpByAllItsTransfers() throws Exception {
        start("CC_FILE_RELAY_DAILY_MiB=1");
        Socket laptop = new App().signIn("lan").device("laptop");
        Socket phone = new App().signIn("lan").device("phone");
        laptop.record(phone.id, UUID.randomUUID(), new byte[LARGEST_RECORD]);
        assertNotNull(phone.records.poll(10, TimeUnit.SECONDS));
        // Everything counts twice, as received and as sent.
        for (Socket sender : List.of(laptop, phone)) {
            sender.record(sender == laptop ? phone.id : laptop.id, UUID.randomUUID(), new byte[LARGEST_RECORD]);
            assertEquals("day", sender.next("RELAY_REFUSED").get("usedUp").asText());
        }
        Socket tablet = new App().signIn("minh").device("tablet");
        tablet.record(tablet.id, UUID.randomUUID(), new byte[LARGEST_RECORD]);
        assertNotNull(tablet.records.poll(10, TimeUnit.SECONDS), "somebody else");
    }

    @Test
    void badInputEndsAtMostItsOwnConnectionAndLeavesNothingInTheLog() throws Exception {
        start();
        Logger root = (Logger) LoggerFactory.getLogger(org.slf4j.Logger.ROOT_LOGGER_NAME);
        Logger own = (Logger) LoggerFactory.getLogger("com.acme.clipcascade");
        Level level = own.getLevel();
        ListAppender<ILoggingEvent> log = new ListAppender<>();
        log.start();
        root.addAppender(log);
        own.setLevel(Level.DEBUG);
        try {
            App app = new App().signIn("lan");
            Socket silent = app.open("/filesharing");
            Socket phone = new App().signIn("lan").device("SECRET-MARKER phone");
            Socket laptop = app.device("SECRET-MARKER laptop");

            for (String first : List.of("SECRET-MARKER", "[]", "{\"type\":\"MESSAGE\",\"to\":\"" + phone.id + "\",\"body\":1}",
                    "{\"type\":\"HELLO\",\"version\":2,\"name\":\"a\",\"kind\":\"windows\"}",
                    "{\"type\":\"HELLO\",\"version\":1,\"name\":\"a\",\"kind\":\"SECRET-MARKER\"}")) {
                Socket socket = app.open("/filesharing");
                socket.text(first);
                assertEquals(1008, socket.closed(), first);
            }
            Socket early = app.open("/filesharing");
            early.record(phone.id, UUID.randomUUID(), new byte[20]);
            assertEquals(1008, early.closed());

            for (String nonsense : List.of("", "null", "7", "{\"SECRET-MARKER", "[".repeat(50_000),
                    "{\"type\":\"SECRET-MARKER\"}", "{\"type\":\"MESSAGE\"}", hello("SECRET-MARKER again"),
                    "{\"type\":\"MESSAGE\",\"to\":{},\"body\":1}", "{\"type\":\"MESSAGE\",\"to\":\"" + phone.id + "\"}",
                    "{\"type\":\"MESSAGE\",\"to\":\"" + phone.id + "\",\"body\":" + "9".repeat(5_000) + "}")) {
                laptop.text(nonsense);
            }
            laptop.socket.sendBinary(ByteBuffer.allocate(32), true).join();
            laptop.socket.sendBinary(ByteBuffer.allocate(3), true).join();
            laptop.message("SECRET-MARKER", "1");
            assertEquals("SECRET-MARKER", laptop.next("GONE").get("id").asText());
            laptop.message(phone.id, "\"half a pair \\ud83d\"");
            assertEquals("half a pair \ud83d", phone.next("MESSAGE").get("body").asText(), "the first to arrive");

            // Too many bytes, although not too many characters.
            Socket big = app.device("big");
            big.message(phone.id, "\"" + "ế".repeat(30_000) + "\"");
            assertEquals(1009, big.closed());
            big = app.device("big");
            big.tooLong(70_000);
            big = app.device("big");
            big.socket.sendBinary(ByteBuffer.allocate((300 << 10) + 1), true);
            assertTrue(TOO_LONG.contains(big.closed()));

            assertEquals(1008, silent.closed(), "no HELLO within 10 seconds");
            phone.devices(phone, laptop);
            laptop.message(phone.id, "\"still here\"");
            assertEquals("still here", phone.next("MESSAGE").get("body").asText());
            assertTrue(phone.records.isEmpty());
        } finally {
            root.detachAppender(log);
            own.setLevel(level);
        }
        for (ILoggingEvent event : List.copyOf(log.list)) {
            assertFalse(event.getFormattedMessage().contains("SECRET-MARKER"), event.getFormattedMessage());
            assertFalse(event.getLevel().isGreaterOrEqual(Level.WARN)
                    && event.getLoggerName().matches("(com\\.acme|org\\.apache|org\\.springframework\\.web).*"),
                    event.getFormattedMessage());
        }
    }

    @Test
    void aDeviceThatDoesNotReadIsDroppedWhileOthersCarryOn() throws Exception {
        start("CC_FILE_RELAY_LIMIT_MiB=-1");
        assertEquals("{\"version\":1,\"relayLimitBytes\":-1," + HELD + "}", new App().signIn("lan").get("/file-sharing").body());
        Socket laptop = new App().signIn("lan").device("laptop");
        Socket phone = new App().signIn("lan").device("phone");
        Socket slow = new App().signIn("lan").device("slow");
        Socket tablet = new App().signIn("minh").device("tablet");
        laptop.devices(laptop, phone, slow);
        slow.reads = false;

        UUID transfer = UUID.randomUUID();
        int sent = 0;
        // More than its buffer and what the operating system takes on top.
        while (sent < 400 && laptop.texts.isEmpty()) {
            laptop.record(slow.id, transfer, new byte[LARGEST_RECORD]);
            laptop.record(phone.id, transfer, new byte[LARGEST_RECORD]);
            assertNotNull(phone.records.poll(5, TimeUnit.SECONDS));
            sent++;
            if (sent % 20 == 0) {
                tablet.message(tablet.id, "1");
                tablet.next("MESSAGE");
            }
        }
        laptop.devices(laptop, phone);
        assertTrue(sent > 30, "not before 8 MiB wait, but after " + sent + " records");
        slow.socket.abort();
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void theSocketEndsWithItsLogin(boolean persistent) throws Exception {
        start("CC_SESSION_PERSISTENCE_ENABLED=" + persistent);
        App admin = new App().signIn("admin");
        Socket tablet = new App().signIn("minh").device("tablet");
        Socket phone = new App().signIn("lan").device("phone");

        App laptop = new App().signIn("lan");
        Socket socket = laptop.device("laptop");
        phone.devices(phone, socket);
        assertEquals(302, laptop.send("POST", "/logout", Map.of()));
        assertEquals(1008, socket.closed());
        phone.devices(phone);

        if (persistent) {
            socket = new App().signIn("lan").device("laptop");
            JdbcTemplate database = server.getBean(JdbcTemplate.class);
            String newest = database.queryForObject("SELECT SESSION_ID FROM SPRING_SESSION WHERE PRINCIPAL_NAME = 'lan' "
                    + "ORDER BY CREATION_TIME DESC FETCH FIRST 1 ROW ONLY", String.class);
            assertEquals(1, database.update("UPDATE SPRING_SESSION SET EXPIRY_TIME = 1 WHERE SESSION_ID = ?", newest));
            server.getBean(LiveWebSocketService.class).disconnectExpiredLogins();
            assertEquals(1008, socket.closed());
            assertFalse(phone.closed.isDone());
        }

        assertEquals(200, new App().signIn("lan").send("PUT", "/update-password",
                Map.of("currentPassword", hash(PASSWORD), "newPassword", hash("Another-Pass-2027"))));
        assertEquals(1008, phone.closed());

        assertFalse(tablet.closed.isDone(), "nobody else is cut off");
        assertEquals(200, admin.send("DELETE", "/admin/delete-user", Map.of("username", "minh")));
        assertEquals(1008, tablet.closed());
    }

    @Test
    void clipboardConnectionsStillTakeMessagesUpToTheirOwnLimit() throws Exception {
        start();
        Socket clipboard = new App().signIn("lan").open("/clipsocket");
        clipboard.text("CONNECT\naccept-version:1.2\nheart-beat:0,0\n\n\0");
        assertTrue(clipboard.texts.poll(10, TimeUnit.SECONDS).startsWith("CONNECTED"));
        clipboard.text("SUBSCRIBE\nid:0\ndestination:/user/queue/cliptext\nack:auto\n\n\0");
        String payload = "x".repeat(1_000_000);
        clipboard.text("SEND\ndestination:/app/cliptext\ncontent-type:application/json\n\n{\"payload\":\"" + payload
                + "\",\"type\":\"text\"}\0");
        String message = clipboard.texts.poll(10, TimeUnit.SECONDS);
        assertNotNull(message);
        assertTrue(message.startsWith("MESSAGE") && message.contains(payload));
        clipboard.tooLong(2_100_000);
    }
}
