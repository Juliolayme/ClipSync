package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.math.BigInteger;
import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.HttpCookie;
import java.net.InetSocketAddress;
import java.net.SocketException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpRequest.BodyPublisher;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse;
import java.net.http.WebSocket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.slf4j.LoggerFactory;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.SignedInDevices;
import com.acme.clipcascade.utils.HashingUtility;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;

/**
 * Files for a device that is switched off, on a running server, see docs/v1/HELD.md, section 4. To the server notes and
 * records are any bytes of the right length, so they are random here. Times and full disks are in HeldFilesTests.
 */
class HeldFilesServerTests {

    private static final String PASSWORD = "TestAdminInitPass#2026";
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final int PIECE = 1 << 20;
    private static final int RECORD = PIECE + 28;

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

    /** Again on the same database and folder when there are some already. */
    private void start(boolean persistent, String... settings) {
        stop();
        List<String> args = new ArrayList<>(List.of(
                "--server.port=0",
                "--CC_ADMIN_INITIAL_PASSWORD=" + PASSWORD,
                "--CC_HELD_FILES_DIR=" + folder.resolve("held"),
                "--CC_SESSION_PERSISTENCE_ENABLED=" + persistent,
                "--CC_SERVER_DB_URL=jdbc:h2:file:" + folder.resolve("held-files").toAbsolutePath() + ";CIPHER=AES;MODE=PostgreSQL"));
        Arrays.stream(settings).map(setting -> "--" + setting).forEach(args::add);
        server = new SpringApplication(ClipCascadeApplication.class).run(args.toArray(String[]::new));
        for (String username : List.of("lan", "minh")) {
            server.getBean(FacadeUserService.class).registerUser(new Users(username, hash(PASSWORD), RoleConstants.USER));
        }
    }

    private String url(String path) {
        return "http://localhost:" + server.getEnvironment().getProperty("local.server.port") + path;
    }

    private String hash(String password) {
        return HashingUtility.preHashPassword(password, server.getBean(MessageDigest.class));
    }

    private static byte[] random(int length) {
        byte[] bytes = new byte[length];
        new SecureRandom().nextBytes(bytes);
        return bytes;
    }

