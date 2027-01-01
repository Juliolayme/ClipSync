package com.acme.clipcascade.controller;

import java.io.IOException;
import java.security.Principal;
import java.util.Collections;
import java.awt.image.BufferedImage;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;

import javax.imageio.ImageIO;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.http.HttpStatus;
import org.springframework.messaging.handler.annotation.MessageMapping;
import org.springframework.messaging.simp.SimpMessageHeaderAccessor;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.GrantedAuthority;
import org.springframework.security.core.annotation.AuthenticationPrincipal;

import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.constants.RoleConstants;
import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.model.ClipboardData;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.model.UserPrincipal;
import com.acme.clipcascade.model.Users;
import com.acme.clipcascade.service.AccountKeyService;
import com.acme.clipcascade.service.AccountKeys;
import com.acme.clipcascade.service.BruteForceProtectionService;
import com.acme.clipcascade.service.CaptchaService;
import com.acme.clipcascade.service.DiscoveryService;
import com.acme.clipcascade.service.DonationService;
import com.acme.clipcascade.service.FacadeUserService;
import com.acme.clipcascade.service.HeldFiles;
import com.acme.clipcascade.service.HeldLinks;
import com.acme.clipcascade.service.SessionService;
import com.acme.clipcascade.service.UpdateCheckService;
import com.acme.clipcascade.service.UserInfoService;
import com.acme.clipcascade.service.UserService;
import com.acme.clipcascade.service.OnlineUsersService;
import com.acme.clipcascade.service.P2SDeliveryService;
import com.acme.clipcascade.service.PasswordChangeRateLimiter;
import com.acme.clipcascade.service.WebSocketStatsService;
import com.acme.clipcascade.utils.KeyForms;
import com.acme.clipcascade.utils.KeyForms.Settings;
import com.acme.clipcascade.utils.ResponseEntityUtil;
import com.acme.clipcascade.utils.TimeUtility;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.IntNode;
import com.fasterxml.jackson.databind.node.JsonNodeFactory;
import com.fasterxml.jackson.databind.node.NullNode;

import jakarta.annotation.Nullable;
import jakarta.annotation.PostConstruct;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;
import jakarta.transaction.Transactional;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseBody;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.bind.annotation.PutMapping;

@Controller
public class ClipCascadeController {

    private static final Logger log = LoggerFactory.getLogger(ClipCascadeController.class);

    private final ClipCascadeProperties clipCascadeProperties;
    private final UserService userService;
    private final UserInfoService userInfoService;
    private final SessionService sessionService;
    private final FacadeUserService facadeUserService;
    private final P2SDeliveryService p2sDelivery;
    private final CaptchaService captchaService;
    private final BruteForceProtectionService bruteForceProtectionService;
    private final WebSocketStatsService webSocketStatsService;
    private final OnlineUsersService onlineUsersService;
    private final DonationService donationService;
    private final PasswordChangeRateLimiter passwordChangeRateLimiter;
    private final UpdateCheckService updateCheckService;
    private final AccountKeys accountKeys;
    private final AccountKeyService accountKeyService;
    private final DiscoveryService discoveryService;
    private final HeldFiles heldFiles;
    private final HeldLinks heldLinks;
    private final boolean newAccountsHaveKeys;

    public ClipCascadeController(
            ClipCascadeProperties clipCascadeProperties,
            FacadeUserService facadeUserService,
            UserService userService,
            @Nullable P2SDeliveryService p2sDelivery,
            CaptchaService captchaService,
            UserInfoService userInfoService,
            SessionService sessionService,
            BruteForceProtectionService bruteForceProtectionService,
            WebSocketStatsService webSocketStatsService,
            OnlineUsersService onlineUsersService,
            DonationService donationService,
            PasswordChangeRateLimiter passwordChangeRateLimiter,
            UpdateCheckService updateCheckService,
            AccountKeys accountKeys,
            AccountKeyService accountKeyService,
            DiscoveryService discoveryService,
            HeldFiles heldFiles,
            HeldLinks heldLinks,
            @Value("${app.keys.new-accounts:false}") boolean newAccountsHaveKeys) {

        this.clipCascadeProperties = clipCascadeProperties;
        this.facadeUserService = facadeUserService;
        this.userService = userService;
        this.p2sDelivery = p2sDelivery;
        this.captchaService = captchaService;
        this.userInfoService = userInfoService;
        this.sessionService = sessionService;
        this.bruteForceProtectionService = bruteForceProtectionService;
        this.webSocketStatsService = webSocketStatsService;
        this.onlineUsersService = onlineUsersService;
        this.donationService = donationService;
        this.passwordChangeRateLimiter = passwordChangeRateLimiter;
        this.updateCheckService = updateCheckService;
        this.accountKeys = accountKeys;
        this.accountKeyService = accountKeyService;
        this.discoveryService = discoveryService;
        this.heldFiles = heldFiles;
        this.heldLinks = heldLinks;
        this.newAccountsHaveKeys = newAccountsHaveKeys;
    }

