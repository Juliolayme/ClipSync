package com.acme.clipcascade.service;

import static org.junit.jupiter.api.Assertions.*;

import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import com.acme.clipcascade.constants.ServerConstants;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;

/** Against a real HTTP server on this computer. */
class UpdateCheckServiceTests {

    private static final Path VECTORS = Path.of("..", "..", "docs", "v1", "update_vectors.json");

    private final AtomicInteger asked = new AtomicInteger();
    private final AtomicLong now = new AtomicLong(-5_000); // System.nanoTime() can be negative.
    private final List<String> headers = Collections.synchronizedList(new ArrayList<>());
    private volatile HttpHandler answer;
    private HttpServer server;
    private ExecutorService threads;

    @BeforeEach
    void start() throws IOException {
        server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        threads = Executors.newCachedThreadPool();
        server.setExecutor(threads);
        server.createContext("/", exchange -> {
            asked.incrementAndGet();
            headers.addAll(exchange.getRequestHeaders().keySet());
            try (exchange) {
                answer.handle(exchange);
            }
        });
        server.start();
    }

    @AfterEach
    void stop() {
        server.stop(0);
        threads.shutdownNow();
    }

    private URI address(String path) {
        return URI.create("http://127.0.0.1:" + server.getAddress().getPort() + path);
    }

    private UpdateCheckService service() {
        return new UpdateCheckService(true, address("/version.json"), "3.12.0", now::get);
    }

    private static HttpHandler give(int status, byte[] body) {
        return exchange -> {
            exchange.sendResponseHeaders(status, body.length == 0 ? -1 : body.length);
            exchange.getResponseBody().write(body);
        };
    }

    private static HttpHandler give(String body) {
        return give(200, body.getBytes(StandardCharsets.UTF_8));
    }

    private void pass(Duration time) {
        now.addAndGet(time.toMillis());
    }

    @Test
    void sharedCases() throws Exception {
        JsonNode vectors = new ObjectMapper().readTree(Files.readAllBytes(VECTORS));
        String current = vectors.get("current").asText();
        assertTrue(vectors.get("cases").size() > 25);
        for (JsonNode one : vectors.get("cases")) {
            String what = one.get("what").asText();
            answer = give(one.get("body").asText().replace("KEY", "server"));
            Map<String, Object> view = new UpdateCheckService(true, address("/v"), current, now::get).look();
            assertEquals(current, view.get("current"), what);
            if (one.get("latest").isNull()) {
                assertEquals("failed", view.get("result"), what);
                assertEquals(false, view.get("newer"), what);
                assertFalse(view.containsKey("server"), what);
                continue;
            }
            boolean newer = one.get("newer").asBoolean();
            assertEquals(newer ? "new" : "latest", view.get("result"), what);
            assertEquals(newer, view.get("newer"), what);
            assertEquals(one.get("latest").asText(), view.get("server"), what);
            // A note in one language only stays that; the page then shows the one there is.
            Map<?, ?> notes = (Map<?, ?>) view.get("notes");
            for (String language : List.of("vi", "en")) {
                Object shown = notes.containsKey(language) ? notes.get(language)
                        : notes.isEmpty() ? "" : notes.values().iterator().next();
                assertEquals(one.path(language).asText(""), shown, what);
            }
        }
    }

    @Test
    void theAddressIsThisProjectsOwn() {
        assertEquals("https://raw.githubusercontent.com/Juliolayme/ClipSync/main/version.json", ServerConstants.VERSION_URL);
        assertTrue(ServerConstants.HELP_URL.startsWith("https://github.com/Juliolayme/ClipSync/"));
    }

    @Test
    void askedOnceADay() {
        answer = give("{\"server\":\"3.13.0\"}");
        UpdateCheckService service = service();
        assertEquals("new", service.look().get("result"));
        for (int i = 0; i < 50; i++) {
            service.look();
        }
        pass(UpdateCheckService.KEEP.minusMinutes(1));
        service.look();
        assertEquals(1, asked.get());
        pass(Duration.ofMinutes(2));
        answer = give("{\"server\":\"3.14.0\"}");
        assertEquals("3.14.0", service.look().get("server"));
        assertEquals(2, asked.get());
        for (String name : headers) {
            assertTrue(Set.of("host", "user-agent", "connection", "upgrade", "http2-settings", "content-length")
                    .contains(name.toLowerCase(Locale.ROOT)), name);
        }
    }

    @Test
    void askedOnceAnHourAfterAFailure() {
        answer = give(500, new byte[0]);
        UpdateCheckService service = service();
        for (int i = 0; i < 50; i++) {
            assertEquals("failed", service.look().get("result"));
        }
        pass(UpdateCheckService.KEEP_FAILURE.minusMinutes(1));
        service.look();
        assertEquals(1, asked.get());
        pass(Duration.ofMinutes(2));
        answer = give("{\"server\":\"3.12.0\"}");
        assertEquals("latest", service.look().get("result"));
        assertEquals(2, asked.get());
    }

