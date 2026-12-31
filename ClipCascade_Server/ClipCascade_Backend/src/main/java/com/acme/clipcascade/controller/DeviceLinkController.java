package com.acme.clipcascade.controller;

import java.io.IOException;
import java.util.Base64;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.config.LinkSignIn;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.DeviceLinkService;
import com.acme.clipcascade.service.DeviceLinkService.Claim;
import com.acme.clipcascade.service.DeviceLinkService.Finish;
import com.acme.clipcascade.service.DeviceLinkService.SignIn;
import com.acme.clipcascade.service.DeviceLinkService.State;
import com.acme.clipcascade.service.DeviceLinkService.Status;
import com.acme.clipcascade.service.PasswordChangeRateLimiter;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.databind.JsonNode;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;

/**
 * Lets a phone sign in with a code shown on a signed-in computer, see docs/v1/LINK.md. The phone's three
 * requests, claim, finish and leave, are public. SecurityConfiguration keeps web pages away from them.
 */
@RestController
@RequestMapping("/device-links")
public class DeviceLinkController {

    private static final Logger logger = LoggerFactory.getLogger(DeviceLinkController.class);

    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record LinkStatus(String state, String name, String kind, String number, String publicKey, String reason) {
    }

    /** Answered with its status alone. Spring's own errors would lead to the error page and could quote the body. */
    private static final class UnusableRequest extends RuntimeException {
        private final HttpStatus status;

        private UnusableRequest(HttpStatus status) {
            super(null, null, false, false);
            this.status = status;
        }
    }

    private final DeviceLinkService links;
    private final LinkSignIn linkSignIn;

    public DeviceLinkController(DeviceLinkService links, LinkSignIn linkSignIn) {
        this.links = links;
        this.linkSignIn = linkSignIn;
    }

    @GetMapping
    public Map<String, Object> version() {
        return Map.of("version", DeviceLinkService.VERSION, "contents", DeviceLinkService.CONTENTS);
    }

