package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;
import static org.junit.jupiter.api.Assumptions.assumeFalse;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.context.ConfigurableApplicationContext;

import com.acme.clipcascade.service.DiscoveryService;
import com.acme.clipcascade.service.DiscoveryServiceTests;
import com.acme.clipcascade.service.ServerIdentity;
import com.acme.clipcascade.utils.HomeNetwork;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/** The whole server: who can find it, and what a false server in between gets from it. */
class DiscoveryTests {

    private static final String NONCE = "AAECAwQFBgcICQoLDA0ODw";
    private static final String ASK = "X-ClipCascade-Find: 1";
    private static final ObjectMapper JSON = new ObjectMapper();

    @TempDir
    Path folder;

    private ConfigurableApplicationContext start(String... more) {
        String[] settings = { "--server.port=0", "--CC_ADMIN_INITIAL_PASSWORD=TestAdminInitPass#2026",
                "--CC_SERVER_KEY_FILE=" + folder.resolve("server_key.pem"),
                "--CC_SERVER_DB_URL=jdbc:h2:mem:find" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL" };
        String[] all = java.util.stream.Stream.of(settings, more).flatMap(java.util.stream.Stream::of).toArray(String[]::new);
        return new SpringApplication(ClipCascadeApplication.class).run(all);
    }

    private static int freeUdpPort() throws Exception {
        try (DatagramSocket socket = new DatagramSocket(0)) {
            return socket.getLocalPort();
        }
    }

    private static String port(ConfigurableApplicationContext server) {
        return server.getEnvironment().getProperty("local.server.port");
    }

    private static String ownAddress() throws Exception {
        List<HomeNetwork> networks = HomeNetwork.current();
        assumeFalse(networks.isEmpty(), "this computer is in no home network");
        return networks.get(0).address().getHostAddress();
    }

    /** Status line, headers and body, with exactly these headers. */
    private static String ask(String address, String port, String path, String... headers) throws Exception {
        try (Socket socket = new Socket(address, Integer.parseInt(port))) {
            socket.setSoTimeout(10_000);
            socket.getOutputStream().write(("GET " + path + " HTTP/1.1\r\n" + String.join("\r\n", headers) + "\r\nConnection: close\r\n\r\n")
                    .getBytes(StandardCharsets.US_ASCII));
            return new String(socket.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    private static ServerIdentity.Proof proof(String answer) throws Exception {
        assertTrue(answer.startsWith("HTTP/1.1 200"), answer);
        JsonNode said = JSON.readTree(answer.substring(answer.indexOf('{'), answer.lastIndexOf('}') + 1));
        return new ServerIdentity.Proof(said.get("id").asText(), said.get("publicKey").asText(), said.get("signature").asText());
    }

    private static void refused(String answer) {
        assertTrue(answer.startsWith("HTTP/1.1 404"), answer);
        assertFalse(answer.contains("signature") || answer.contains("Set-Cookie"), answer);
    }

    private static byte[] question() {
        return ("{\"q\":\"clipcascade\",\"v\":1,\"n\":\"" + NONCE + "\",\"pad\":\"" + ".".repeat(200) + "\"}").getBytes(StandardCharsets.UTF_8);
    }

    /** Null when there is no answer. */
    private static JsonNode find(String address, int port) throws Exception {
        try (DatagramSocket socket = new DatagramSocket(new InetSocketAddress(address, 0))) {
            socket.setSoTimeout(1500);
            socket.send(new DatagramPacket(question(), question().length, InetAddress.getByName(address), port));
            DatagramPacket answer = new DatagramPacket(new byte[2048], 2048);
            socket.receive(answer);
            return JSON.readTree(new String(answer.getData(), 0, answer.getLength(), StandardCharsets.UTF_8));
        } catch (SocketTimeoutException e) {
            return null;
        }
    }

    @Test
    void isFoundAndProvesOnlyItsOwnAddress() throws Exception {
        String own = ownAddress();
        int udp = freeUdpPort();
        try (ConfigurableApplicationContext server = start("--CC_DISCOVERY_ENABLED=true", "--CC_DISCOVERY_PORT=" + udp)) {
            String port = port(server);
            String here = "http://" + own + ":" + port;
            JsonNode found = find(own, udp);
            assertNotNull(found, "no answer");
            assertEquals(Integer.parseInt(port), found.get("port").asInt());
            assertEquals(NONCE, found.get("n").asText());
            assertFalse(found.get("name").asText().isEmpty());
            String id = found.get("id").asText();

            String path = "/server-identity?n=" + NONCE;
            String host = "Host: " + own + ":" + port;
            String answer = ask(own, port, path, host, ASK);
            ServerIdentity.Proof proof = proof(answer);
            assertTrue(DiscoveryServiceTests.proves(proof, id, NONCE, here));
            assertTrue(answer.contains("no-store") && !answer.contains("Set-Cookie"), answer);

            // A false server passes the question on and says that it is at 192.168.1.66.
            for (String[] lie : new String[][] {
                    { "Host: 192.168.1.66:" + port }, { "Host: 192.168.1.66:8080" }, { "Host: server.example:" + port }, { "Host: localhost:" + port },
                    { "Host: " + own }, { "Host:" }, { host, "Host: 192.168.1.66:8080" },
                    { host, "X-Forwarded-For: 192.168.1.7" }, { host, "X-Forwarded-Host: 192.168.1.66:8080" },
                    { host, "Forwarded: by=192.168.1.66;host=\"192.168.1.66:8080\"" }, { host, "Via: 1.1 proxy" }, { host, "X-Real-IP: 192.168.1.7" },
                    { host, "Sec-Fetch-Site: cross-site" } }) {
                String[] headers = java.util.Arrays.copyOf(lie, lie.length + 1);
                headers[lie.length] = ASK;
                String said = ask(own, port, path, headers);
                assertFalse(said.contains("signature"), String.join(" ", lie));
                assertTrue(said.startsWith("HTTP/1.1 4"), said);
            }
            refused(ask(own, port, path, host));
            for (String nonce : List.of("", "?n=", "?n=short", "?n=" + NONCE + "A", "?n=" + NONCE.substring(1) + "%0A")) {
                refused(ask(own, port, "/server-identity" + nonce, host, ASK));
            }
            // This computer itself, which is also where a proxy would be.
            refused(ask("127.0.0.1", port, path, "Host: 127.0.0.1:" + port, ASK));
            assertNull(find("127.0.0.1", udp));

            // Everything else still wants a sign-in.
            assertTrue(ask(own, port, "/server-mode", host).startsWith("HTTP/1.1 302"));
        }
    }

    @Test
    void isTheSameAfterARestart() throws Exception {
        String own = ownAddress();
        String[] ids = new String[2];
        for (int i = 0; i < 2; i++) {
            try (ConfigurableApplicationContext server = start("--CC_DISCOVERY_ENABLED=true", "--CC_DISCOVERY_PORT=" + freeUdpPort())) {
                ids[i] = proof(ask(own, port(server), "/server-identity?n=" + NONCE, "Host: " + own + ":" + port(server), ASK)).id();
            }
        }
        assertEquals(ids[0], ids[1]);
    }

    /** Trial 3.12.0: somebody started the jar without start-server.bat and looked for them in the apps. */
    @Test
    @ExtendWith(OutputCaptureExtension.class)
    void saysAtTheStartWhatIsOffAndHowToSwitchItOn(CapturedOutput output) throws Exception {
        try (ConfigurableApplicationContext server = start()) {
            assertEquals(DiscoveryService.State.OFF, server.getBean(DiscoveryService.class).state());
        }
        List<String> said = output.toString().lines().filter(line -> line.contains("start-server.bat")).toList();
        assertEquals(3, said.size(), String.join("\n", said));
        assertTrue(said.get(0).contains("Share is off") && said.get(0).contains("CC_SHARE_ENABLED=true"), said.get(0));
        assertTrue(said.get(1).contains("Links") && said.get(1).contains("CC_LINKS_ENABLED=true"), said.get(1));
        assertTrue(said.get(2).contains("cannot find this server") && said.get(2).contains("CC_DISCOVERY_ENABLED=true"), said.get(2));
        try (ConfigurableApplicationContext server = start("--CC_SHARE_ENABLED=true", "--CC_LINKS_ENABLED=true", "--CC_DISCOVERY_ENABLED=true",
                "--CC_DISCOVERY_PORT=" + freeUdpPort())) {
            assertEquals(DiscoveryService.State.ON, server.getBean(DiscoveryService.class).state());
        }
        // Nothing to do behind a proxy, where it has to be off.
        try (ConfigurableApplicationContext server = start("--CC_SHARE_ENABLED=true", "--CC_HELD_FILES_ACCOUNT_MiB=0", "--CC_TRUSTED_PROXIES=172.18.0.2")) {
            assertEquals(DiscoveryService.State.BEHIND_PROXY, server.getBean(DiscoveryService.class).state());
        }
        assertEquals(3, output.toString().lines().filter(line -> line.contains("start-server.bat")).count());
        assertEquals(1, output.toString().lines().filter(line -> line.contains("keeps no files for devices that are off")).count());
    }

    /** Off as always, or with settings that say that visitors can come from elsewhere or not at all. */
    @ParameterizedTest
    @ValueSource(strings = { "CC_DISCOVERY_ENABLED=false", "server.forward-headers-strategy=framework", "server.forward-headers-strategy=native",
            "CC_TRUSTED_PROXIES=172.18.0.2" })
    void doesNothingOtherwise(String setting) throws Exception {
        String own = ownAddress();
        int udp = freeUdpPort();
        try (ConfigurableApplicationContext server = start("--" + setting,
                setting.startsWith("CC_DISCOVERY") ? "--debug=false" : "--CC_DISCOVERY_ENABLED=true", "--CC_DISCOVERY_PORT=" + udp)) {
            refused(ask(own, port(server), "/server-identity?n=" + NONCE, "Host: " + own + ":" + port(server), ASK));
            assertNull(find(own, udp));
            assertFalse(Files.exists(folder.resolve("server_key.pem")));
        }
    }

    @Test
    void runsWithoutItWhenThePortIsTakenOrTheKeyIsBroken() throws Exception {
        try (DatagramSocket taken = new DatagramSocket(0);
                ConfigurableApplicationContext server = start("--CC_DISCOVERY_ENABLED=true", "--CC_DISCOVERY_PORT=" + taken.getLocalPort())) {
            assertTrue(ask("127.0.0.1", port(server), "/ping", "Host: localhost").startsWith("HTTP/1.1 200"));
            assertEquals(DiscoveryService.State.FAILED, server.getBean(DiscoveryService.class).state());
        }
        Files.writeString(folder.resolve("server_key.pem"), "broken");
        try (ConfigurableApplicationContext server = start("--CC_DISCOVERY_ENABLED=true", "--CC_DISCOVERY_PORT=" + freeUdpPort())) {
            refused(ask("127.0.0.1", port(server), "/server-identity?n=" + NONCE, "Host: 127.0.0.1:" + port(server), ASK));
        }
        assertEquals("broken", Files.readString(folder.resolve("server_key.pem")));
    }
}