    @Test
    void checkingNowIsAtMostOnceAMinute() {
        answer = give("{\"server\":\"3.13.0\"}");
        UpdateCheckService service = service();
        service.look();
        answer = give(503, new byte[0]);
        for (int i = 0; i < 20; i++) {
            assertEquals("new", service.checkNow().get("result"));
        }
        assertEquals(1, asked.get());
        pass(UpdateCheckService.BETWEEN_CHECKS);
        Map<String, Object> view = service.checkNow();
        assertEquals("failed", view.get("result"));
        assertEquals(true, view.get("newer"), "what was found before still counts");
        assertEquals(2, asked.get());
    }

    @Test
    void manyAtOnceAskOnceAndDoNotWait() throws Exception {
        CountDownLatch arrived = new CountDownLatch(1);
        CountDownLatch goOn = new CountDownLatch(1);
        answer = exchange -> {
            arrived.countDown();
            try {
                goOn.await(8, TimeUnit.SECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            give("{\"server\":\"3.13.0\"}").handle(exchange);
        };
        UpdateCheckService service = service();
        Future<Map<String, Object>> first = threads.submit(service::look);
        assertTrue(arrived.await(5, TimeUnit.SECONDS));
        for (int i = 0; i < 100; i++) {
            assertEquals("checking", threads.submit(service::look).get(2, TimeUnit.SECONDS).get("result"));
        }
        goOn.countDown();
        assertEquals("new", first.get(5, TimeUnit.SECONDS).get("result"));
        assertEquals(1, asked.get());
    }

    @Test
    void turnedOffMeansNoQuestion() {
        answer = give("{\"server\":\"3.13.0\"}");
        UpdateCheckService service = new UpdateCheckService(false, address("/v"), "3.12.0", now::get);
        assertEquals(Map.of("enabled", false, "current", "3.12.0"), service.look());
        assertEquals(Map.of("enabled", false, "current", "3.12.0"), service.checkNow());
        assertEquals(0, asked.get());
    }

    @Test
    void aRedirectIsNotFollowed() {
        for (int status : new int[] { 301, 302, 303, 307, 308 }) {
            for (String target : List.of("/other", "http://localhost:" + server.getAddress().getPort() + "/other")) {
                asked.set(0);
                answer = exchange -> {
                    if (exchange.getRequestURI().getPath().equals("/other")) {
                        give("{\"server\":\"9.0.0\"}").handle(exchange);
                    } else {
                        exchange.getResponseHeaders().set("Location", target);
                        exchange.sendResponseHeaders(status, -1);
                    }
                };
                assertEquals("failed", service().look().get("result"), status + " " + target);
                assertEquals(1, asked.get());
            }
        }
    }

    @Test
    void anAnswerThatIsTooLarge() {
        String start = "{\"server\":\"3.13.0\"}";
        answer = give(start + " ".repeat(UpdateCheckService.MAX_ANSWER - start.length()));
        assertEquals("new", service().look().get("result"));
        answer = give(start + " ".repeat(UpdateCheckService.MAX_ANSWER - start.length() + 1));
        assertEquals("failed", service().look().get("result"));
        answer = this::withoutEnd;
        assertEquals("failed", service().look().get("result"));
    }

    private void withoutEnd(HttpExchange exchange) throws IOException {
        exchange.sendResponseHeaders(200, 0);
        byte[] part = " ".repeat(8192).getBytes(StandardCharsets.UTF_8);
        for (int i = 0; i < 100_000; i++) {
            exchange.getResponseBody().write(part);
        }
    }

    @Test
    void anAnswerThatDrips() {
        answer = exchange -> {
            exchange.sendResponseHeaders(200, 0);
            for (int i = 0; i < 300; i++) {
                exchange.getResponseBody().write(' ');
                exchange.getResponseBody().flush();
                try {
                    Thread.sleep(100);
                } catch (InterruptedException e) {
                    return;
                }
            }
        };
        long started = System.nanoTime();
        assertEquals("failed", service().look().get("result"));
        long seconds = Duration.ofNanos(System.nanoTime() - started).toSeconds();
        assertTrue(seconds >= 9 && seconds < 15, seconds + " s");
    }

    @Test
    void nobodyAnswers() {
        URI nobody = address("/v");
        server.stop(0);
        assertEquals("failed", new UpdateCheckService(true, nobody, "3.12.0", now::get).look().get("result"));
    }

    @Test
    void aVeryLongNote() {
        assertEquals("đ".repeat(300), UpdateCheckService.cleanNote("đ".repeat(300)));
        assertEquals("đ".repeat(299) + "…", UpdateCheckService.cleanNote("đ".repeat(301)));
        assertEquals("😀".repeat(299) + "…", UpdateCheckService.cleanNote("😀".repeat(5000)));
    }

    @Test
    void bracketsWithoutEnd() {
        answer = give("[".repeat(60_000));
        assertEquals("failed", service().look().get("result"));
    }
}
