package com.acme.clipcascade.service;

import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.SocketException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.web.ServerProperties;
import org.springframework.boot.autoconfigure.web.ServerProperties.ForwardHeadersStrategy;
import org.springframework.boot.web.context.WebServerInitializedEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;

import com.acme.clipcascade.config.ClipCascadeProperties;
import com.acme.clipcascade.constants.ServerConstants;
import com.acme.clipcascade.utils.HomeNetwork;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;

import jakarta.annotation.PreDestroy;

/**
 * Lets apps in the same home network find this server and make sure that it is the one they know,
 * see docs/v1/GROUP3.md. Off by default, and never for a server on the Internet.
 */
@Service
public class DiscoveryService {

    static final int SHORTEST_QUESTION = 200;
    static final int LONGEST_QUESTION = 1024;
    static final int LONGEST_ANSWER = 1024;
    /** So that nobody can use this server to flood somebody else. */
    static final int TIMES_THE_QUESTION = 3;
    static final int ANSWERS_A_SECOND = 10;
    private static final long SECOND = 1_000_000_000L;
    private static final long LOOK_AT_NETWORKS_AFTER = 5 * SECOND;
    private static final int LONGEST_NAME = 40;

    private static final Logger log = LoggerFactory.getLogger(DiscoveryService.class);
    private static final ObjectMapper JSON = new ObjectMapper();

    public enum State {
        ON, OFF, BEHIND_PROXY, ONLY_THIS_COMPUTER,
        /** Its port is taken or its key cannot be used. The log says which. */
        FAILED
    }

    private final boolean enabled;
    private final State withoutIt; // Why this is off when it is.
    private final int discoveryPort;
    private final boolean https;
    private final ServerIdentity identity; // Null when this is off.
    private DatagramSocket socket;

    @Autowired
    public DiscoveryService(ClipCascadeProperties properties, ServerProperties server,
            @Value("${CC_TRUSTED_PROXIES:}") String trustedProxies) {
        discoveryPort = properties.getDiscoveryPort();
        https = server.getSsl() != null && server.getSsl().isEnabled();
        InetAddress only = server.getAddress();
        boolean reachable = only == null || !only.isLoopbackAddress();
        // Then visitors can come from anywhere, and this server only knows what the proxy says about them.
        boolean behindProxy = !trustedProxies.isBlank()
                || server.getForwardHeadersStrategy() != null && server.getForwardHeadersStrategy() != ForwardHeadersStrategy.NONE;
        if (properties.isDiscoveryEnabled() && behindProxy) {
            log.warn("Apps cannot find this server by themselves, because it is set up for a proxy");
        }
        withoutIt = behindProxy ? State.BEHIND_PROXY
                : !properties.isDiscoveryEnabled() ? State.OFF : !reachable ? State.ONLY_THIS_COMPUTER : State.FAILED;
        identity = properties.isDiscoveryEnabled() && reachable && !behindProxy
                ? identity(Path.of(properties.getServerKeyFile())) : null;
        enabled = identity != null;
    }

    private static ServerIdentity identity(Path file) {
        try {
            return ServerIdentity.load(file.toAbsolutePath());
        } catch (IOException | GeneralSecurityException | RuntimeException e) {
            log.error("Apps cannot find this server by themselves, because its key {} cannot be used ({}: {}). It stays as it is. "
                    + "To begin with a new one, delete the file; the apps then have to sign in again.",
                    file.toAbsolutePath(), e.getClass().getSimpleName(), e.getMessage());
            return null;
        }
    }

    /** The proof for a client at a home address that reached this server at this address, or empty for anybody else. */
    public Optional<ServerIdentity.Proof> prove(String nonce, InetAddress client, InetAddress own, int port, String scheme) {
        if (!enabled || nonce == null || !ServerIdentity.NONCE.matcher(nonce).matches()
                || !HomeNetwork.isHomeAddress(client) || !HomeNetwork.isHomeAddress(own)) {
            return Optional.empty();
        }
        try {
            return Optional.of(identity.prove(nonce, scheme + "://" + own.getHostAddress() + ":" + port));
        } catch (GeneralSecurityException e) {
            log.error("Could not sign ({})", e.getClass().getSimpleName());
            return Optional.empty();
        }
    }

    @EventListener
    public synchronized void listen(WebServerInitializedEvent ready) {
        if (!enabled || socket != null || ready.getApplicationContext().getServerNamespace() != null) {
            return;
        }
        int port = ready.getWebServer().getPort();
        try {
            socket = new DatagramSocket(discoveryPort);
        } catch (SocketException e) {
            log.warn("Apps cannot find this server by themselves: port {} for that is taken ({})", discoveryPort, e.getMessage());
            return;
        }
        DatagramSocket open = socket;
        Answers answers = new Answers(identity.id(), computerName(), port, https);
        Thread.ofPlatform().daemon().name("Discovery").start(() -> serve(open, answers));
        log.info("Apps in the same home network can find this server (UDP port {})", socket.getLocalPort());
    }

