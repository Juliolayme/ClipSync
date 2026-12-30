package com.clipcascade.cliphelper;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;

/**
 * A server at home inside the emulator, because broadcasts do not leave its network. Runs with app_process.
 *
 * As "real" it answers questions in the network, proves its own key and passes everything else on to the real server
 * on the runner. As "stranger" it only stands at an address and writes down whether somebody brings it a secret.
 * The real server's own proof cannot be used here: it is for the address on the runner, which is what it is for.
 */
public class HomeDouble {
    private static final Base64.Encoder B64U = Base64.getUrlEncoder().withoutPadding();

    /** real|stranger, address, port, log, [key file, real host, real port] */
    public static void main(String[] args) throws Exception {
        String address = args[1];
        int port = Integer.parseInt(args[2]);
        File log = new File(args[3]);
        KeyPair key = args[0].equals("real") ? key(new File(args[4])) : null;
        if (key != null) {
            Thread ear = new Thread(() -> hear(address, port, key));
            ear.start();
        }
        try (ServerSocket server = new ServerSocket(port, 50, InetAddress.getByName(address))) {
            System.out.println("ready");
            while (true) {
                Socket client = server.accept();
                new Thread(() -> {
                    try (Socket it = client) {
                        serve(it, "http://" + address + ":" + port, log, key, args);
                    } catch (Exception e) {
                        System.out.println(e);
                    }
                }).start();
            }
        }
    }

    private static void serve(Socket client, String url, File log, KeyPair key, String[] args) throws Exception {
        byte[] head = head(client.getInputStream());
        String text = new String(head, StandardCharsets.ISO_8859_1);
        if (text.isEmpty()) return;
        String path = text.split(" ")[1];
        boolean secret = text.toLowerCase().contains("\r\ncookie:") || text.startsWith("POST");
        note(log, path.split("\\?")[0] + (secret ? " SECRET" : " nothing"));
        if (key != null && !path.startsWith("/server-identity")) {
            try (Socket real = new Socket(args[5], Integer.parseInt(args[6]))) {
                real.getOutputStream().write(head);
                Thread back = new Thread(() -> copy(real, client));
                back.start();
                copy(client, real);
                back.join();
            }
            return;
        }
        String body = "<h1>Printer</h1>";
        if (key != null) {
            Signature signature = Signature.getInstance("SHA256withECDSA");
            signature.initSign(key.getPrivate());
            signature.update(("clipcascade server v1\n" + path.split("n=")[1] + "\n" + url).getBytes(StandardCharsets.UTF_8));
            body = "{\"id\":\"" + id(key) + "\",\"publicKey\":\"" + B64U.encodeToString(key.getPublic().getEncoded())
                    + "\",\"signature\":\"" + B64U.encodeToString(signature.sign()) + "\"}";
        }
        client.getOutputStream().write(("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " + body.length() + "\r\n\r\n" + body)
                .getBytes(StandardCharsets.UTF_8));
    }

    /** Up to the empty line and nothing after it. */
    private static byte[] head(InputStream in) throws IOException {
        ByteArrayOutputStream head = new ByteArrayOutputStream();
        int end = 0;
        for (int next; end < 4 && head.size() < 65536 && (next = in.read()) >= 0;) {
            head.write(next);
            end = next == "\r\n\r\n".charAt(end) ? end + 1 : next == '\r' ? 1 : 0;
        }
        return head.toByteArray();
    }

    private static void copy(Socket from, Socket to) {
        byte[] buffer = new byte[65536];
        try {
            OutputStream out = to.getOutputStream();
            for (int count; (count = from.getInputStream().read(buffer)) >= 0;) {
                out.write(buffer, 0, count);
            }
        } catch (IOException e) {
            // One of the two has gone.
        }
        try {
            from.close();
            to.close();
        } catch (IOException e) {
            // Closed already.
        }
    }

    private static void hear(String address, int port, KeyPair key) {
        try (DatagramSocket ear = new DatagramSocket(8765); DatagramSocket mouth = new DatagramSocket(new InetSocketAddress(address, 0))) {
            while (true) {
                DatagramPacket question = new DatagramPacket(new byte[1024], 1024);
                ear.receive(question);
                String text = new String(question.getData(), 0, question.getLength(), StandardCharsets.UTF_8);
                System.out.println("asked by " + question.getSocketAddress());
                byte[] answer = ("{\"a\":\"clipcascade\",\"v\":1,\"n\":\"" + text.split("\"n\":\"")[1].split("\"")[0]
                        + "\",\"name\":\"Máy của Lan\",\"id\":\"" + id(key) + "\",\"port\":" + port + ",\"https\":false,\"version\":\"3.13.0\"}")
                        .getBytes(StandardCharsets.UTF_8);
                mouth.send(new DatagramPacket(answer, answer.length, question.getSocketAddress()));
            }
        } catch (Exception e) {
            System.out.println(e);
        }
    }

    private static synchronized void note(File log, String line) throws IOException {
        try (FileOutputStream out = new FileOutputStream(log, true)) {
            out.write((line + "\n").getBytes(StandardCharsets.UTF_8));
        }
    }

    private static String id(KeyPair key) throws Exception {
        return B64U.encodeToString(MessageDigest.getInstance("SHA-256").digest(key.getPublic().getEncoded()));
    }

    /** Made on the emulator the first time, so that there is none in the repository. */
    private static KeyPair key(File file) throws Exception {
        if (!file.exists()) {
            KeyPairGenerator generator = KeyPairGenerator.getInstance("EC");
            generator.initialize(new ECGenParameterSpec("secp256r1"));
            KeyPair made = generator.generateKeyPair();
            Files.write(file.toPath(), (B64U.encodeToString(made.getPrivate().getEncoded()) + " "
                    + B64U.encodeToString(made.getPublic().getEncoded())).getBytes(StandardCharsets.US_ASCII));
        }
        String[] halves = new String(Files.readAllBytes(file.toPath()), StandardCharsets.US_ASCII).split(" ");
        KeyFactory keys = KeyFactory.getInstance("EC");
        return new KeyPair(keys.generatePublic(new X509EncodedKeySpec(Base64.getUrlDecoder().decode(halves[1]))),
                keys.generatePrivate(new PKCS8EncodedKeySpec(Base64.getUrlDecoder().decode(halves[0]))));
    }
}
