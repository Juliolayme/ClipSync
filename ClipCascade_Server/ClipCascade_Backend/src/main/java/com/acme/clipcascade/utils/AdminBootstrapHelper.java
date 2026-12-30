package com.acme.clipcascade.utils;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.SeekableByteChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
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
import java.util.EnumSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;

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
    private static final Set<PosixFilePermission> OWNER_ONLY = PosixFilePermissions.fromString("rw-------");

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
     * Writes the bootstrap password to {@code targetPath}, readable by the owner only:
     * POSIX 0600 on Unix-like systems, or an owner-only ACL on Windows NTFS.
     * Creates missing parent directories automatically.
     *
     * The password goes into a new file that is protected while still empty and only then takes the
     * place of {@code targetPath}. So it never follows a symbolic link, and nobody who opened an older
     * file at that path can read it. Fails without leaving the password behind when the protection
     * cannot be set.
     */
    public static void writeBootstrapPasswordFile(Path targetPath, String password) throws IOException {
        writeOwnerOnlyFile(targetPath, password + System.lineSeparator(),
                "Point CC_ADMIN_BOOTSTRAP_PASSWORD_FILE to a folder that can, "
                        + "or choose the first password yourself with CC_ADMIN_INITIAL_PASSWORD.");
    }

    /** The same for any other secret. {@code advice} follows when the folder cannot protect a file. */
    public static void writeOwnerOnlyFile(Path targetPath, String text, String advice) throws IOException {
        if (targetPath == null) {
            throw new IOException("Bootstrap password file path must not be null");
        }
        Path absPath = targetPath.toAbsolutePath().normalize();
        if (Files.isDirectory(absPath)) {
            throw new IOException("Bootstrap password file path points to a directory: " + absPath);
        }

        Path parent = absPath.getParent();
        if (parent == null) {
            throw new IOException("Bootstrap password file path has no parent directory: " + absPath);
        }
        Files.createDirectories(parent);

        Path temporary = parent.resolve("." + absPath.getFileName() + "." + UUID.randomUUID() + ".tmp");
        boolean posix = parent.getFileSystem().supportedFileAttributeViews().contains("posix");
        // CREATE_NEW refuses anything that is already there, links included.
        Set<StandardOpenOption> createNew = EnumSet.of(StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
        FileAttribute<?>[] attributes = posix
                ? new FileAttribute<?>[] { PosixFilePermissions.asFileAttribute(OWNER_ONLY) }
                : new FileAttribute<?>[0];
        try {
            try (SeekableByteChannel channel = Files.newByteChannel(temporary, createNew, attributes)) {
                restrictToOwner(temporary, posix, advice);
                ByteBuffer buf = ByteBuffer.wrap(text.getBytes(StandardCharsets.UTF_8));
                while (buf.hasRemaining()) {
                    channel.write(buf);
                }
            }
            // Replaces the name itself. A symbolic link there is removed and its target stays as it was.
            Files.move(temporary, absPath, StandardCopyOption.ATOMIC_MOVE);
        } finally {
            Files.deleteIfExists(temporary);
        }
    }

    /** Sets the protection and reads it back, because some mounted folders accept the call and ignore it. */
    private static void restrictToOwner(Path path, boolean posix, String advice) throws IOException {
        boolean restricted;
        if (posix) {
            Files.setPosixFilePermissions(path, OWNER_ONLY);
            restricted = Files.getPosixFilePermissions(path).equals(OWNER_ONLY);
        } else {
            AclFileAttributeView aclView = Files.getFileAttributeView(path, AclFileAttributeView.class);
            if (aclView == null) {
                restricted = false;
            } else {
                UserPrincipal owner = aclView.getOwner();
                aclView.setAcl(List.of(AclEntry.newBuilder()
                        .setType(AclEntryType.ALLOW)
                        .setPrincipal(owner)
                        .setPermissions(EnumSet.allOf(AclEntryPermission.class))
                        .build()));
                List<AclEntry> entries = aclView.getAcl();
                restricted = entries.size() == 1 && entries.get(0).principal().equals(owner);
            }
        }
        if (!restricted) {
            throw new IOException("This folder cannot keep a file private to its owner: " + path.getParent()
                    + ". " + advice);
        }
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
