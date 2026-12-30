package com.acme.clipcascade.controller;

import java.io.IOException;
import java.time.Duration;
import java.util.HashMap;
import java.util.Map;
import java.util.function.Predicate;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.acme.clipcascade.config.Allowance;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.service.AccountKeyService;
import com.acme.clipcascade.service.AccountKeyService.Box;
import com.acme.clipcascade.service.AccountKeys;
import com.acme.clipcascade.service.AccountKeys.Account;
import com.acme.clipcascade.utils.IpAddressResolver;
import com.acme.clipcascade.utils.KeyForms;
import com.acme.clipcascade.utils.KeyForms.Settings;
import com.fasterxml.jackson.databind.JsonNode;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;

/** The key of an account that only its devices know, see docs/v1/KEYS.md, section 4. */
@RestController
public class AccountKeyController {

    private static final Logger logger = LoggerFactory.getLogger(AccountKeyController.class);
    private static final int ASKS_A_MINUTE = 60;

    private final AccountKeys accounts;
    private final AccountKeyService keys;
    private final IpAddressResolver ipAddressResolver;
    private final boolean newAccounts;
    private final Allowance asks = new Allowance(ASKS_A_MINUTE, Duration.ofMinutes(1), () -> System.nanoTime() / 1_000_000);

    public AccountKeyController(AccountKeys accounts, AccountKeyService keys, IpAddressResolver ipAddressResolver,
            @Value("${app.keys.new-accounts:false}") boolean newAccounts) {
        this.accounts = accounts;
        this.keys = keys;
        this.ipAddressResolver = ipAddressResolver;
        this.newAccounts = newAccounts;
    }

    /* ---- For everybody. SecurityConfiguration sees to it that these leave no session behind. ---- */

    @GetMapping("/sign-in-parameters")
    public ResponseEntity<Map<String, Object>> parameters(@RequestParam(defaultValue = "") String username,
            HttpServletRequest request) {
        count(request);
        Settings settings = accounts.settingsFor(username.trim()); // As the sign-in does.
        return answer(settings == null ? Map.of("v", 1)
                : Map.of("v", 2, "salt", settings.salt(), "rounds", settings.rounds()));
    }

    /** What the page has to send for a new account. */
    @GetMapping("/sign-in-parameters/new-account")
    public ResponseEntity<Map<String, Object>> parametersForNewAccount(HttpServletRequest request) {
        count(request);
        return answer(newAccounts ? Map.of("v", 2, "rounds", KeyForms.ROUNDS) : Map.of("v", 1));
    }

    private void count(HttpServletRequest request) {
        String address = ipAddressResolver.limitKey(request);
        if (asks.left(address, 1) < 1) {
            throw Refused.waitFor(1);
        }
        asks.spend(address, 1, 1);
    }

    /* ---- For a signed-in device ---- */

    @GetMapping("/account-protection")
    public ResponseEntity<Map<String, Object>> protection(@AuthenticationPrincipal UserPrincipal user) {
        Account account = accounts.find(user.getUsername());
        Map<String, Object> answer = new HashMap<>(); // The other maps take no null.
        answer.put("v", account.moved() ? 2 : 1);
        answer.put("keyId", account.moved() ? account.own().keyId() : null);
        return answer(answer);
    }

    @PostMapping("/account-key/open")
    public ResponseEntity<Box> open(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            HttpServletRequest request) {
        String proof = text(read(request), "proof", KeyForms::isProof);
        return answer(keys.open(user.getUsername(), login, proof));
    }

    @PostMapping("/account-key")
    public ResponseEntity<Void> putKey(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            HttpServletRequest request) {
        JsonNode body = read(request);
        String replaces = body.path("replaces").isNull() ? null : text(body, "replaces", KeyForms::isKeyId);
        keys.putKey(user.getUsername(), login, text(body, "proof", KeyForms::isProof), replaces,
                text(body, "keyId", KeyForms::isKeyId), text(body, "wrapped", KeyForms::isWrapped));
        return ResponseEntity.noContent().build();
    }

    @PostMapping("/account-key/move")
    public ResponseEntity<Void> move(@AuthenticationPrincipal UserPrincipal user, HttpSession login,
            HttpServletRequest request) {
        JsonNode body = read(request);
        keys.move(user.getUsername(), login, text(body, "currentPassword", KeyForms::isFastForm), settings(body),
                text(body, "proof", KeyForms::isProof), text(body, "keyId", KeyForms::isKeyId),
                text(body, "wrapped", KeyForms::isWrapped));
        return ResponseEntity.noContent().build();
    }

    /* ---- */

    private static <T> ResponseEntity<T> answer(T body) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(body);
    }

    private static JsonNode read(HttpServletRequest request) {
        try {
            return SmallBody.read(request);
        } catch (IOException e) {
            throw Refused.badSettings();
        }
    }

    static String text(JsonNode body, String field, Predicate<String> isRight) {
        String value = body.path(field).textValue(); // Null for everything but a string.
        if (!isRight.test(value)) {
            throw Refused.badSettings();
        }
        return value;
    }

    /** salt and rounds, which stand beside a new password. */
    static Settings settings(JsonNode body) {
        JsonNode rounds = body.path("rounds");
        if (!rounds.isInt() || !KeyForms.areRounds(rounds.intValue())) {
            throw Refused.badSettings();
        }
        return new Settings(text(body, "salt", KeyForms::isSalt), rounds.intValue());
    }

    @ExceptionHandler
    public ResponseEntity<Map<String, Object>> refused(Refused refused) {
        return RefusedAnswers.answer(refused);
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<Void> failed(Exception ex) {
        // Without the text of the error, which could quote what was sent.
        logger.error("A request about the key of an account failed ({})", ex.getClass().getName());
        return ResponseEntity.internalServerError().build();
    }
}
