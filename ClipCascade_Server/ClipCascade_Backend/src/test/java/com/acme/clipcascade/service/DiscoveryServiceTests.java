package com.acme.clipcascade.service;

import static org.junit.jupiter.api.Assertions.*;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.PublicKey;
import java.security.Signature;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import com.acme.clipcascade.service.DiscoveryService.Answers;
import com.acme.clipcascade.utils.HomeNetwork;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/** Who gets an answer and a proof. Over real connections in {@link com.acme.clipcascade.DiscoveryTests}. */
public class DiscoveryServiceTests {

    private static final Path VECTORS = Path.of("..", "..", "docs", "v1", "find_vectors.json");
    private static final long SECOND = 1_000_000_000L;
    private static final Base64.Decoder B64U = Base64.getUrlDecoder();
    private static final ObjectMapper JSON = new ObjectMapper();

    private static List<HomeNetwork> networks() throws Exception {
        return List.of(new HomeNetwork((Inet4Address) address("192.168.1.20"), 24), new HomeNetwork((Inet4Address) address("10.9.0.1"), 16));
    }

    private static InetAddress address(String text) throws Exception {
        return InetAddress.getByName(text);
    }

    private static String question(JsonNode vectors) {
        return vectors.get("questions").get(0).get("text").asText();
    }

    /** Whether the proof holds for this address, checked the way the apps do. */
    public static boolean proves(ServerIdentity.Proof proof, String id, String nonce, String address) throws Exception {
        byte[] key = B64U.decode(proof.publicKey());
        if (!Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256").digest(key)).equals(id)) {
            return false;
        }
        PublicKey publicKey = KeyFactory.getInstance("EC").generatePublic(new X509EncodedKeySpec(key));
        Signature check = Signature.getInstance("SHA256withECDSA");
        check.initVerify(publicKey);
        check.update(("clipcascade server v1\n" + nonce + "\n" + address).getBytes(StandardCharsets.US_ASCII));
        return check.verify(B64U.decode(proof.signature()));
    }

    @Test
    void answersOnlyWhatIsAskedTheRightWay() throws Exception {
        JsonNode vectors = JSON.readTree(Files.readAllBytes(VECTORS));
        int answered = 0;
        for (JsonNode one : vectors.get("questions")) {
            String text = one.get("text").asText();
            byte[] answer = new Answers("id", "Máy của Lan", 8080, false).to(
                    text, text.length(), address("192.168.1.7"), networks(), 0);
            assertEquals(one.get("answered").asBoolean(), answer != null, text);
            if (answer != null) {
                JsonNode said = JSON.readTree(answer);
                assertEquals(vectors.get("nonce"), said.get("n"));
                assertEquals("Máy của Lan", said.get("name").asText());
                assertEquals(8080, said.get("port").asInt());
                assertFalse(said.get("https").asBoolean());
                assertFalse(new String(answer, StandardCharsets.UTF_8).contains("192.168."), "an address in the text");
                answered++;
            }
        }
        assertEquals(2, answered);
    }

    @Test
    void answersOnlyItsOwnNetworks() throws Exception {
        String question = question(JSON.readTree(Files.readAllBytes(VECTORS)));
        for (String from : List.of("192.168.1.7", "10.9.200.3")) {
            assertNotNull(new Answers("id", "a", 1, false).to(question, question.length(), address(from), networks(), 0), from);
        }
        for (String from : List.of("203.0.113.5", "8.8.8.8", "192.168.2.7", "192.168.1.255", "192.168.1.0", "10.9.255.255", "10.8.0.2", "100.64.0.3", "127.0.0.1", "169.254.1.1", "::1", "fe80::1",
                "0.0.0.0")) {
            assertNull(new Answers("id", "a", 1, false).to(question, question.length(), address(from), networks(), 0), from);
        }
        assertNull(new Answers("id", "a", 1, false).to(question, question.length(), address("192.168.1.7"), List.of(), 0));
    }

    @Test
    void floodsNobody() throws Exception {
        String question = question(JSON.readTree(Files.readAllBytes(VECTORS)));
        Answers answers = new Answers("x".repeat(43), "ở".repeat(400), 8080, false);
        int answered = 0;
        for (int i = 1; i <= 100; i++) {
            byte[] answer = answers.to(question, question.length(), address("192.168.1." + i), networks(), 0);
            answered += answer == null ? 0 : 1;
            assertTrue(answer == null || answer.length <= 3 * question.length());
        }
        assertEquals(DiscoveryService.ANSWERS_A_SECOND, answered);

        long later = 2 * SECOND;
        assertNotNull(answers.to(question, question.length(), address("192.168.1.7"), networks(), later));
        assertNull(answers.to(question, question.length(), address("192.168.1.7"), networks(), later + SECOND / 2), "twice in a second");
        assertNotNull(answers.to(question, question.length(), address("192.168.1.7"), networks(), later + SECOND));
        String huge = question.replace("\"pad\"", " ".repeat(2000) + "\"pad\"");
        assertNull(answers.to(huge, huge.length(), address("192.168.1.8"), networks(), later + 5 * SECOND));
    }

    @Test
    void keepsItsKey(@TempDir Path folder) throws Exception {
        Path file = folder.resolve("database").resolve("server_key.pem");
        ServerIdentity first = ServerIdentity.load(file);
        byte[] saved = Files.readAllBytes(file);
        ServerIdentity again = ServerIdentity.load(file);
        assertEquals(first.id(), again.id());
        assertArrayEquals(saved, Files.readAllBytes(file));
        if (file.getFileSystem().supportedFileAttributeViews().contains("posix")) {
            assertEquals("rw-------", PosixFilePermissions.toString(Files.getPosixFilePermissions(file)));
        }
        String nonce = "AAECAwQFBgcICQoLDA0ODw";
        String here = "http://192.168.1.20:8080";
        assertTrue(proves(again.prove(nonce, here), first.id(), nonce, here));
        assertFalse(proves(again.prove(nonce, here), first.id(), nonce, "http://192.168.1.66:8080"));
        assertFalse(proves(again.prove(nonce, here), first.id(), "BBECAwQFBgcICQoLDA0ODw", here));
        assertNotEquals(first.id(), ServerIdentity.load(folder.resolve("other.pem")).id());
    }

    /** A new key in its place would lock everybody out who knows the old one. */
    @Test
    void neverReplacesAKeyItCannotRead(@TempDir Path folder) throws Exception {
        Path good = folder.resolve("good.pem");
        ServerIdentity.load(good);
        Path other = folder.resolve("other.pem");
        ServerIdentity.load(other);
        String text = Files.readString(good);
        String mixed = text.substring(0, text.indexOf("-----BEGIN PUBLIC")) + Files.readString(other)
                .substring(Files.readString(other).indexOf("-----BEGIN PUBLIC"));
        for (String broken : List.of("", "not a key", text.substring(0, 80), text.replace("PUBLIC", "PRIVATE"), mixed)) {
            Path file = folder.resolve("broken.pem");
            Files.writeString(file, broken);
            assertThrows(Exception.class, () -> ServerIdentity.load(file), broken.isEmpty() ? "empty" : "broken");
            assertEquals(broken, Files.readString(file));
        }
    }
}