    @PostConstruct
    @Transactional
    public void initializeDatabase() {
        // insert default admin user if table is empty
        facadeUserService.insertDefaultAdminUserIfEmpty();

        // make sure only one admin user exists
        Users adminUser = userService.verifyAdminExistence();

        // Warn on every startup if a legacy database still uses the default admin password
        if (userService.usesDefaultAdminPassword(adminUser.getUsername())) {
            log.warn("SECURITY WARNING: Admin account '{}' is still using the legacy default password. "
                    + "All /admin/** endpoints (except /admin/default-password-status) are blocked until "
                    + "the admin password is changed via /update-password. Clipboard sync remains available.",
                    adminUser.getUsername());
        }

        accountKeys.removeLeftovers();

        // delete inactive users except admin
        facadeUserService.deleteInactiveUsers(sessionService, Collections.singleton(adminUser));

        // delete users which are marked for deletion
        userInfoService.purgeDeletedUsers();

        // initialize donation url
        donationService.initializeDonationUrl();
    }

    @GetMapping("/login")
    public String login(Model model, @RequestParam(required = false) String locked) {
        // Set by SignInFailureHandler. Anything but a small number is ignored.
        model.addAttribute("lockMinutes", locked != null && locked.matches("[1-9]\\d{0,5}") ? locked : null);
        model.addAttribute("signupEnabled", clipCascadeProperties.isSignupEnabled());
        model.addAttribute("donationsEnabled", clipCascadeProperties.isDonationsEnabled());
        model.addAttribute("shareEnabled", clipCascadeProperties.isShareEnabled());
        return "login"; // login.html
    }

    /** Opened by scanning the code of a computer. The page itself reads what follows the # in its address. */
    @GetMapping("/link")
    public String link(Model model) {
        model.addAttribute("shareEnabled", clipCascadeProperties.isShareEnabled());
        return "link"; // link.html
    }

    @GetMapping("/signup")
    public String signup() {
        if (clipCascadeProperties.isSignupEnabled()) {
            return "signup"; // signup.html
        } else {
            return "redirect:/"; // Redirect to the home page
        }
    }

    @GetMapping("/help")
    public String help() {
        return "redirect:" + ServerConstants.HELP_URL;
    }

    @GetMapping("/donate")
    public String donate() {
        if (clipCascadeProperties.isDonationsEnabled()) {
            return "redirect:" + donationService.getDonationUrl();
        } else {
            return "redirect:/";
        }
    }

    @GetMapping("/logout")
    public String logout() {
        return "logout"; // logout.html
    }

