package com.acme.clipcascade.utils;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.SeekableByteChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileSystems;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.AclEntry;
import java.nio.file.attribute.AclEntryPermission;
import java.nio.file.attribute.AclEntryType;
import java.nio.file.attribute.AclFileAttributeView;
import java.nio.file.attribute.FileAttribute;
import java.nio.file.attribute.PosixFilePermission;
import java.nio.file.attribute.PosixFilePermissions;
import java.nio.file.attribute.UserPrincipal;
import java.security.SecureRandom;
import java.util.Collections;
import java.util.EnumSet;
import java.util.List;
import java.util.Set;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.acme.clipcascade.constants.ServerConstants;

/**
 * Generates, validates, persists (with owner-only permissions), and cleans up
 * one-time initial admin bootstrap credentials for PRE-01.
 */
public final class AdminBootstrapHelper {

    private static final Logger log = LoggerFactory.getLogger(AdminBootstrapHelper.class);

    public static final int MIN_INITIAL_PASSWORD_LENGTH = 12;
    public static final int GENERATED_PASSWORD_LENGTH = 24;

    private static final String ALPHABET =
            "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%^&*-_=+";
    private static final SecureRandom SECURE_RANDOM = new SecureRandom();

    private AdminBootstrapHelper() {
    }

    public static String generateSecurePassword() {
        StringBuilder sb = new StringBuilder(GENERATED_PASSWORD_LENGTH);
        for (int i = 0; i < GENERATED_PASSWORD_LENGTH; i++) {
            sb.append(ALPHABET.charAt(SECURE_RANDOM.nextInt(ALPHABET.length())));
        }
        return sb.toString();
    }

    public static void validateInitialPassword(String password) {
        if (password == null || password.isBlank()) {
            throw new IllegalStateException(
                    "CC_ADMIN_INITIAL_PASSWORD must not be blank.");
        }
        if (password.trim().equalsIgnoreCase(ServerConstants.DEFAULT_ADMIN_PASSWORD)) {
            throw new IllegalStateException(
                    "CC_ADMIN_INITIAL_PASSWORD must not be the insecure legacy default password.");
        }
        if (password.length() < MIN_INITIAL_PASSWORD_LENGTH) {
            throw new IllegalStateException(
                    "CC_ADMIN_INITIAL_PASSWORD must be at least " + MIN_INITIAL_PASSWORD_LENGTH + " characters long.");
        }
    }

    /**
     * Writes the bootstrap password to {@code targetPath} with owner-only permissions:
     * POSIX 0600 on Unix-like systems, or owner-only ACL on Windows NTFS.
     * Creates missing parent directories automatically.
     */
    public static void writeBootstrapPasswordFile(Path targetPath, String password) throws IOException {
        if (targetPath == null) {
            throw new IOException("Bootstrap password file path must not be null");
        }
        Path absPath = targetPath.toAbsolutePath().normalize();
        if (Files.exists(absPath) && Files.isDirectory(absPath)) {
            throw new IOException("Bootstrap password file path points to a directory: " + absPath);
        }

        Path parent = absPath.getParent();
        if (parent != null) {
            Files.createDirectories(parent);
        }

        byte[] content = (password + System.lineSeparator()).getBytes(StandardCharsets.UTF_8);
        boolean posixSupported = FileSystems.getDefault().supportedFileAttributeViews().contains("posix");

        Set<StandardOpenOption> options = EnumSet.of(
                StandardOpenOption.CREATE,
                StandardOpenOption.TRUNCATE_EXISTING,
                StandardOpenOption.WRITE);

        if (posixSupported) {
            Set<PosixFilePermission> ownerOnly = PosixFilePermissions.fromString("rw-------");
            FileAttribute<Set<PosixFilePermission>> attr = PosixFilePermissions.asFileAttribute(ownerOnly);
            try (SeekableByteChannel channel = Files.newByteChannel(absPath, options, attr)) {
                ByteBuffer buf = ByteBuffer.wrap(content);
                while (buf.hasRemaining()) {
                    channel.write(buf);
                }
            }
            Files.setPosixFilePermissions(absPath, ownerOnly);
        } else {
            try (SeekableByteChannel channel = Files.newByteChannel(absPath, options)) {
                ByteBuffer buf = ByteBuffer.wrap(content);
                while (buf.hasRemaining()) {
                    channel.write(buf);
                }
            }
            applyWindowsOwnerOnlyAcl(absPath);
        }
    }

    private static void applyWindowsOwnerOnlyAcl(Path path) throws IOException {
        AclFileAttributeView aclView = Files.getFileAttributeView(path, AclFileAttributeView.class);
        if (aclView == null) {
            return;
        }
        UserPrincipal owner = Files.getOwner(path);
        AclEntry ownerFullControl = AclEntry.newBuilder()
                .setType(AclEntryType.ALLOW)
                .setPrincipal(owner)
                .setPermissions(EnumSet.allOf(AclEntryPermission.class))
                .build();
        aclView.setAcl(Collections.singletonList(ownerFullControl));
    }

    public static void deleteBootstrapPasswordFileQuietly(Path targetPath) {
        if (targetPath == null) {
            return;
        }
        try {
            Path absPath = targetPath.toAbsolutePath().normalize();
            if (Files.isRegularFile(absPath)) {
                Files.deleteIfExists(absPath);
                log.info("Deleted initial admin bootstrap password file at: {}", absPath);
            }
        } catch (IOException e) {
            log.warn("Could not delete initial admin bootstrap password file at {}: {}",
                    targetPath.toAbsolutePath().normalize(), e.getMessage());
        }
    }
}