    /** Whether apps in the same home network can find this server right now, or why not. */
    public synchronized State state() {
        return socket != null ? State.ON : withoutIt;
    }

    @PreDestroy
    public synchronized void stop() {
        if (socket != null) {
            socket.close();
        }
    }

    private static void serve(DatagramSocket socket, Answers answers) {
        List<HomeNetwork> networks = List.of();
        long lookedAt = 0;
        boolean looked = false;
        byte[] buffer = new byte[LONGEST_QUESTION + 1];
        while (!socket.isClosed()) {
            try {
                DatagramPacket packet = new DatagramPacket(buffer, buffer.length);
                socket.receive(packet);
                if (packet.getLength() < SHORTEST_QUESTION || packet.getLength() > LONGEST_QUESTION
                        || !HomeNetwork.isHomeAddress(packet.getAddress())) {
                    continue;
                }
                long now = System.nanoTime();
                if (!looked || now - lookedAt > LOOK_AT_NETWORKS_AFTER) {
                    networks = HomeNetwork.current();
                    lookedAt = now;
                    looked = true;
                }
                byte[] answer = answers.to(new String(buffer, 0, packet.getLength(), StandardCharsets.UTF_8), packet.getLength(),
                        packet.getAddress(), networks, now);
                if (answer != null) {
                    socket.send(new DatagramPacket(answer, answer.length, packet.getSocketAddress()));
                }
            } catch (IOException | RuntimeException e) {
                if (socket.isClosed()) {
                    return;
                }
                // Windows says here that somebody who was answered is gone. Never the text: it can quote a stranger.
                log.debug("A question was not answered ({})", e.getClass().getSimpleName());
                try {
                    Thread.sleep(50);
                } catch (InterruptedException interrupted) {
                    return;
                }
            }
        }
    }

    /** Empty when nothing says it; the apps then show the address alone. */
    private static String computerName() {
        String name = System.getenv("COMPUTERNAME");
        try {
            if (name == null || name.isBlank()) {
                // Asking for it below also asks for its address, which fails on a computer without the Internet.
                Path linux = Path.of("/proc/sys/kernel/hostname");
                name = Files.isReadable(linux) ? Files.readString(linux) : InetAddress.getLocalHost().getHostName();
            }
        } catch (IOException e) {
            name = "";
        }
        name = name.replaceAll("[\\p{C}]", "").strip();
        return name.length() > LONGEST_NAME ? name.substring(0, LONGEST_NAME) : name;
    }

    /** Which questions get an answer, and which one. For one thread. */
    static final class Answers {

        private final String id;
        private final String name;
        private final int port;
        private final boolean https;
        private final Map<InetAddress, Long> answered = new HashMap<>(); // In the last second.

        Answers(String id, String name, int port, boolean https) {
            this.id = id;
            this.name = name;
            this.port = port;
            this.https = https;
        }

        /** Null for no answer. */
        byte[] to(String question, int size, InetAddress from, List<HomeNetwork> networks, long now) {
            if (size < SHORTEST_QUESTION || size > LONGEST_QUESTION
                    || networks.stream().noneMatch(network -> network.contains(from))) {
                return null;
            }
            String nonce = nonce(question);
            if (nonce == null) {
                return null;
            }
            answered.values().removeIf(at -> now - at >= SECOND);
            if (answered.size() >= ANSWERS_A_SECOND || answered.containsKey(from)) {
                return null;
            }
            byte[] answer = answer(nonce, Math.min(LONGEST_ANSWER, size * TIMES_THE_QUESTION));
            if (answer != null) {
                answered.put(from, now);
            }
            return answer;
        }

        private static String nonce(String question) {
            try {
                JsonNode read = JSON.readTree(question);
                if (read == null || !read.isObject() || !"clipcascade".equals(read.path("q").textValue())
                        || !read.path("v").isInt() || read.path("v").intValue() != 1) {
                    return null;
                }
                String nonce = read.path("n").textValue();
                return nonce != null && ServerIdentity.NONCE.matcher(nonce).matches() ? nonce : null;
            } catch (JsonProcessingException e) {
                return null;
            }
        }

        private byte[] answer(String nonce, int most) {
            ObjectNode answer = JSON.createObjectNode().put("a", "clipcascade").put("v", 1).put("n", nonce).put("name", name)
                    .put("id", id).put("port", port).put("https", https).put("version", ServerConstants.APP_VERSION);
            for (int length = name.length(); length >= 0; length--) {
                byte[] bytes = answer.put("name", name.substring(0, length)).toString().getBytes(StandardCharsets.UTF_8);
                if (bytes.length <= most) {
                    return bytes;
                }
            }
            return null;
        }
    }
}