    @GetMapping("/admin/advance")
    public String advance(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {
        return userPrincipal.isAdmin() ? "redirect:/#advanced" : "redirect:/";
    }

    @GetMapping("/admin/advance/fragment")
    public String advanceFragment(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            Model model) {
        if (!userPrincipal.isAdmin()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        }
        model.addAttribute("envVariables", clipCascadeProperties);
        model.addAttribute("shareEnabled", clipCascadeProperties.isShareEnabled());
        model.addAttribute("heldEnabled", heldFiles.accountBytes() > 0);
        model.addAttribute("linksEnabled", heldLinks.isOn());
        model.addAttribute("discovery", discoveryService.state().name());
        return "advance :: tools";
    }

    /**
     * Handles private messages sent to specific users over WebSocket.
     *
     * Clients send messages to "/app/cliptext" (application-level destination).
     * The server sends responses to "/user/{sessionId}/queue/cliptext"
     * (user-specific queue).
     */
    @MessageMapping("/cliptext")
    public void sendPrivateMessage(
            Principal principal,
            ClipboardData clipboardData,
            SimpMessageHeaderAccessor headers) {

        if (clipCascadeProperties.isP2pEnabled()) {
            return;
        }
        if (clipboardData == null || clipboardData.getPayload() == null) {
            throw new IllegalArgumentException("Clipboard payload cannot be null");
        }

        // Extract the custom UserPrincipal object from the Principal
        UserPrincipal userPrincipal = (UserPrincipal) ((UsernamePasswordAuthenticationToken) principal)
                .getPrincipal();

        // Such an account has nothing readable, and nothing in the older form.
        if (accountKeys.isMoved(userPrincipal.getUsername())) {
            log.debug("Dropped a message in the older form for an account with its own key");
            return;
        }

        String payload = clipboardData.getPayload();
        String type = (clipboardData.getType() == null) ? "text" : clipboardData.getType();
        if (!Set.of("text", "image", "files").contains(type)) {
            throw new IllegalArgumentException("Unsupported clipboard content type");
        }

        // Enforce actual payload size before fan-out, even when metadata is absent or falsified.
        long maxAllowed = clipCascadeProperties.getMaxMessageSizeInBytes();
        long maxWirePayload = clipCascadeProperties.getOverheadMaxMessageSizeInBytes();
        long payloadUtf8Bytes = payload.getBytes(java.nio.charset.StandardCharsets.UTF_8).length;
        if (maxWirePayload > 0 && payloadUtf8Bytes > maxWirePayload) {
            throw new IllegalArgumentException("Legacy clipboard payload exceeds maximum wire size");
        }
        long estimatedActualBytes = P2SDeliveryService.estimateLegacyPayloadBytes(payload, type);
        if (maxAllowed >= 0 && estimatedActualBytes > maxAllowed) {
            throw new IllegalArgumentException("Legacy clipboard payload exceeds maximum allowed size");
        }

        // Never forward arbitrary client metadata; construct a fresh map containing only a valid integral contentSizeBytes.
        Map<String, Object> sanitizedMetadata = new HashMap<>();
        Map<String, Object> incomingMeta = clipboardData.getMetadata();
        if (incomingMeta != null) {
            Object rawSize = incomingMeta.get("contentSizeBytes");
            if (rawSize instanceof Byte || rawSize instanceof Short || rawSize instanceof Integer
                    || rawSize instanceof Long || rawSize instanceof java.math.BigInteger) {
                try {
                    long parsedSize = new java.math.BigInteger(rawSize.toString()).longValueExact();
                    if (parsedSize >= 0L && parsedSize <= ((1L << 53) - 1)) {
                        sanitizedMetadata.put("contentSizeBytes", parsedSize);
                    }
                } catch (ArithmeticException ignored) {}
            }
        }

        // Prepare a message object with the received payload, type and sanitized metadata
        // Default type is "text" if none is specified
        ClipboardData messageToSend = new ClipboardData(
                payload,
                type,
                sanitizedMetadata);

        p2sDelivery.send(userPrincipal.getUsername(), messageToSend, headers);
    }

    @GetMapping("/captcha")
    public void getCaptcha(
            HttpServletResponse response,
            HttpSession session) throws IOException {

        if (!clipCascadeProperties.isSignupEnabled())
            return;

        // Generate captcha and store answer in session
        BufferedImage captchaImage = captchaService.generateCaptcha(
                200,
                50,
                5,
                6,
                session,
                ServerConstants.CAPTCHA_SESSION_ID,
                ServerConstants.CAPTCHA_CASE_SENSITIVE);

        // Set the response headers
        response.setContentType("image/png");

        // Write the image to the response output stream
        ImageIO.write(captchaImage, "PNG", response.getOutputStream());
    }

    @GetMapping("/health")
    public ResponseEntity<String> health() {
        return ResponseEntityUtil.executeWithResponse(() -> "OK");
    }

    @GetMapping("/ping")
    public ResponseEntity<?> ping() {
        return ResponseEntityUtil.executeWithResponse(() -> "pong");
    }

    @GetMapping("/donation-status")
    public ResponseEntity<?> getDonationStatus() {
        return ResponseEntityUtil.executeWithResponse(() -> {
            if (clipCascadeProperties.isDonationsEnabled()) {
                return Collections.singletonMap("enabled", true);
            } else {
                return Collections.singletonMap("enabled", false);
            }
        });
    }

    @GetMapping("/server-mode")
    public ResponseEntity<?> serverMode() {
        return ResponseEntityUtil.executeWithResponse(() -> {
            if (clipCascadeProperties.isP2pEnabled()) {
                return Collections.singletonMap("mode", "P2P");
            } else {
                return Collections.singletonMap("mode", "P2S");
            }
        });
    }

    @GetMapping("/stun-url")
    public ResponseEntity<?> getStunUrl() {
        return ResponseEntityUtil.executeWithResponse(() -> {
            if (clipCascadeProperties.isP2pEnabled()) {
                return Collections.singletonMap("url", clipCascadeProperties.getP2pStunUrl());
            } else {
                return Collections.singletonMap("url", "");
            }
        });
    }

    @GetMapping("/csrf-token")
    public ResponseEntity<?> getCsrfToken(HttpServletRequest request) {
        // Get the CSRF token from the request
        return ResponseEntityUtil.executeWithResponse(
                () -> (CsrfToken) request.getAttribute("_csrf"));
    }

    @GetMapping("/max-size")
    public ResponseEntity<?> getMaxSizeAllowed() {
        return ResponseEntityUtil.executeWithResponse(
                () -> Collections.singletonMap("maxsize",
                        clipCascadeProperties.getMaxMessageSizeInBytes()));
    }

    @GetMapping("/max-message-size")
    public ResponseEntity<?> getMaxMessageSizeLimit() {
        return ResponseEntityUtil.executeWithResponse(
                () -> Collections.singletonMap("maxmessagesize",
                        clipCascadeProperties.getMaxMessageSizeInMiB()));
    }

    @GetMapping("/whoami")
    public ResponseEntity<?> whoami(@AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.executeWithResponse(() -> {
            Map<String, String> response = new HashMap<>();
            response.put("username", userPrincipal.getUsername());
            response.put("role", userPrincipal
                    .getAuthorities()
                    .stream()
                    .findFirst()
                    .map(GrantedAuthority::getAuthority)
                    .orElse(""));
            return response;
        });
    }

    @GetMapping("/admin/default-password-status")
    public ResponseEntity<?> defaultPasswordStatus(
            @AuthenticationPrincipal UserPrincipal userPrincipal, HttpSession session) {
        if (!userPrincipal.isAdmin()) {
            return ResponseEntity.status(403).build();
        }

        boolean usingDefaultPassword = userService.usesDefaultAdminPassword(userPrincipal.getUsername());
        boolean showPrompt = usingDefaultPassword
                && session.getAttribute(ServerConstants.DEFAULT_PASSWORD_PROMPT_SHOWN) == null;
        if (showPrompt) {
            session.setAttribute(ServerConstants.DEFAULT_PASSWORD_PROMPT_SHOWN, true);
        }
        return ResponseEntity.ok().header("Cache-Control", "no-store")
                .body(Map.of("usingDefaultPassword", usingDefaultPassword, "showPrompt", showPrompt));
    }

    @GetMapping("/validate-session")
    public ResponseEntity<?> validateSession() {
        return ResponseEntityUtil.executeWithResponse(() -> "OK");
    }

    @GetMapping("/server-version")
    public ResponseEntity<?> getServerVersion() {
        return ResponseEntityUtil.executeWithResponse(
                () -> Collections.singletonMap("version", ServerConstants.APP_VERSION));
    }

    @GetMapping("/admin/server-version")
    public ResponseEntity<?> getServerVersion(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                this::getServerVersion,
                "Forbidden");
    }