    private static String b64u(int length) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(random(length));
    }

    /** The files of all parcels. */
    private Set<String> files() throws Exception {
        try (Stream<Path> files = Files.list(folder.resolve("held"))) {
            return new TreeSet<>(files.map(file -> file.getFileName().toString()).toList());
        }
    }

    private int rows() {
        return server.getBean(JdbcTemplate.class).queryForObject("SELECT COUNT(*) FROM held_parcels", Integer.class);
    }

    private static void is(int status, String body, HttpResponse<?> answer) throws Exception {
        String given = answer.body() instanceof byte[] bytes ? new String(bytes, StandardCharsets.UTF_8) : (String) answer.body();
        assertEquals(status, answer.statusCode(), given);
        assertEquals("no-store", answer.headers().firstValue("Cache-Control").orElse(""));
        assertEquals(MAPPER.readTree(body), MAPPER.readTree(given));
    }

    private static void refused(int status, String reason, HttpResponse<?> answer) throws Exception {
        is(status, "{\"reason\":\"" + reason + "\"}", answer);
    }

    /** One app with its own cookies. */
    private class App {
        private final CookieManager cookies = new CookieManager(null, CookiePolicy.ACCEPT_ALL);
        private final HttpClient client = HttpClient.newBuilder().cookieHandler(cookies)
                .version(HttpClient.Version.HTTP_1_1).followRedirects(HttpClient.Redirect.NEVER).build();
        private String csrf; // Null until it has signed in.

        HttpResponse<byte[]> call(String method, String path, BodyPublisher body, String type) throws Exception {
            HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(url(path))).method(method, body)
                    .header("Content-Type", type);
            if (csrf != null) {
                request.header("X-CSRF-TOKEN", csrf);
            }
            return client.send(request.build(), HttpResponse.BodyHandlers.ofByteArray());
        }

        HttpResponse<byte[]> get(String path) throws Exception {
            return call("GET", path, BodyPublishers.noBody(), "text/plain");
        }

        HttpResponse<byte[]> delete(String path) throws Exception {
            return call("DELETE", path, BodyPublishers.noBody(), "text/plain");
        }

        HttpResponse<byte[]> send(String method, String path, Object body) throws Exception {
            return call(method, path, BodyPublishers.ofString(MAPPER.writeValueAsString(body)), "application/json");
        }

        HttpResponse<byte[]> put(String id, int number, byte[] records) throws Exception {
            return call("PUT", "/held/" + id + "/records/" + number, BodyPublishers.ofByteArray(records),
                    "application/octet-stream");
        }

        JsonNode json(String path) throws Exception {
            HttpResponse<byte[]> answer = get(path);
            assertEquals(200, answer.statusCode(), path);
            return MAPPER.readTree(answer.body());
        }

        App signIn(String username) throws Exception {
            Matcher form = Pattern.compile("name=\"_csrf\"[^>]*value=\"([^\"]+)\"")
                    .matcher(new String(get("/login").body(), StandardCharsets.UTF_8));
            assertTrue(form.find());
            call("POST", "/login", BodyPublishers.ofString("username=" + username + "&password=" + hash(PASSWORD)
                    + "&_csrf=" + URLEncoder.encode(form.group(1), StandardCharsets.UTF_8)), "application/x-www-form-urlencoded");
            csrf = json("/csrf-token").get("token").asText();
            return this;
        }

        String session() {
            return cookies.getCookieStore().getCookies().stream().filter(cookie -> cookie.getName().equals("JSESSIONID"))
                    .map(HttpCookie::getValue).findFirst().orElseThrow();
        }

        String id() {
            return SignedInDevices.idOf(session());
        }

        /** Connects for files, and says what it can do. */
        Socket files(String features) throws Exception {
            Socket socket = new Socket();
            client.newWebSocketBuilder().buildAsync(URI.create(url("/filesharing").replace("http", "ws")), socket).join()
                    .sendText("{\"type\":\"HELLO\",\"version\":1,\"name\":\"a\",\"kind\":\"android\",\"features\":\"" + features
                            + "\"}", true).join();
            socket.next("WELCOME");
            return socket;
        }

        /** As it is once it has connected for the first time. */
        App canTake() throws Exception {
            files("resume held");
            for (int i = 0; i < 50 && !json("/my-devices").get("devices").get(0).path("held").asBoolean(); i++) {
                Thread.sleep(100); // It is noted just after the WELCOME.
            }
            assertTrue(json("/my-devices").get("devices").get(0).path("held").asBoolean());
            return this;
        }

        Map<String, Object> parcel(App to, long plainBytes) {
            return new HashMap<>(Map.of("id", b64u(16), "kind", "device", "to", to.id(), "note", b64u(200),
                    "plainBytes", plainBytes));
        }

        String announce(App to, long plainBytes) throws Exception {
            Map<String, Object> parcel = parcel(to, plainBytes);
            assertEquals(201, send("POST", "/held", parcel).statusCode());
            return (String) parcel.get("id");
        }

        /** A small one that waits for the other device. */
        String ready(App to) throws Exception {
            String id = announce(to, 100);
            is(200, "{\"received\":1}", put(id, 0, random(128)));
            assertEquals(204, send("POST", "/held/" + id + "/ready", "").statusCode());
            return id;
        }

        Map<String, String> states() throws Exception {
            Map<String, String> states = new HashMap<>();
            json("/held").get("mine").forEach(row -> states.put(row.get("id").asText(), row.get("state").asText()));
            return states;
        }
    }

    private static class Socket implements WebSocket.Listener {
        private final BlockingQueue<String> texts = new LinkedBlockingQueue<>();
        private final StringBuilder text = new StringBuilder();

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
    }

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void aFileWaitsForADeviceThatIsOff(boolean persistent) throws Exception {
        start(persistent);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan");
        assertFalse(laptop.json("/my-devices").toString().contains("held"));
        Map<String, Object> parcel = laptop.parcel(phone, 2 * PIECE + 5);
        refused(409, "cannotTake", laptop.send("POST", "/held", parcel));
        phone.canTake();
        Socket laptops = laptop.files("resume");
        Socket phones = phone.files("resume"); // Another connection of the same login takes nothing back.
        for (JsonNode device : laptop.json("/my-devices").get("devices")) {
            assertEquals(!device.get("current").asBoolean(), device.has("held"));
        }

        is(201, "{\"received\":0,\"records\":3}", laptop.send("POST", "/held", parcel));
        is(200, "{\"received\":0,\"records\":3}", laptop.send("POST", "/held", parcel));
        String id = (String) parcel.get("id");
        String records = "/held/" + id + "/records/";
        byte[] content = random(2 * RECORD + 33);
        is(200, "{\"received\":2}", laptop.put(id, 0, Arrays.copyOf(content, 2 * RECORD)));
        is(200, "{\"received\":2,\"records\":3}", laptop.send("POST", "/held", parcel));
        is(409, "{\"reason\":\"other\",\"received\":2}", laptop.put(id, 0, Arrays.copyOf(content, 2 * RECORD)));
        is(409, "{\"reason\":\"other\",\"received\":2}", laptop.send("POST", "/held/" + id + "/ready", ""));
        assertEquals(0, phone.json("/held").get("forMe").size(), "it is not told before it is all there");
        refused(404, "gone", phone.get(records + 0));
        is(200, "{\"received\":3}", laptop.put(id, 2, Arrays.copyOfRange(content, 2 * RECORD, content.length)));

        JsonNode coming = laptop.json("/held").get("mine").get(0);
        assertEquals("coming", coming.get("state").asText());
        assertEquals(204, laptop.send("POST", "/held/" + id + "/ready", "").statusCode());
        assertEquals(204, laptop.send("POST", "/held/" + id + "/ready", "").statusCode());
        assertEquals("{\"type\":\"HELD\"}", phones.next("HELD").toString());

        JsonNode forMe = phone.json("/held").get("forMe");
        assertEquals(1, forMe.size());
        int left = forMe.get(0).get("secondsLeft").asInt();
        assertTrue(left > 24 * 3600 - 60 && left <= 24 * 3600, left + " s");
        assertEquals(MAPPER.valueToTree(Map.of("id", id, "kind", "device", "note", parcel.get("note"), "plainBytes",
                2 * PIECE + 5, "secondsLeft", left)), forMe.get(0));
        JsonNode mine = laptop.json("/held");
        assertEquals(Set.of("forMe", "mine", "inboxes", "usedBytes", "accountBytes"), names(mine));
        assertEquals(List.of(content.length, 2_147_483_648L), List.of(mine.get("usedBytes").asInt(), mine.get("accountBytes").asLong()));
        assertEquals(Set.of("id", "kind", "to", "note", "plainBytes", "received", "state", "secondsLeft"), names(mine.get("mine").get(0)));
        assertEquals(phone.id(), mine.get("mine").get(0).get("to").asText());

        HttpResponse<byte[]> all = phone.get(records + "0?count=8");
        assertEquals(200, all.statusCode());
        assertArrayEquals(content, all.body());
        Map.of("Content-Type", "application/octet-stream", "Content-Length", "" + content.length, "Cache-Control", "no-store",
                "Content-Disposition", "attachment", "X-Content-Type-Options", "nosniff")
                .forEach((name, value) -> assertEquals(List.of(value), all.headers().allValues(name), name));
        assertArrayEquals(Arrays.copyOf(content, RECORD), phone.get(records + 0).body());
        assertArrayEquals(Arrays.copyOfRange(content, RECORD, content.length), phone.get(records + "1?count=2").body());
        for (String wrong : List.of("3", "-1", "x", "0?count=0", "0?count=9", "0?count=x", "99999999999")) {
            refused(400, "form", phone.get(records + wrong));
        }

        refused(400, "form", phone.send("POST", "/held/" + id + "/taken", Map.of("result", "eaten")));
        assertEquals(204, phone.send("POST", "/held/" + id + "/taken", Map.of("result", "saved")).statusCode());
        assertEquals(204, phone.send("POST", "/held/" + id + "/taken", Map.of("result", "saved")).statusCode());
        laptops.next("HELD");
        assertEquals(Set.of(), files());
        refused(404, "gone", phone.get(records + 0));
        assertEquals(0, phone.json("/held").get("forMe").size());
        assertEquals(Map.of(id, "saved"), laptop.states());
        assertEquals(0, laptop.json("/held").get("usedBytes").asInt());
        refused(409, "exists", laptop.send("POST", "/held", parcel));
        assertEquals(204, laptop.delete("/held/" + id).statusCode());
        assertEquals(204, laptop.delete("/held/" + id).statusCode());
        assertEquals(Map.of(), laptop.states());
    }

    private static Set<String> names(JsonNode object) {
        Set<String> names = new TreeSet<>();
        object.fieldNames().forEachRemaining(names::add);
        return names;
    }

    @Test
    void aRestartInTheMiddleTakesNothingAway() throws Exception {
        start(true);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        String waiting = laptop.ready(phone);
        String coming = laptop.announce(phone, 2 * PIECE);
        byte[] content = random(2 * RECORD);
        assertEquals(200, laptop.put(coming, 0, Arrays.copyOf(content, RECORD)).statusCode());

        start(true);
        assertEquals(Map.of(waiting, "ready", coming, "coming"), laptop.states());
        assertTrue(laptop.json("/my-devices").toString().contains("\"held\":true"), "also without connecting again");
        laptop.csrf = laptop.json("/csrf-token").get("token").asText();
        phone.csrf = phone.json("/csrf-token").get("token").asText();
        is(200, "{\"received\":2}", laptop.put(coming, 1, Arrays.copyOfRange(content, RECORD, 2 * RECORD)));
        assertEquals(204, laptop.send("POST", "/held/" + coming + "/ready", "").statusCode());
        assertArrayEquals(content, phone.get("/held/" + coming + "/records/0?count=2").body());
        assertEquals(128, phone.get("/held/" + waiting + "/records/0").body().length);

        start(false); // Logins are only in memory now, so all of them have ended.
        assertEquals(0, rows());
        assertEquals(Set.of(), files());
    }

    /** A connection of its own for one request, so that it can break in the middle. */
    private java.net.Socket connection(App app, String request, String headers) throws Exception {
        java.net.Socket connection = new java.net.Socket();
        connection.setReceiveBufferSize(64 << 10);
        connection.setSoTimeout(30_000);
        connection.connect(new InetSocketAddress("localhost", URI.create(url("/")).getPort()));
        connection.getOutputStream().write((request + " HTTP/1.1\r\nHost: localhost\r\nCookie: JSESSIONID=" + app.session()
                + "\r\nX-CSRF-TOKEN: " + app.csrf + "\r\n" + headers + "\r\n").getBytes(StandardCharsets.US_ASCII));
        return connection;
    }

    @Test
    void whenTheConnectionBreaksItGoesOnWithTheNextOne() throws Exception {
        start(true);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        String id = laptop.announce(phone, 8 * PIECE);
        Path file = folder.resolve("held").resolve(id);
        byte[] content = random(8 * RECORD);
        Logger root = (Logger) LoggerFactory.getLogger(org.slf4j.Logger.ROOT_LOGGER_NAME);
        ListAppender<ILoggingEvent> log = new ListAppender<>();
        log.start();
        root.addAppender(log);
        try {
            try (java.net.Socket broken = connection(laptop, "PUT /held/" + id + "/records/0",
                    "Content-Type: application/octet-stream\r\nContent-Length: " + 2 * RECORD + "\r\n")) {
                broken.getOutputStream().write(random(RECORD));
                for (int i = 0; i < 100 && Files.size(file) == 0; i++) {
                    Thread.sleep(100);
                }
                assertTrue(Files.size(file) > 0);
                HttpResponse<byte[]> busy = laptop.put(id, 0, Arrays.copyOf(content, RECORD));
                refused(429, "busy", busy);
                assertEquals("2", busy.headers().firstValue("Retry-After").orElse(""));
                assertEquals("coming", laptop.states().get(id), "what needs no records is answered meanwhile");
            }
            HttpResponse<byte[]> again = laptop.put(id, 0, content);
            for (int i = 0; i < 100 && again.statusCode() == 429; i++) {
                Thread.sleep(100);
                again = laptop.put(id, 0, content);
            }
            is(200, "{\"received\":8}", again);
            assertArrayEquals(content, Files.readAllBytes(file));
            assertEquals(204, laptop.send("POST", "/held/" + id + "/ready", "").statusCode());

            try (java.net.Socket broken = connection(phone, "GET /held/" + id + "/records/0?count=8", "")) {
                assertEquals('H', broken.getInputStream().read());
            }
            List<?> running = (List<?>) ReflectionTestUtils.getField(server.getBean(HeldFiles.class), "running");
            for (int i = 0; i < 100 && !running.isEmpty(); i++) {
                Thread.sleep(100);
            }
            assertEquals(List.of(), running);
            assertArrayEquals(content, phone.get("/held/" + id + "/records/0?count=8").body());
        } finally {
            root.detachAppender(log);
        }
        for (ILoggingEvent event : List.copyOf(log.list)) {
            assertFalse(event.getLevel().isGreaterOrEqual(Level.WARN), event.getFormattedMessage());
        }
    }

    @Test
    void theServerCutsAConnectionThatTakesTooLongOrReadsWhatIsGone() throws Exception {
        start(true);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        String id = laptop.announce(phone, 8 * PIECE);
        Path file = folder.resolve("held").resolve(id);
        assertEquals(200, laptop.put(id, 0, random(7 * RECORD)).statusCode());
        try (java.net.Socket crawling = connection(laptop, "PUT /held/" + id + "/records/7",
                "Content-Type: application/octet-stream\r\nContent-Length: " + RECORD + "\r\n")) {
            crawling.getOutputStream().write(random(1000));
            for (int i = 0; i < 100 && Files.size(file) == 7 * RECORD; i++) {
                Thread.sleep(100);
            }
            ReflectionTestUtils.setField(server.getBean(HeldFiles.class), "clock",
                    Clock.offset(Clock.systemUTC(), Duration.ofSeconds(121)));
            crawling.getOutputStream().write(1);
            String answer = new String(untilCut(crawling), StandardCharsets.US_ASCII);
            assertTrue(answer.isEmpty() || answer.startsWith("HTTP/1.1 408"), answer);
        }
        assertEquals(7 * RECORD, Files.size(file));
        assertEquals(200, laptop.put(id, 7, random(RECORD)).statusCode());
        assertEquals(204, laptop.send("POST", "/held/" + id + "/ready", "").statusCode());

        try (java.net.Socket reading = connection(phone, "GET /held/" + id + "/records/0?count=8", "")) {
            assertEquals('H', reading.getInputStream().read());
            assertEquals(204, laptop.delete("/held/" + id).statusCode());
            assertTrue(untilCut(reading).length < 8 * RECORD);
        }
    }

    /** What still arrives. Fails when the connection is only left alone. */
    private static byte[] untilCut(java.net.Socket connection) throws Exception {
        ByteArrayOutputStream arrived = new ByteArrayOutputStream();
        try {
            connection.getInputStream().transferTo(arrived);
        } catch (SocketException e) {
            // Another way to say that this is all.
        }
        return arrived.toByteArray();
    }

    /* ---- Attacks ---- */

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void nobodyElseReadsOrTouchesAParcel(boolean persistent) throws Exception {
        start(persistent);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        App tablet = new App().signIn("lan").canTake();
        App minh = new App().signIn("minh").canTake();
        String waiting = laptop.ready(phone);
        String coming = laptop.announce(phone, 100);
        Map<String, String> before = Map.of(waiting, "ready", coming, "coming");

        for (App other : List.of(tablet, minh, phone)) {
            JsonNode list = other.json("/held");
            assertEquals(0, list.get("mine").size());
            assertEquals(other == phone ? 1 : 0, list.get("forMe").size());
            assertEquals(other == minh ? 0 : 256, list.get("usedBytes").asInt());
            refused(404, "gone", other.put(coming, 0, random(128)));
            refused(404, "gone", other.put(waiting, 1, random(128)));
            for (String id : List.of(waiting, coming)) {
                refused(404, "gone", other.send("POST", "/held/" + id + "/ready", ""));
                assertEquals(204, other.delete("/held/" + id).statusCode());
                Map<String, Object> same = other.parcel(other == phone ? tablet : phone, 100);
                same.put("id", id);
                refused(409, "exists", other.send("POST", "/held", same));
            }
        }
        for (App other : List.of(tablet, minh, laptop)) { // The last one is who sent them.
            for (String id : List.of(waiting, coming)) {
                refused(404, "gone", other.get("/held/" + id + "/records/0"));
                refused(404, "gone", other.send("POST", "/held/" + id + "/taken", Map.of("result", "saved")));
            }
        }
        refused(404, "gone", phone.get("/held/" + coming + "/records/0"));
        refused(404, "gone", phone.send("POST", "/held/" + coming + "/taken", Map.of("result", "saved")));
        assertEquals(before, laptop.states());
        assertEquals(before.keySet(), files());

        refused(404, "noDevice", minh.send("POST", "/held", minh.parcel(phone, 100)));
        refused(404, "noDevice", laptop.send("POST", "/held", laptop.parcel(minh, 100)));
        refused(400, "form", tablet.send("POST", "/held", tablet.parcel(tablet, 100)));

        App stranger = new App();
        assertEquals(302, stranger.get("/held").statusCode());
        assertEquals(302, stranger.get("/held/" + waiting + "/records/0").statusCode());
        assertEquals(302, stranger.put(coming, 0, random(128)).statusCode());
        String token = laptop.csrf;
        laptop.csrf = "x";
        assertEquals(403, laptop.put(coming, 0, random(128)).statusCode());
        assertEquals(403, laptop.send("POST", "/held", laptop.parcel(phone, 100)).statusCode());
        assertEquals(403, laptop.delete("/held/" + waiting).statusCode());
        laptop.csrf = token;
        assertEquals(before, laptop.states());
        assertEquals(200, laptop.put(coming, 0, random(128)).statusCode());
    }

    @Test
    void onlyTheRightFormGetsIn() throws Exception {
        start(false, "CC_HELD_FILES_ACCOUNT_MiB=3");
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        for (Object[] wrong : new Object[][] { { "id", null }, { "id", 1 }, { "id", "../../../../etc/passwd" }, { "id", "a".repeat(22) },
                { "id", b64u(17) }, { "id", b64u(15) }, { "id", "\0".repeat(22) }, { "kind", "link" }, { "kind", "" }, { "to", "" },
                { "to", null }, { "to", phone.session() }, { "note", "" }, { "note", b64u(28) }, { "note", b64u(2901) },
                { "note", b64u(200) + "=" }, { "note", "+".repeat(100) }, { "note", "A".repeat(97) }, { "note", "A".repeat(41) + "B" },
                { "plainBytes", 0 }, { "plainBytes", -1 }, { "plainBytes", 1.5 }, { "plainBytes", "100" }, { "plainBytes", null },
                { "plainBytes", new BigInteger("18446744073709551716") }, { "more", "x".repeat(9000) } }) {
            Map<String, Object> parcel = laptop.parcel(phone, 100);
            parcel.put((String) wrong[0], wrong[1]);
            refused(400, "form", laptop.send("POST", "/held", parcel));
        }
        for (String body : List.of("", "null", "[]", "{", "\"x\"", "[".repeat(8000), "{\"plainBytes\":" + "9".repeat(8000) + "}")) {
            refused(400, "form", laptop.call("POST", "/held", BodyPublishers.ofString(body), "application/json"));
        }
        Map<String, Object> largest = laptop.parcel(phone, 100);
        largest.put("note", b64u(2900));
        assertEquals(201, laptop.send("POST", "/held", largest).statusCode());
        assertEquals(204, laptop.delete("/held/" + largest.get("id")).statusCode());

        refused(413, "tooLarge", laptop.send("POST", "/held", laptop.parcel(phone, 3 * PIECE)));
        refused(413, "tooLarge", laptop.send("POST", "/held", laptop.parcel(phone, Long.MAX_VALUE)));
        String id = laptop.announce(phone, 3 * PIECE - 1000);
        is(429, "{\"reason\":\"full\",\"usedBytes\":" + (3 * RECORD - 1000) + "}", laptop.send("POST", "/held", laptop.parcel(phone, 1000)));

        for (int length : new int[] { 0, 10, RECORD - 1, RECORD + 1, 3 * RECORD, 3 * RECORD - 1001 }) {
            refused(400, "form", laptop.put(id, 0, random(length)));
        }
        byte[] record = random(RECORD);
        refused(400, "form", laptop.call("PUT", "/held/" + id + "/records/0",
                BodyPublishers.ofInputStream(() -> new ByteArrayInputStream(record)), "application/octet-stream"));
        assertEquals(415, laptop.call("PUT", "/held/" + id + "/records/0", BodyPublishers.ofByteArray(record),
                "text/plain").statusCode());
        is(409, "{\"reason\":\"other\",\"received\":0}", laptop.put(id, 1, random(RECORD)));
        assertEquals(Set.of(id), files());
        assertEquals(0, Files.size(folder.resolve("held").resolve(id)));
        is(200, "{\"received\":1}", laptop.put(id, 0, record));

        Files.writeString(folder.resolve("precious.txt"), "x");
        for (String path : List.of("..%2Fprecious.txt", "%2e%2e%2fprecious.txt", "..", "%2e%2e", "..%5Cprecious.txt", "precious.txt",
                "%00", id + "%00", id + ".", id + "%20", id.toLowerCase() + "x", "C:%5Cprecious.txt")) {
            for (HttpResponse<byte[]> answer : List.of(laptop.get("/held/" + path + "/records/0"), laptop.put(path, 0, random(10)),
                    laptop.send("POST", "/held/" + path + "/ready", ""), laptop.delete("/held/" + path))) {
                assertTrue(Set.of(204, 302, 400, 404, 405).contains(answer.statusCode()), path + ": " + answer.statusCode());
            }
        }
        assertEquals("x", Files.readString(folder.resolve("precious.txt")));
        assertEquals(Set.of(id), files());
        assertEquals(RECORD, Files.size(folder.resolve("held").resolve(id)));
    }

    /* ---- Logins that end ---- */

    @ParameterizedTest
    @ValueSource(booleans = { true, false })
    void aParcelEndsWithTheLoginOfItsReceiver(boolean persistent) throws Exception {
        start(persistent);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        App tablet = new App().signIn("lan").canTake();
        String forPhone = laptop.ready(phone);
        String comingToPhone = laptop.announce(phone, 100);
        String forTablet = laptop.ready(tablet);
        String fromTablet = tablet.ready(phone);

        // Nothing here asks for /held before the files are looked at.
        assertEquals(204, laptop.delete("/my-devices/" + phone.id()).statusCode());
        assertEquals(Set.of(forTablet), files());
        assertEquals(Map.of(forPhone, "signedOut", comingToPhone, "signedOut", forTablet, "ready"), laptop.states());
        refused(404, "gone", laptop.put(comingToPhone, 0, random(128)));
        assertEquals(302, phone.get("/held/" + forPhone + "/records/0").statusCode());
        assertEquals(Map.of(fromTablet, "signedOut"), tablet.states());

        // Who sends may go once everything is there, but not before.
        String unfinished = laptop.announce(tablet, 100);
        assertEquals(302, laptop.send("POST", "/logout", "").statusCode());
        assertEquals(Set.of(forTablet), files());
        assertEquals(2, rows());
        assertEquals(128, tablet.get("/held/" + forTablet + "/records/0").body().length);
        assertFalse(files().contains(unfinished));

        assertEquals(302, tablet.send("POST", "/logout", "").statusCode());
        assertEquals(Set.of(), files());
        assertEquals(0, rows());
    }

    @ParameterizedTest
    @CsvSource({ "true, password", "true, rename", "true, delete", "true, disable", "true, everybody",
            "false, password", "false, rename", "false, delete", "false, disable", "false, everybody" })
    void nothingStaysWhenAllLoginsEnd(boolean persistent, String way) throws Exception {
        start(persistent);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        App admin = new App().signIn("admin");
        App minh = new App().signIn("minh");
        App minhs = new App().signIn("minh").canTake();
        String others = minh.ready(minhs);
        laptop.ready(phone);
        laptop.announce(phone, 100);
        String declined = laptop.ready(phone);
        assertEquals(204, phone.send("POST", "/held/" + declined + "/taken", Map.of("result", "declined")).statusCode());

        HttpResponse<byte[]> answer = switch (way) {
            case "password" -> laptop.send("PUT", "/update-password",
                    Map.of("currentPassword", hash(PASSWORD), "newPassword", hash("Another-Pass-2027")));
            case "rename" -> admin.send("PUT", "/admin/update-username", Map.of("oldUsername", "lan", "newUsername", "hoa"));
            case "delete" -> admin.send("DELETE", "/admin/delete-user", Map.of("username", "lan"));
            case "disable" -> admin.send("PUT", "/admin/toggle-user-status", Map.of("username", "lan", "enabled", "false"));
            default -> admin.send("DELETE", "/admin/logout-all-sessions", Map.of());
        };
        assertEquals(200, answer.statusCode());
        boolean everybody = way.equals("everybody");
        assertEquals(everybody ? Set.of() : Set.of(others), files());
        assertEquals(everybody ? 0 : 1, rows());
    }

    @Test
    void aLoginThatRunsOutIsNoticedWithoutAnybodyAsking() throws Exception {
        start(true);
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        String id = laptop.ready(phone);
        long tooLong = 525960L * 60_000 + 1000;
        assertEquals(1, server.getBean(JdbcTemplate.class).update("UPDATE SPRING_SESSION SET LAST_ACCESS_TIME = LAST_ACCESS_TIME - "
                + tooLong + ", EXPIRY_TIME = EXPIRY_TIME - " + tooLong + " WHERE SESSION_ID = ?", phone.session()));
        assertEquals(Set.of(id), files());
        server.getBean(HeldFiles.class).tidy(); // Runs once a minute.
        assertEquals(Set.of(), files());
        assertEquals(Map.of(id, "signedOut"), laptop.states());
    }

    /* PROBE BEGIN */
    private long healthMillis() {
        long since = System.nanoTime();
        try {
            java.net.HttpURLConnection connection = (java.net.HttpURLConnection) URI.create(url("/health")).toURL().openConnection();
            connection.setConnectTimeout(6000);
            connection.setReadTimeout(6000);
            connection.getResponseCode();
            connection.disconnect();
        } catch (java.io.IOException e) {
            return -1;
        }
        return (System.nanoTime() - since) / 1_000_000;
    }

    @Test
    void probeSlowBodies() throws Exception {
        start(true, "server.tomcat.threads.max=20", "server.tomcat.connection-timeout=4s");
        for (String head : List.of("PUT /held/AAAAAAAAAAAAAAAAAAAAAA/records/0 HTTP/1.1\r\nContent-Type: application/octet-stream\r\nContent-Length: 8000000\r\n",
                "POST /login HTTP/1.1\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: 1000000\r\n",
                "GET /health HTTP/1.1\r\nContent-Length: 1000000\r\n")) {
            List<java.net.Socket> sockets = new ArrayList<>();
            StringBuilder said = new StringBuilder("before " + healthMillis());
            for (int i = 0; i < 25; i++) {
                java.net.Socket socket = new java.net.Socket("localhost", URI.create(url("/")).getPort());
                socket.getOutputStream().write((head + "Host: localhost\r\n\r\nx").getBytes(StandardCharsets.US_ASCII));
                sockets.add(socket);
            }
            java.util.concurrent.atomic.AtomicBoolean goes = new java.util.concurrent.atomic.AtomicBoolean(true);
            Thread drip = new Thread(() -> {
                while (goes.get()) {
                    for (java.net.Socket socket : sockets) {
                        try {
                            socket.getOutputStream().write('x');
                        } catch (java.io.IOException e) {
                            // Cut.
                        }
                    }
                    try {
                        Thread.sleep(1000);
                    } catch (InterruptedException e) {
                        return;
                    }
                }
            });
            drip.start();
            for (int i = 0; i < 4; i++) {
                Thread.sleep(2000);
                said.append(", ").append(healthMillis());
            }
            goes.set(false);
            drip.join();
            for (java.net.Socket socket : sockets) {
                socket.close();
            }
            Thread.sleep(5000);
            said.append(", after ").append(healthMillis());
            System.out.println("PROBE slow bodies " + head.substring(0, 12) + ": " + said);
        }
    }

    @Test
    void probeSlowReader() throws Exception {
        start(true, "server.tomcat.connection-timeout=4s");
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        String id = laptop.announce(phone, 8 * PIECE);
        laptop.put(id, 0, random(8 * RECORD));
        laptop.send("POST", "/held/" + id + "/ready", "");
        List<?> running = (List<?>) ReflectionTestUtils.getField(server.getBean(HeldFiles.class), "running");
        java.net.Socket reading = new java.net.Socket();
        reading.setReceiveBufferSize(4096);
        reading.connect(new InetSocketAddress("localhost", URI.create(url("/")).getPort()));
        reading.getOutputStream().write(("GET /held/" + id + "/records/0?count=8 HTTP/1.1\r\nHost: localhost\r\nCookie: JSESSIONID=" + phone.session()
                + "\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
        reading.getInputStream().read();
        Thread.sleep(1000);
        ReflectionTestUtils.setField(server.getBean(HeldFiles.class), "clock", Clock.offset(Clock.systemUTC(), Duration.ofSeconds(121)));
        long since = System.nanoTime();
        int got = 0;
        byte[] some = new byte[8192];
        while (!running.isEmpty() && System.nanoTime() - since < 120_000_000_000L) {
            got += Math.max(0, reading.getInputStream().read(some));
            Thread.sleep(500);
        }
        System.out.println("PROBE slow reader: runs on for " + (System.nanoTime() - since) / 1_000_000 + " ms, " + got + " bytes at 16 KB/s");
        reading.close();
    }

    @Test
    void probeCounting() throws Exception {
        start(true, "CC_FILE_RELAY_DAILY_MiB=100");
        App laptop = new App().signIn("lan");
        App phone = new App().signIn("lan").canTake();
        com.acme.clipcascade.config.TrafficBudget budget = server.getBean(com.acme.clipcascade.config.TrafficBudget.class);
        String id = laptop.announce(phone, 8 * PIECE);
        try (java.net.Socket nothing = connection(laptop, "PUT /held/" + id + "/records/0",
                "Content-Type: application/octet-stream\r\nContent-Length: " + 8 * RECORD + "\r\n")) {
            Thread.sleep(500);
        }
        System.out.println("PROBE counted for a body that never came: " + budget.month().usedBytes());
        Thread.sleep(1000);
        System.out.println("PROBE put " + laptop.put(id, 0, random(8 * RECORD)).statusCode());
        laptop.send("POST", "/held/" + id + "/ready", "");
        long before = budget.month().usedBytes();
        System.out.println("PROBE HEAD " + phone.call("HEAD", "/held/" + id + "/records/0?count=8", BodyPublishers.noBody(), "text/plain").statusCode()
                + " counted " + (budget.month().usedBytes() - before));
    }
    /* PROBE END */

    /* ---- Settings ---- */

    @Test
    void appsAreToldWhatThisServerKeeps() throws Exception {
        for (String[] settings : new String[][] { { "0", "CC_HELD_FILES_ACCOUNT_MiB=0" }, { "0", "CC_HELD_FILES_ACCOUNT_MiB=-1" },
                { "0", "CC_HELD_FILES_TOTAL_GiB=0" }, { "0", "CC_FILE_RELAY_DAILY_MiB=0" },
                { "3145728", "CC_FILE_RELAY_DAILY_MiB=3" }, { "1073741824", "CC_HELD_FILES_TOTAL_GiB=1" },
                { "5242880", "CC_HELD_FILES_ACCOUNT_MiB=5", "CC_FILE_RELAY_DAILY_MiB=-1" } }) {
            start(false, Arrays.copyOfRange(settings, 1, settings.length));
            App app = new App().signIn("lan");
            assertEquals(MAPPER.readTree("{\"accountBytes\":" + settings[0] + ",\"hours\":24,\"links\":false}"),
                    app.json("/file-sharing").get("held"));
            String id = b64u(16);
            for (HttpResponse<byte[]> answer : List.of(app.get("/held"), app.send("POST", "/held", app.parcel(app, 1)),
                    app.put(id, 0, random(29)), app.send("POST", "/held/" + id + "/ready", ""), app.delete("/held/" + id),
                    app.get("/held/" + id + "/records/0"), app.send("POST", "/held/" + id + "/taken", Map.of("result", "saved")))) {
                if (settings[0].equals("0")) {
                    refused(403, "off", answer);
                } else {
                    assertNotEquals(403, answer.statusCode());
                }
            }
            assertEquals(!settings[0].equals("0"), Files.exists(folder.resolve("held")));
            Files.deleteIfExists(folder.resolve("held"));
        }
    }

    @Test
    void theLogSaysNothingAboutPeople() throws Exception {
        start(true, "CC_FILE_RELAY_DAILY_MiB=1");
        Logger root = (Logger) LoggerFactory.getLogger(org.slf4j.Logger.ROOT_LOGGER_NAME);
        Logger own = (Logger) LoggerFactory.getLogger("com.acme");
        Level level = own.getLevel();
        ListAppender<ILoggingEvent> log = new ListAppender<>();
        log.start();
        root.addAppender(log);
        own.setLevel(Level.DEBUG);
        List<String> secrets = new ArrayList<>();
        try {
            App laptop = new App().signIn("lan");
            App phone = new App().signIn("lan").canTake();
            Map<String, Object> parcel = laptop.parcel(phone, 100);
            assertEquals(201, laptop.send("POST", "/held", parcel).statusCode());
            String id = (String) parcel.get("id");
            laptop.put(id, 0, random(128));
            laptop.send("POST", "/held/" + id + "/ready", "");
            Files.delete(folder.resolve("held").resolve(id));
            refused(404, "gone", phone.get("/held/" + id + "/records/0"));
            server.getBean(HeldFiles.class).tidy();
            laptop.send("POST", "/held", Map.of("note", parcel.get("note")));
            phone.send("POST", "/held/" + laptop.ready(phone) + "/taken", Map.of("result", "saved"));
            secrets.addAll(List.of((String) parcel.get("note"), laptop.id(), phone.id(), laptop.session(), phone.session()));
        } finally {
            root.detachAppender(log);
            own.setLevel(level);
        }
        String said = List.copyOf(log.list).stream().filter(event -> event.getLoggerName().contains(".Held"))
                .map(ILoggingEvent::getFormattedMessage).collect(Collectors.joining("\n"));
        assertTrue(said.contains("saved") && said.contains("missing"), said);
        assertFalse(Pattern.compile("\\blan\\b").matcher(said).find(), said);
        for (ILoggingEvent event : List.copyOf(log.list)) {
            secrets.forEach(secret -> assertFalse(event.getFormattedMessage().contains(secret), event.getFormattedMessage()));
        }
    }
}
