package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.HttpCookie;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.WebSocket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Base64;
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
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.SignedInDevices;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/** GET and DELETE /my-devices on a running server, with sessions in the database and in memory. */
class SignedInDevicesTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final String CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            + "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
    private static final String DESKTOP = "python-requests/2.32.3";
    private static final String PHONE = "okhttp/4.9.2";
    private static final ObjectMapper MAPPER = new ObjectMapper();

    @TempDir
    Path folder;

    private ConfigurableApplicationContext server;

    @AfterEach
    void stop() {
        if (server != null) {
            server.close();
            server = null;
        }
    }

    /** Again on the same database when there is one already. */
    private void start(boolean persistent) {
        stop();
        server = new SpringApplication(ClipCascadeApplication.class).run(
                "--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD,
                "--CC_SHARE_ENABLED=true",
                "--CC_SESSION_PERSISTENCE_ENABLED=" + persistent,
                "--CC_SERVER_DB_URL=jdbc:h2:file:" + folder.resolve("devices").toAbsolutePath()
                        + ";CIPHER=AES;MODE=PostgreSQL");
        for (String username : List.of("lan", "minh")) {
            server.getBean(FacadeUserService.class).registerUser(new Users(username, hash(PASSWORD), RoleConstants.USER));
        }
    }

    private String url(String path) {
        return "http://localhost:" + server.getEnvironment().getProperty("local.server.port") + path;
    }

    private JdbcTemplate database() {
        return server.getBean(JdbcTemplate.class);
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    private static String secret() {
        byte[] bytes = new byte[32];
        new SecureRandom().nextBytes(bytes);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    /** One browser or app with its own cookies. */
    private class Device {
        private final String userAgent;
        private final CookieManager cookies = new CookieManager(null, CookiePolicy.ACCEPT_ALL);
        private final HttpClient client = HttpClient.newBuilder().cookieHandler(cookies)
                .version(HttpClient.Version.HTTP_1_1).followRedirects(HttpClient.Redirect.NEVER).build();

        Device(String userAgent) {
            this.userAgent = userAgent;
        }

        HttpResponse<String> call(String method, String path, String body, String... headers) throws Exception {
            HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(url(path))).header("User-Agent", userAgent)
                    .method(method, body == null ? HttpRequest.BodyPublishers.noBody() : HttpRequest.BodyPublishers.ofString(body));
            if (headers.length > 0) {
                request.headers(headers);
            }
            return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
        }

        HttpResponse<String> get(String path) throws Exception {
            return call("GET", path, null);
        }

        Device signIn(String username) throws Exception {
            Matcher csrf = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"").matcher(get("/login").body());
            assertTrue(csrf.find());
            call("POST", "/login", "username=" + username + "&password=" + hash(PASSWORD)
                    + "&_csrf=" + URLEncoder.encode(csrf.group(1), StandardCharsets.UTF_8),
                    "Content-Type", "application/x-www-form-urlencoded");
            assertTrue(signedIn());
            return this;
        }

        boolean signedIn() throws Exception {
            return get("/whoami").statusCode() == 200;
        }

        HttpResponse<String> send(String method, String path, Object body) throws Exception {
            JsonNode csrf = MAPPER.readTree(get("/csrf-token").body());
            return call(method, path, body == null ? null : MAPPER.writeValueAsString(body), "Content-Type",
                    "application/json", csrf.get("headerName").asText(), csrf.get("token").asText());
        }

        HttpResponse<String> tell(String path, Object body) throws Exception {
            return call("POST", path, MAPPER.writeValueAsString(body), "Content-Type", "application/json",
                    "X-ClipCascade-Link", "1");
        }

        String session() {
            return cookies.getCookieStore().getCookies().stream().filter(cookie -> cookie.getName().equals("JSESSIONID"))
                    .map(HttpCookie::getValue).findFirst().orElseThrow();
        }

        String id() {
            return SignedInDevices.idOf(session());
        }

        List<JsonNode> list() throws Exception {
            HttpResponse<String> answer = get("/my-devices");
            assertEquals(200, answer.statusCode());
            List<JsonNode> devices = new ArrayList<>();
            MAPPER.readTree(answer.body()).get("devices").forEach(devices::add);
            return devices;
        }

        JsonNode sees(Device other) throws Exception {
            return list().stream().filter(row -> row.get("id").asText().equals(other.id())).findFirst().orElse(null);
        }

        Socket open(String path) {
            Socket socket = new Socket();
            socket.socket = client.newWebSocketBuilder()
                    .buildAsync(URI.create(url(path).replace("http", "ws")), socket).join();
            return socket;
        }

        Socket files(String name, String kind) throws Exception {
            Socket socket = open("/filesharing").say("{\"type\":\"HELLO\",\"version\":1,\"name\":\"" + name
                    + "\",\"kind\":\"" + kind + "\"}");
            socket.id = socket.next("WELCOME").get("id").asText();
            return socket;
        }

        Socket clipboard() {
            return open("/clipsocket").say("CONNECT\naccept-version:1.2\nheart-beat:0,0\n\n\0");
        }
    }

    private static class Socket implements WebSocket.Listener {
        private final BlockingQueue<String> texts = new LinkedBlockingQueue<>();
        private final BlockingQueue<Integer> records = new LinkedBlockingQueue<>();
        private final CompletableFuture<Integer> closed = new CompletableFuture<>();
        private final StringBuilder text = new StringBuilder();
        private WebSocket socket;
        private String id;

        Socket say(String text) {
            socket.sendText(text, true).join();
            return this;
        }

        /** Others that come first are skipped. */
        JsonNode next(String type) throws Exception {
            for (String text; (text = texts.poll(10, TimeUnit.SECONDS)) != null;) {
                JsonNode frame = MAPPER.readTree(text);
                if (type.equals(frame.path("type").asText())) {
                    return frame;
                }
            }
            return fail("no " + type);
        }

        void cut() throws Exception {
            assertEquals(1008, closed.get(10, TimeUnit.SECONDS));
        }

        @Override
        public CompletionStage<?> onText(WebSocket webSocket, CharSequence data, boolean last) {
            text.append(data);
            if (last) {
                texts.add(text.toString());
                text.setLength(0);
            }
            webSocket.request(1);
            return null;
        }

        @Override
        public CompletionStage<?> onBinary(WebSocket webSocket, ByteBuffer data, boolean last) {
            records.add(data.remaining());
            webSocket.request(1);
            return null;
        }

        @Override
        public CompletionStage<?> onClose(WebSocket webSocket, int code, String reason) {
            closed.complete(code);
            return null;
        }

        @Override
        public void onError(WebSocket webSocket, Throwable error) {
            closed.complete(-1);
        }
    }

    /** A phone that is let in with a code. */
    private Device phone(Device computer, String name) throws Exception {
        Device phone = new Device(PHONE);
        String ticket = secret();
        String path = claim(computer, phone, ticket, name);
        assertEquals(200, phone.tell(path + "/finish", Map.of("ticket", ticket)).statusCode());
        assertTrue(phone.signedIn());
        return phone;
    }

    /** Up to the yes on the computer. */
    private String claim(Device computer, Device phone, String ticket, String name) throws Exception {
        String claimKey = secret();
        String verifier = Base64.getUrlEncoder().withoutPadding().encodeToString(
                MessageDigest.getInstance("SHA-256").digest(Base64.getUrlDecoder().decode(claimKey)));
        String path = "/device-links/" + MAPPER.readTree(computer.send("POST", "/device-links",
                Map.of("verifier", verifier, "box", "Qm94".repeat(40))).body()).get("id").asText();
        String number = MAPPER.readTree(phone.tell(path + "/claim", Map.of("claimKey", claimKey, "ticket", ticket,
                "name", name, "kind", "android")).body()).get("number").asText();
        assertEquals(204, computer.send("POST", path + "/approve", Map.of("number", number)).statusCode());
        return path;
    }

    private static void is(JsonNode row, String name, String kind, String system, boolean connected, boolean current) {
        assertNotNull(row);
        assertEquals(List.of(name, kind, system, connected, current), List.of(row.get("name").asText(),
                row.get("kind").asText(), row.get("system").asText(), row.get("connected").asBoolean(),
                row.get("current").asBoolean()));
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void theListNamesOnesOwnDevicesAndGivesNothingAway(boolean persistent) throws Exception {
        start(persistent);
        assertEquals(302, new Device(CHROME).get("/my-devices").statusCode());
        long before = System.currentTimeMillis();
        Device browser = new Device(CHROME).signIn("lan");
        Device computer = new Device(DESKTOP).signIn("lan");
        is(browser.sees(computer), "", "computer", "", false, false);
        Socket files = computer.files("Máy của Lan", "windows");
        Device phone = phone(computer, "RMX3301");
        Device minh = new Device(CHROME).signIn("minh");

        for (int i = 0; i < 50 && browser.sees(computer).get("name").asText().isEmpty(); i++) {
            Thread.sleep(100); // The name is noted just after the WELCOME.
        }
        List<JsonNode> devices = browser.list();
        assertEquals(List.of(browser.id(), computer.id(), phone.id()), devices.stream().map(row -> row.get("id").asText()).toList());
        is(devices.get(0), "Chrome", "browser", "windows", false, true);
        is(devices.get(1), "Máy của Lan", "windows", "", true, false);
        is(devices.get(2), "RMX3301", "android", "", false, false);
        is(phone.list().get(0), "RMX3301", "android", "", false, true);
        for (JsonNode row : devices) {
            assertTrue(row.get("signedInAt").asLong() >= before && row.get("signedInAt").asLong() <= System.currentTimeMillis());
            assertTrue(row.get("lastUsedAt").asLong() >= row.get("signedInAt").asLong() - 1000);
            assertTrue(row.get("id").asText().matches("[A-Za-z0-9_-]{22}"));
            assertEquals(8, row.size(), "nothing that this test does not know of");
        }
        HttpResponse<String> answer = browser.get("/my-devices");
        assertEquals("no-store", answer.headers().firstValue("Cache-Control").orElse(""));
        for (Device one : List.of(browser, computer, phone, minh)) {
            assertFalse(answer.body().contains(one.session()));
            assertFalse(answer.body().contains(Base64.getEncoder().encodeToString(one.session().getBytes(StandardCharsets.UTF_8))));
        }
        assertFalse(answer.body().contains("127.0.0.1") || answer.body().contains("0:0:0"), "no address");

        // When it was last used is also when its connection ended.
        Thread.sleep(1100);
        long lastRequest = browser.sees(computer).get("lastUsedAt").asLong();
        files.socket.sendClose(WebSocket.NORMAL_CLOSURE, "").join();
        for (int i = 0; i < 50 && browser.sees(computer).get("connected").asBoolean(); i++) {
            Thread.sleep(100);
        }
        is(browser.sees(computer), "Máy của Lan", "windows", "", false, false);
        assertTrue(browser.sees(computer).get("lastUsedAt").asLong() > lastRequest + 1000);
        assertEquals(1, minh.list().size());

        if (persistent) {
            start(true);
            is(browser.sees(computer), "Máy của Lan", "windows", "", false, false);
            is(browser.sees(phone), "RMX3301", "android", "", false, false);
        }
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void aDeviceThatIsSignedOutIsCutOffAtOnce(boolean persistent) throws Exception {
        start(persistent);
        Device browser = new Device(CHROME).signIn("lan");
        Device lost = new Device(DESKTOP).signIn("lan");
        Device other = new Device(PHONE).signIn("lan");
        Socket clipboard = lost.clipboard();
        Socket files = lost.files("Cũ", "windows");
        Socket others = other.files("Mới", "android");
        Socket otherClipboard = other.clipboard();
        ByteBuffer record = ByteBuffer.allocate(32 + 100);
        record.putLong(UUID.fromString(files.id).getMostSignificantBits()).putLong(UUID.fromString(files.id).getLeastSignificantBits());
        others.socket.sendBinary(record.rewind(), true).join(); // A file that goes through the server.
        assertNotNull(files.records.poll(10, TimeUnit.SECONDS));

        // Its place in Share, once with a line and once without.
        Socket host = lost.open("/sharing");
        Socket partner = new Device(CHROME).open("/sharing");
        String place = pair(host, partner);
        Socket away = lost.open("/sharing");
        Socket waiting = new Device(CHROME).open("/sharing");
        String keptPlace = pair(away, waiting);
        away.socket.sendClose(WebSocket.NORMAL_CLOSURE, "").join();
        waiting.next("AWAY");

        Device stranger = new Device(PHONE);
        String ticket = secret();
        String link = claim(lost, stranger, ticket, "X");

        assertEquals(403, browser.call("DELETE", "/my-devices/" + lost.id(), null).statusCode(), "without the token of a page");
        assertEquals(404, new Device(CHROME).signIn("minh").send("DELETE", "/my-devices/" + lost.id(), null).statusCode());
        assertEquals(404, browser.send("DELETE", "/my-devices/" + lost.session(), null).statusCode());
        assertTrue(lost.signedIn());

        String session = lost.session();
        HttpResponse<String> answer = browser.send("DELETE", "/my-devices/" + lost.id(), null);
        assertEquals(204, answer.statusCode());
        for (Socket socket : List.of(clipboard, files, host)) {
            socket.cut();
        }
        assertEquals(files.id, others.next("SIGNED_OUT").get("id").asText());
        assertEquals(1, others.next("DEVICES").get("devices").size());
        partner.next("LEFT");
        waiting.next("LEFT");
        for (String resume : List.of(place, keptPlace)) {
            Socket back = lost.open("/sharing").say("{\"type\":\"JOIN\",\"version\":1,\"holds\":true,\"stays\":true,\"resume\":\"" + resume + "\"}");
            back.next("NO_ROOM");
            Socket asHost = lost.open("/sharing").say("{\"type\":\"HOST\",\"version\":1,\"holds\":true,\"stays\":true,\"paired\":true,\"resume\":\"" + resume + "\"}");
            asHost.next("ROOM"); // An empty one, as for everybody.
        }
        assertEquals(410, stranger.tell(link + "/finish", Map.of("ticket", ticket)).statusCode());
        assertFalse(stranger.signedIn());

        for (Socket socket : List.of(others, otherClipboard)) {
            assertFalse(socket.closed.isDone(), "nobody else is cut off");
        }
        assertTrue(other.signedIn());
        assertTrue(browser.signedIn());
        assertFalse(lost.signedIn());
        assertFalse(lost.signedIn(), "also not the second time");
        assertThrows(Exception.class, () -> lost.open("/filesharing"));
        assertEquals(404, browser.send("DELETE", "/my-devices/" + SignedInDevices.idOf(session), null).statusCode());
        assertEquals(2, browser.list().size());
        lost.signIn("lan"); // The password still works, as the question says.
        assertEquals(3, browser.list().size());
    }

    /** Returns what brings the host back. */
    private static String pair(Socket host, Socket guest) throws Exception {
        JsonNode room = host.say("{\"type\":\"HOST\",\"version\":1,\"holds\":true,\"stays\":true}").next("ROOM");
        guest.say("{\"type\":\"JOIN\",\"version\":1,\"holds\":true,\"stays\":true,\"id\":\"" + room.get("id").asText() + "\"}");
        guest.next("PEER");
        guest.say("{\"type\":\"SIGNAL\",\"i\":0,\"body\":1}");
        host.next("PEER");
        host.say("{\"type\":\"SIGNAL\",\"i\":0,\"body\":1}");
        guest.next("SIGNAL");
        return room.get("resume").asText();
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void allOthersAtOnce(boolean persistent) throws Exception {
        start(persistent);
        Device browser = new Device(CHROME).signIn("lan");
        Socket own = browser.clipboard();
        Device phone = new Device(PHONE).signIn("lan");
        Socket clipboard = phone.clipboard();
        Device computer = new Device(DESKTOP).signIn("lan");
        Device minh = new Device(CHROME).signIn("minh");
        assertEquals(403, browser.call("DELETE", "/my-devices", null).statusCode());
        assertEquals(204, browser.send("DELETE", "/my-devices", null).statusCode());
        clipboard.cut();
        assertFalse(phone.signedIn());
        assertFalse(computer.signedIn());
        assertTrue(browser.signedIn());
        assertTrue(minh.signedIn());
        assertFalse(own.closed.isDone());
        assertEquals(1, browser.list().size());
        assertEquals(204, browser.send("DELETE", "/my-devices", null).statusCode(), "with nobody else too");

        // Its own row works like signing out.
        assertEquals(204, browser.send("DELETE", "/my-devices/" + browser.id(), null).statusCode());
        own.cut();
        assertFalse(browser.signedIn());
    }

    @Test
    void hundredsOfDevicesAreListedQuicklyAndWithoutWriting() throws Exception {
        start(true);
        Device browser = new Device(CHROME).signIn("lan");
        Device computer = new Device(DESKTOP).signIn("lan");
        computer.files("Máy của Lan", "windows");
        String row = database().queryForObject("SELECT PRIMARY_ID FROM SPRING_SESSION WHERE SESSION_ID = ?", String.class, computer.session());
        for (int i = 0; i < 500; i++) {
            String copy = UUID.randomUUID().toString();
            database().update("INSERT INTO SPRING_SESSION (PRIMARY_ID, SESSION_ID, CREATION_TIME, LAST_ACCESS_TIME, "
                    + "MAX_INACTIVE_INTERVAL, EXPIRY_TIME, PRINCIPAL_NAME) SELECT CAST(? AS VARCHAR(36)), CAST(? AS VARCHAR(36)), CREATION_TIME, LAST_ACCESS_TIME - ?, "
                    + "MAX_INACTIVE_INTERVAL, EXPIRY_TIME, PRINCIPAL_NAME FROM SPRING_SESSION WHERE PRIMARY_ID = ?",
                    copy, UUID.randomUUID().toString(), i * 1000L, row);
            database().update("INSERT INTO SPRING_SESSION_ATTRIBUTES (SESSION_PRIMARY_ID, ATTRIBUTE_NAME, ATTRIBUTE_BYTES) "
                    + "SELECT CAST(? AS VARCHAR(36)), ATTRIBUTE_NAME, ATTRIBUTE_BYTES FROM SPRING_SESSION_ATTRIBUTES WHERE SESSION_PRIMARY_ID = ?", copy, row);
        }
        assertEquals(502, browser.list().size());
        String content = "SELECT SUM(LAST_ACCESS_TIME) FROM SPRING_SESSION WHERE SESSION_ID <> '" + browser.session() + "'";
        String attributes = "SELECT COUNT(*) FROM SPRING_SESSION_ATTRIBUTES";
        Long uses = database().queryForObject(content, Long.class);
        Long values = database().queryForObject(attributes, Long.class);
        long began = System.nanoTime();
        for (int i = 0; i < 10; i++) {
            assertEquals(502, browser.list().size());
        }
        long each = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - began) / 10;
        System.out.println("502 devices listed in " + each + " ms");
        assertTrue(each < 500, each + " ms");
        assertEquals(uses, database().queryForObject(content, Long.class));
        assertEquals(values, database().queryForObject(attributes, Long.class));

        began = System.nanoTime();
        assertEquals(204, browser.send("DELETE", "/my-devices", null).statusCode());
        System.out.println("501 devices signed out in " + TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - began) + " ms");
        assertEquals(1, browser.list().size());
    }

    @Test
    void aLoginFromAnOlderServerIsDescribedOnceItIsSeen() throws Exception {
        start(true);
        Device browser = new Device(CHROME).signIn("lan");
        Device computer = new Device(DESKTOP).signIn("lan");
        database().update("DELETE FROM SPRING_SESSION_ATTRIBUTES WHERE ATTRIBUTE_NAME = 'clipcascade.device'");
        is(browser.sees(computer), "", "", "", false, false);
        is(browser.sees(browser), "Chrome", "browser", "windows", false, true);
        is(computer.sees(browser), "Chrome", "browser", "windows", false, false);
        computer.files("Máy của Lan", "windows");
        for (int i = 0; i < 50 && browser.sees(computer).get("name").asText().isEmpty(); i++) {
            Thread.sleep(100);
        }
        is(browser.sees(computer), "Máy của Lan", "windows", "", true, false);
        assertTrue(browser.sees(computer).get("signedInAt").asLong() > 0);
    }
}
