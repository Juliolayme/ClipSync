package com.acme.clipcascade.service;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.PrivateKey;
import java.security.PublicKey;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;
import java.util.regex.Pattern;

import com.acme.clipcascade.utils.AdminBootstrapHelper;

/** The key by which the apps know this server again when its address changed, see docs/v1/GROUP3.md. */
public final class ServerIdentity {

    /** What a client makes up for each question: 16 bytes. */
    static final Pattern NONCE = Pattern.compile("[A-Za-z0-9_-]{22}");

    private static final String PURPOSE = "clipcascade server v1";
    private static final Base64.Encoder B64U = Base64.getUrlEncoder().withoutPadding();

    /** What a server says about itself. */
    public record Proof(String id, String publicKey, String signature) {
    }

    private final PrivateKey privateKey;
    private final byte[] publicKey;
    private final String id;

    private ServerIdentity(KeyPair pair) throws GeneralSecurityException {
        privateKey = pair.getPrivate();
        publicKey = pair.getPublic().getEncoded();
        id = B64U.encodeToString(MessageDigest.getInstance("SHA-256").digest(publicKey));
    }

    public String id() {
        return id;
    }

    /**
     * Proves to whoever made up the nonce that this server is at the address.
     *
     * The address must come from the connection, never from what the client says: somebody who passes the
     * question on from another address would else get a proof for that one.
     */
    Proof prove(String nonce, String address) throws GeneralSecurityException {
        Signature signature = Signature.getInstance("SHA256withECDSA");
        signature.initSign(privateKey);
        signature.update(message(nonce, address));
        return new Proof(id, B64U.encodeToString(publicKey), B64U.encodeToString(signature.sign()));
    }

    static byte[] message(String nonce, String address) {
        return (PURPOSE + "\n" + nonce + "\n" + address).getBytes(StandardCharsets.US_ASCII);
    }

    /** Reads the key, or makes one when there is no file. A file that cannot be used stays as it is. */
    static ServerIdentity load(Path file) throws IOException, GeneralSecurityException {
        if (Files.notExists(file)) {
            KeyPairGenerator generator = KeyPairGenerator.getInstance("EC");
            generator.initialize(new ECGenParameterSpec("secp256r1"));
            KeyPair pair = generator.generateKeyPair();
            AdminBootstrapHelper.writeOwnerOnlyFile(file,
                    pem("PRIVATE KEY", pair.getPrivate().getEncoded()) + pem("PUBLIC KEY", pair.getPublic().getEncoded()),
                    "Point CC_SERVER_KEY_FILE to a folder that can.");
        }
        String text = Files.readString(file, StandardCharsets.US_ASCII);
        KeyFactory keys = KeyFactory.getInstance("EC");
        PublicKey publicKey = keys.generatePublic(new X509EncodedKeySpec(part("PUBLIC KEY", text)));
        PrivateKey privateKey = keys.generatePrivate(new PKCS8EncodedKeySpec(part("PRIVATE KEY", text)));
        ServerIdentity identity = new ServerIdentity(new KeyPair(publicKey, privateKey));
        Signature check = Signature.getInstance("SHA256withECDSA");
        check.initVerify(publicKey);
        check.update(message("check", "check"));
        if (!check.verify(Base64.getUrlDecoder().decode(identity.prove("check", "check").signature()))) {
            throw new IOException("The two halves of the key do not belong together");
        }
        return identity;
    }

    private static String pem(String name, byte[] content) {
        return "-----BEGIN " + name + "-----\n" + Base64.getMimeEncoder(64, new byte[] { '\n' }).encodeToString(content)
                + "\n-----END " + name + "-----\n";
    }

    private static byte[] part(String name, String text) throws IOException {
        String begin = "-----BEGIN " + name + "-----";
        int start = text.indexOf(begin);
        int end = text.indexOf("-----END " + name + "-----");
        if (start < 0 || end < start) {
            throw new IOException("No " + name.toLowerCase() + " in the file");
        }
        try {
            return Base64.getMimeDecoder().decode(text.substring(start + begin.length(), end));
        } catch (IllegalArgumentException e) {
            throw new IOException("Not a key", e);
        }
    }
}