    /** Whether a newer version is out. Asks the project's page at most once a day, see UpdateCheckService. */
    @GetMapping("/latest-server-version")
    public ResponseEntity<Map<String, Object>> getLatestServerVersion() {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(updateCheckService.look());
    }

    @GetMapping("/admin/latest-server-version")
    public ResponseEntity<?> getLatestServerVersion(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {
        return userPrincipal.isAdmin() ? getLatestServerVersion() : ResponseEntity.badRequest().body("Forbidden");
    }

    /** "Check now". */
    @PostMapping("/admin/latest-server-version")
    public ResponseEntity<Map<String, Object>> checkServerVersionNow(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {
        return userPrincipal.isAdmin() ? ResponseEntity.ok(updateCheckService.checkNow())
                : ResponseEntity.status(HttpStatus.FORBIDDEN).build();
    }

    @GetMapping("/admin/websocket-stats")
    public ResponseEntity<?> getWebSocketStats(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil
                        .executeWithResponse(() -> webSocketStatsService.getWebSocketStats()),
                "Forbidden");
    }

    @GetMapping("/admin/online-users")
    public ResponseEntity<?> getOnlineUsers(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil
                        .executeWithResponse(() -> onlineUsersService.getOnlineUsers()),
                "Forbidden");
    }

    @GetMapping("/admin/all-users")
    public ResponseEntity<?> getAllUsers(@AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(() -> userService.getAllUsers()),
                "Forbidden");
    }

    @GetMapping("/admin/users")
    public ResponseEntity<?> getUsers(@AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil
                        .executeWithResponse(() -> userService.getUsers(RoleConstants.USER)),
                "Forbidden");
    }

    @GetMapping("/admin/user-details")
    public ResponseEntity<?> getUserDetails(@AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(
                        () -> userInfoService.getAllUserDetails()),
                "Forbidden");
    }

    @GetMapping("/admin/user-details/page")
    public ResponseEntity<?> getUserDetailsPage(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "10") int size,
            @RequestParam(required = false) String sort,
            @RequestParam(required = false) String direction,
            @RequestParam(required = false) String search) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(
                        () -> facadeUserService.getUserDetailsPage(
                                page, size, sort, direction, search)),
                "Forbidden");
    }

    @GetMapping("/admin/online-users/page")
    public ResponseEntity<?> getOnlineUsersPage(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "10") int size,
            @RequestParam(required = false) String sort,
            @RequestParam(required = false) String direction,
            @RequestParam(required = false) String search) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(
                        () -> onlineUsersService.getOnlineUsersPage(
                                page, size, sort, direction, search)),
                "Forbidden");
    }

    @GetMapping("/admin/bfa-snapshot/page")
    public ResponseEntity<?> getBfaSnapshotPage(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "10") int size,
            @RequestParam(required = false) String sort,
            @RequestParam(required = false) String direction,
            @RequestParam(required = false) String search) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(
                        () -> bruteForceProtectionService.getTrackerPage(
                                page, size, sort, direction, search)),
                "Forbidden");
    }

    @GetMapping("/admin/users/page")
    public ResponseEntity<?> getUsersPage(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "10") int size,
            @RequestParam(required = false) String sort,
            @RequestParam(required = false) String direction,
            @RequestParam(required = false) String search) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(
                        () -> userService.getUsersPage(
                                RoleConstants.USER, page, size, sort, direction, search)),
                "Forbidden");
    }

    @GetMapping("/admin/bfa-snapshot-file")
    @ResponseBody
    public byte[] getBfaSnapshotFile(
            @AuthenticationPrincipal UserPrincipal userPrincipal) throws JsonProcessingException {

        if (!userPrincipal.isAdmin()) {
            return null;
        }

        return bruteForceProtectionService.getTrackerFile();
    }

    @GetMapping("/admin/bfa-snapshot")
    public ResponseEntity<?> getBfaSnapshot(@AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(
                        () -> bruteForceProtectionService.getTracker()),
                "Forbidden");
    }

    @GetMapping("/admin/server-time")
    public ResponseEntity<?> getServerTime(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.executeWithResponse(
                        () -> "Epoch time: " + TimeUtility.getCurrentTimeInSeconds()),
                "Forbidden");
    }

    @PostMapping("/signup")
    @Transactional
    public ResponseEntity<String> signup(
            HttpSession session,
            String username,
            String password,
            String captchaInput,
            String salt,
            String rounds) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                clipCascadeProperties.isSignupEnabled(),
                () ->

                ResponseEntityUtil.conditionalExecuteOrError(
                        captchaService.validateCaptcha(
                                captchaInput,
                                ServerConstants.CAPTCHA_CASE_SENSITIVE,
                                session,
                                ServerConstants.CAPTCHA_SESSION_ID),
                        () ->

                        ResponseEntityUtil.buildResponse(
                                facadeUserService.registerUser(
                                        new Users(
                                                username,
                                                password,
                                                RoleConstants.USER),
                                        settingsOfNewAccount(password, salt == null && rounds == null ? null
                                                : JsonNodeFactory.instance.objectNode().put("salt", salt)
                                                        .set("rounds", wholeNumber(rounds)))) != null,
                                "User registered successfully",
                                "Invalid user or password")

                        ,
                        "Captcha validation failed")

                ,
                "Signup is disabled");
    }

    @DeleteMapping("/admin/delete-user")
    @Transactional
    public ResponseEntity<String> deleteUser(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestBody Map<String, String> payload) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.conditionalExecuteOrError(
                        userService.isNonAdminUser(payload.get("username")),
                        () -> ResponseEntityUtil.buildResponse(
                                facadeUserService.deleteUser(payload.get("username"),
                                        sessionService),
                                "User deleted successfully",
                                "Invalid user or deletion failed"),
                        "admin user cannot be deleted"),
                "Forbidden");
    }

    @DeleteMapping("/admin/logout-all-sessions")
    public ResponseEntity<String> logoutAllUserSessions(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {
        if (!userPrincipal.isAdmin()) {
            return ResponseEntity.status(403).body("Forbidden");
        }
        return ResponseEntityUtil.executeWithResponse(sessionService::logoutAllUsers);
    }

    @DeleteMapping("/admin/logout-user-session")
    public ResponseEntity<String> logoutUserSession(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestBody Map<String, String> payload) {

        if (!userPrincipal.isAdmin()) {
            return ResponseEntity.status(403).body("Forbidden");
        }
        return ResponseEntityUtil.executeWithResponse(
                () -> sessionService.logoutAllSessions(payload.get("username")));
    }

    @DeleteMapping("/logout-session")
    public ResponseEntity<String> logoutSession(
            @AuthenticationPrincipal UserPrincipal userPrincipal) {

        return ResponseEntityUtil.executeWithResponse(
                () -> sessionService.logoutAllSessions(userPrincipal.getUsername()));
    }

    @PutMapping("/admin/toggle-user-status")
    @Transactional
    public ResponseEntity<String> toggleUserStatus(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestBody Map<String, String> payload) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> {
                    boolean enabled = Boolean.parseBoolean(payload.get("enabled"));
                    return ResponseEntityUtil.buildResponse(
                            facadeUserService.updateUserStatus(
                                    payload.get("username"),
                                    enabled,
                                    sessionService) != null,
                            enabled ? "User enabled successfully"
                                    : "User disabled successfully",
                            "Invalid user or operation failed");
                },
                "Forbidden");
    }

    @PostMapping("/admin/register-user")
    @Transactional
    public ResponseEntity<String> registerNewUser(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestBody JsonNode body) {

        Users user = new Users(body.path("username").textValue(), body.path("password").textValue(),
                body.path("role").asText(), body.path("enabled").asBoolean(true));

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.conditionalExecuteOrError(
                        !user.getRole().equals(RoleConstants.ADMIN),
                        () -> ResponseEntityUtil.buildResponse(
                                facadeUserService.registerUser(user,
                                        settingsOfNewAccount(user.getPassword(), body)) != null,
                                "User registered successfully",
                                "User already exists or invalid user"),
                        "Role must be user"),
                "Forbidden");
    }

    private static final Set<String> SETTINGS = Set.of("salt", "rounds");

    /** Whether the page has sent a password in the form for an account with its own key, see docs/v1/KEYS.md, section 4. */
    private static boolean hasSettings(JsonNode body) {
        return SETTINGS.stream().anyMatch(body::hasNonNull);
    }

    /** Null for an account that starts as before. */
    private Settings settingsOfNewAccount(String password, JsonNode body) {
        if (body == null || !hasSettings(body)) {
            return null;
        }
        if (!newAccountsHaveKeys) {
            throw Refused.reloadPage();
        }
        if (!KeyForms.isProof(password)) {
            throw Refused.badSettings();
        }
        return AccountKeyController.settings(body);
    }

    private static JsonNode wholeNumber(String text) {
        return text != null && text.matches("[1-9]\\d{0,8}") ? IntNode.valueOf(Integer.parseInt(text)) : NullNode.instance;
    }

    /** Not in one transaction: with an account that has its own key, the change comes first and then the logins end. */
    @PutMapping("/update-password")
    public ResponseEntity<String> updatePassword(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            HttpSession login,
            @RequestBody JsonNode payload) {

        String username = userPrincipal.getUsername();
        if (hasSettings(payload)) {
            accountKeyService.changePassword(username, login,
                    AccountKeyController.text(payload, "currentPassword", KeyForms::isProof),
                    AccountKeyController.settings(payload),
                    AccountKeyController.text(payload, "newPassword", KeyForms::isProof));
            return ResponseEntity.ok("Password updated successfully");
        }
        accountKeyService.refuseFastForm(username);

        String limitKey = PasswordChangeRateLimiter.keyOf(login);
        if (!passwordChangeRateLimiter.tryAcquire(limitKey)) {
            return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
                    .body("Too many failed password change attempts. Please try again later.");
        }

        String currentPassword = payload.path("currentPassword").textValue();
        String newPassword = payload.path("newPassword").textValue();

        if (currentPassword == null || currentPassword.isEmpty()
                || !userService.verifyPassword(username, currentPassword)) {
            if (passwordChangeRateLimiter.isRateLimited(limitKey)) {
                return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
                        .body("Too many failed password change attempts. Please try again later.");
            }
            return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                    .body("Current password is incorrect");
        }

        passwordChangeRateLimiter.reset(limitKey);

        Users updated = facadeUserService.updatePassword(username, newPassword, sessionService);
        if (updated == null) {
            return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                    .body("Invalid user or password");
        }

        return ResponseEntity.ok("Password updated successfully");
    }

    @PutMapping("/admin/update-user-password")
    public ResponseEntity<String> updateUserPassword(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestBody JsonNode payload) {

        if (!userPrincipal.isAdmin()) {
            return ResponseEntity.status(HttpStatus.FORBIDDEN).body("Forbidden");
        }

        String targetUsername = payload.path("username").textValue();
        if (targetUsername != null
                && targetUsername.trim().equalsIgnoreCase(userPrincipal.getUsername())) {
            return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                    .body("Admins must use /update-password to change their own password");
        }

        String newPassword = payload.path("newPassword").textValue();
        boolean updated;
        if (hasSettings(payload)) {
            updated = accountKeyService.setPassword(targetUsername, AccountKeyController.settings(payload),
                    AccountKeyController.text(payload, "newPassword", KeyForms::isProof));
        } else {
            accountKeyService.refuseFastForm(targetUsername);
            updated = facadeUserService.updatePassword(targetUsername, newPassword, sessionService) != null;
        }
        return ResponseEntityUtil.buildResponse(
                updated,
                "Password updated successfully",
                "Invalid user or password");
    }

    @PutMapping("/admin/update-username")
    @Transactional
    public ResponseEntity<String> updateUsername(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestBody Map<String, String> payload) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.buildResponse(
                        facadeUserService.updateUsername(
                                payload.get("oldUsername"),
                                payload.get("newUsername"),
                                userPrincipal.getUsername(),
                                sessionService) != null,
                        "Username updated successfully",
                        "Invalid user or username"),
                "Forbidden");
    }

    @PutMapping("/admin/unlock-user")
    @Transactional
    public ResponseEntity<String> unlockUser(
            @AuthenticationPrincipal UserPrincipal userPrincipal,
            @RequestBody Map<String, String> payload) {

        return ResponseEntityUtil.conditionalExecuteOrError(
                userPrincipal.isAdmin(),
                () -> ResponseEntityUtil.buildResponse(
                        bruteForceProtectionService
                                .unlockUser(payload.get("username")) != null,
                        "User unlocked successfully",
                        "Invalid user or operation failed"),
                "Forbidden");
    }

}