    @PostMapping
    public ResponseEntity<Map<String, Object>> create(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            HttpServletRequest request) {
        JsonNode body = read(request);
        int content = body.path("v").asInt(1);
        if (!DeviceLinkService.CONTENTS.contains(content) || content == 2 && body.has("box")) {
            throw new UnusableRequest(HttpStatus.BAD_REQUEST);
        }
        String id = links.create(user.getUsername(), login.getId(), PasswordChangeRateLimiter.keyOf(login),
                bytes(body, "verifier"), content == 2 ? null : box(body));
        return id == null ? ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS).build()
                : ResponseEntity.status(HttpStatus.CREATED)
                        .body(Map.of("id", id, "expiresInSeconds", DeviceLinkService.CLAIM_SECONDS));
    }

    @GetMapping("/{id}")
    public LinkStatus status(@PathVariable String id, HttpSession login) {
        Status status = links.status(id, login.getId());
        if (status.state() == State.LEFT) { // "gone" for every computer, and the reason for those that know it.
            return new LinkStatus("gone", null, null, null, null, "left");
        }
        // To the computer the phone is let in only once its session exists.
        State state = status.state() == State.SIGNING_IN ? State.APPROVED : status.state();
        return new LinkStatus(state.name().toLowerCase(Locale.ROOT), status.name(), status.kind(), status.number(),
                status.publicKey(), null);
    }

    @PostMapping("/{id}/approve")
    public ResponseEntity<Void> approve(@PathVariable String id, HttpSession login, HttpServletRequest request) {
        JsonNode body = read(request);
        boolean hasBox = body.has("box") || body.has("publicKey");
        boolean approved = links.approve(id, login.getId(), body.path("number").asText(),
                hasBox ? publicKey(body) : null, hasBox ? box(body) : null);
        return ResponseEntity.status(approved ? HttpStatus.NO_CONTENT : HttpStatus.CONFLICT).build();
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> end(@PathVariable String id, HttpSession login) {
        links.end(id, login.getId());
        return ResponseEntity.noContent().build();
    }

    @PostMapping("/{id}/claim")
    public ResponseEntity<Map<String, Object>> claim(@PathVariable String id, HttpServletRequest request) {
        JsonNode body = read(request);
        String kind = body.path("kind").asText();
        if (!FileShareWebSocketHandler.KINDS.contains(kind)) {
            throw new UnusableRequest(HttpStatus.BAD_REQUEST);
        }
        String name = FileShareWebSocketHandler.cleanName(body.path("name").asText());
        Claim claim = links.claim(id, bytes(body, "claimKey"), bytes(body, "ticket"), name.isEmpty() ? kind : name, kind,
                body.has("publicKey") ? publicKey(body) : null);
        return switch (claim.result()) {
            case CLAIMED -> ResponseEntity.ok(
                    Map.of("number", claim.number(), "expiresInSeconds", DeviceLinkService.APPROVE_SECONDS));
            case TAKEN -> ResponseEntity.status(HttpStatus.CONFLICT).build();
            // To an app up to 3.12.0 this means: this code cannot be read, update both apps.
            case WRONG_KEY, NEEDS_PUBLIC_KEY -> ResponseEntity.status(HttpStatus.FORBIDDEN).build();
            case GONE -> ResponseEntity.status(HttpStatus.GONE).build();
        };
    }

    /** Returns null when it has answered itself. */
    @PostMapping("/{id}/finish")
    public ResponseEntity<Map<String, String>> finish(@PathVariable String id, HttpServletRequest request,
            HttpServletResponse response) throws IOException {
        Finish finish = links.finish(id, bytes(read(request), "ticket"));
        if (finish.state() == State.CLAIMED) {
            return ResponseEntity.accepted().body(Map.of("state", "waiting"));
        }
        SignIn signIn = finish.signIn();
        UserPrincipal user = signIn == null ? null : linkSignIn.allowedUser(signIn.username(), signIn.loginId());
        if (user == null) {
            if (signIn != null) {
                links.failed(id);
            }
            return ResponseEntity.status(HttpStatus.GONE).build();
        }
        boolean done = false;
        try {
            linkSignIn.signIn(request, response, user, signIn.name(), signIn.kind(), signIn.countsAs());
            Map<String, String> found = new HashMap<>(Map.of("username", signIn.username(), "box", signIn.box()));
            if (signIn.publicKey() != null) {
                found.put("publicKey", signIn.publicKey());
            }
            byte[] answer = SmallBody.JSON.writeValueAsBytes(found);
            response.setContentType(MediaType.APPLICATION_JSON_VALUE);
            response.setContentLength(answer.length);
            response.getOutputStream().write(answer);
            response.flushBuffer(); // Only now is the session stored where signing out everywhere finds it.
            done = links.done(id);
        } finally {
            if (!done) {
                links.failed(id);
                HttpSession login = request.getSession(false);
                if (login != null) {
                    login.invalidate();
                }
            }
        }
        return null;
    }

    @PostMapping("/{id}/leave")
    public ResponseEntity<Void> leave(@PathVariable String id, HttpServletRequest request) {
        boolean left = links.leave(id, bytes(read(request), "ticket"));
        return ResponseEntity.status(left ? HttpStatus.NO_CONTENT : HttpStatus.GONE).build();
    }

    @ExceptionHandler
    public ResponseEntity<Void> unusable(UnusableRequest refused) {
        return ResponseEntity.status(refused.status).build();
    }

    /** The phone hung up. */
    @ExceptionHandler
    public ResponseEntity<Void> lost(IOException ex) {
        logger.debug("A phone went away while it was being let in");
        return ResponseEntity.internalServerError().build();
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<Void> failed(Exception ex) {
        logger.error("A request for a device link failed", ex);
        return ResponseEntity.internalServerError().build();
    }

    private static JsonNode read(HttpServletRequest request) {
        try {
            return SmallBody.read(request);
        } catch (SmallBody.TooLarge e) {
            throw new UnusableRequest(HttpStatus.PAYLOAD_TOO_LARGE);
        } catch (IOException e) {
            throw new UnusableRequest(HttpStatus.BAD_REQUEST);
        }
    }

    private static String box(JsonNode body) {
        return matching(body, "box", "[A-Za-z0-9_-]{38,}"); // At least the nonce and the tag.
    }

    /** 65 bytes that begin with 4. Whether it is on the curve is for the devices to see. */
    private static String publicKey(JsonNode body) {
        return matching(body, "publicKey", "B[A-P][A-Za-z0-9_-]{84}[AEIMQUYcgkosw048]");
    }

    private static String matching(JsonNode body, String field, String pattern) {
        String text = body.path(field).asText();
        if (!text.matches(pattern)) {
            throw new UnusableRequest(HttpStatus.BAD_REQUEST);
        }
        return text;
    }

    /** Exactly 32 bytes in base64url without padding. */
    private static byte[] bytes(JsonNode body, String field) {
        String text = body.path(field).asText();
        if (!text.matches("[A-Za-z0-9_-]{43}")) {
            throw new UnusableRequest(HttpStatus.BAD_REQUEST);
        }
        return Base64.getUrlDecoder().decode(text);
    }
}
