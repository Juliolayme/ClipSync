package com.acme.clipcascade.service;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.time.Duration;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.ReentrantLock;
import java.util.function.LongSupplier;
import java.util.regex.Pattern;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.constants.ServerConstants;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/**
 * Whether a newer version of this server is out (docs/v1/NEXT3.md, section 5).
 *
 * Only asked when somebody looks, and then kept for a day, or for an hour after a failure: everybody with an
 * account can look, and must not be able to make this server ask again and again.
 */
@Service
public class UpdateCheckService {

    static final Duration KEEP = Duration.ofDays(1);
    static final Duration KEEP_FAILURE = Duration.ofHours(1);
    /** Between two questions of an administrator who presses "Check now". */
    static final Duration BETWEEN_CHECKS = Duration.ofMinutes(1);
    static final Duration TIME_LIMIT = Duration.ofSeconds(10);
    static final int MAX_ANSWER = 64 * 1024;
    static final int MAX_NOTE = 300;

    private static final Logger log = LoggerFactory.getLogger(UpdateCheckService.class);
    private static final Pattern VERSION = Pattern.compile("[0-9]{1,6}\\.[0-9]{1,6}\\.[0-9]{1,6}");
    private static final Pattern BLANKS = Pattern.compile("[\\x{0}-\\x{20}\\x{7F}-\\x{A0}\\x{2028}\\x{2029}]+");
    /** Signs nobody sees that can turn the text around or hide a part of it, and halves of signs. */
    private static final Pattern HIDDEN = Pattern.compile(
            "[\\x{200B}-\\x{200F}\\x{202A}-\\x{202E}\\x{2060}-\\x{2069}\\x{FEFF}\\x{D800}-\\x{DFFF}]");
    private static final ObjectMapper JSON = new ObjectMapper()
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);

    /** What version.json said. */
    private record Found(String latest, boolean newer, Map<String, String> notes) {
    }

    private final boolean enabled;
    private final URI address;
    private final String current;
    private final LongSupplier clock; // Milliseconds that only go forward.
    private final ReentrantLock asking = new ReentrantLock();

    private volatile Found found;
    private volatile boolean failed;
    private volatile Long askedAt;

    @Autowired
    public UpdateCheckService(ClipCascadeProperties properties) {
        this(properties.isUpdateCheckEnabled(), URI.create(ServerConstants.VERSION_URL), ServerConstants.APP_VERSION,
                () -> System.nanoTime() / 1_000_000);
    }

    public UpdateCheckService(boolean enabled, URI address, String current, LongSupplier clock) {
        this.enabled = enabled;
        this.address = address;
        this.current = current;
        this.clock = clock;
    }

    /** What is known, asked anew when that is too old. */
    public Map<String, Object> look() {
        return look(failed ? KEEP_FAILURE : KEEP);
    }

    /** For "Check now". */
    public Map<String, Object> checkNow() {
        return look(BETWEEN_CHECKS);
    }

    private Map<String, Object> look(Duration keep) {
        // Only one request waits for the answer. The others get what is known, so that they hold no thread.
        if (enabled && isOlderThan(keep) && asking.tryLock()) {
            try {
                if (isOlderThan(keep)) { // Somebody else can have asked just before.
                    ask();
                }
            } finally {
                asking.unlock();
            }
        }
        return describe();
    }

    private boolean isOlderThan(Duration keep) {
        Long asked = askedAt;
        return asked == null || clock.getAsLong() - asked >= keep.toMillis();
    }

    private void ask() {
        try {
            found = read(fetch(), current);
            failed = false;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            failed = true;
        } catch (Exception e) {
            // Only the kind: the text can quote what a stranger sent.
            Throwable reason = e instanceof ExecutionException && e.getCause() != null ? e.getCause() : e;
            log.warn("Could not check for a new version: {}", reason.getClass().getSimpleName());
            failed = true;
        }
        askedAt = clock.getAsLong();
    }

    private Map<String, Object> describe() {
        // In the order opposite to the one in which ask() writes them.
        boolean asked = askedAt != null;
        boolean isFailed = failed;
        Found known = found;
        Map<String, Object> view = new LinkedHashMap<>();
        view.put("enabled", enabled);
        view.put("current", current);
        if (!enabled) {
            return view;
        }
        view.put("result", !asked ? "checking" : isFailed ? "failed" : known.newer() ? "new" : "latest");
        // An answer from before still counts when this server is offline now.
        view.put("newer", known != null && known.newer());
        if (known != null) {
            view.put("server", known.latest());
            view.put("notes", known.notes());
        }
        return view;
    }

    private byte[] fetch() throws Exception {
        HttpRequest request = HttpRequest.newBuilder(address).timeout(TIME_LIMIT)
                .header("User-Agent", "ClipCascade").GET().build();
        // An address in the answer is never followed, not even to the same place.
        HttpClient client = HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NEVER)
                .connectTimeout(TIME_LIMIT).build();
        try {
            CompletableFuture<HttpResponse<byte[]>> answer = client.sendAsync(request, info -> new LimitedBody(info.statusCode()));
            // For the whole answer. The time limit of the request ends with its first line.
            return answer.get(TIME_LIMIT.toMillis(), TimeUnit.MILLISECONDS).body();
        } finally {
            client.shutdownNow();
        }
    }

    /** The version and the notes from the bytes of version.json. No other field is looked at. */
    private static Found read(byte[] body, String current) throws IOException {
        JsonNode content = JSON.readTree(body);
        JsonNode version = content == null || !content.isObject() ? null : content.get("server");
        if (version == null || !version.isTextual()) {
            throw new IOException("no version");
        }
        String latest = version.textValue().strip();
        int[] numbers = numbers(latest);
        Map<String, String> notes = new LinkedHashMap<>();
        for (String language : List.of("vi", "en")) {
            JsonNode note = content.path("notes").path(language);
            String text = note.isTextual() ? cleanNote(note.textValue()) : "";
            if (!text.isEmpty()) {
                notes.put(language, text);
            }
        }
        return new Found(latest, Arrays.compare(numbers, numbers(current)) > 0, notes);
    }

    private static int[] numbers(String version) throws IOException {
        if (!VERSION.matcher(version).matches()) {
            throw new IOException("no usable version");
        }
        return Arrays.stream(version.split("\\.")).mapToInt(Integer::parseInt).toArray();
    }

    static String cleanNote(String note) {
        String text = note.substring(0, Math.min(note.length(), 20 * MAX_NOTE));
        text = HIDDEN.matcher(BLANKS.matcher(text).replaceAll(" ")).replaceAll("").strip();
        return text.codePointCount(0, text.length()) <= MAX_NOTE ? text
                : text.substring(0, text.offsetByCodePoints(0, MAX_NOTE - 1)).stripTrailing() + "…";
    }

    /** Takes nothing but HTTP 200, and hangs up as soon as the answer is too large. */
    private static final class LimitedBody implements HttpResponse.BodySubscriber<byte[]> {
        private final CompletableFuture<byte[]> body = new CompletableFuture<>();
        private final byte[] bytes = new byte[MAX_ANSWER];
        private final int status;
        private int length;
        private Flow.Subscription subscription;

        LimitedBody(int status) {
            this.status = status;
        }

        @Override
        public CompletionStage<byte[]> getBody() {
            return body;
        }

        @Override
        public void onSubscribe(Flow.Subscription subscription) {
            this.subscription = subscription;
            if (status != 200) {
                give(new IOException("HTTP " + status));
            } else {
                subscription.request(Long.MAX_VALUE);
            }
        }

        @Override
        public void onNext(List<ByteBuffer> parts) {
            for (ByteBuffer part : parts) {
                int size = part.remaining();
                if (body.isDone()) {
                    return;
                }
                if (size > MAX_ANSWER - length) {
                    give(new IOException("too large"));
                    return;
                }
                part.get(bytes, length, size);
                length += size;
            }
        }

        private void give(IOException error) {
            subscription.cancel();
            body.completeExceptionally(error);
        }

        @Override
        public void onError(Throwable error) {
            body.completeExceptionally(error);
        }

        @Override
        public void onComplete() {
            body.complete(Arrays.copyOf(bytes, length));
        }
    }
}
