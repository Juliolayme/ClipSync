package com.acme.clipcascade.service;

import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.DirectoryStream;
import java.nio.file.FileStore;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.LinkOption;
import java.nio.file.OpenOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.FileAttribute;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import java.util.function.BooleanSupplier;

import org.apache.catalina.connector.ClientAbortException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.acme.clipcascade.utils.KeyForms;

/**
 * What is in the parcels that the server keeps, one file for each, see docs/v1/HELD.md. The name is the id of
 * the parcel. Nothing else becomes a path, no link is followed, and files with other names are left alone.
 */
class HeldFolder {

    static final int CHUNK_BYTES = 256 << 10;
    private static final long LEAST_FREE = 1L << 30;
    private static final int LEAST_FREE_PART = 20; // 5 %

    private static final Logger logger = LoggerFactory.getLogger(HeldFolder.class);

    private final Path folder; // Null when the setting is no path at all.

    HeldFolder(String setting) {
        folder = pathOrNull(setting);
    }

    private static Path pathOrNull(String setting) {
        try {
            return Path.of(setting).toAbsolutePath().normalize();
        } catch (InvalidPathException e) {
            return null;
        }
    }

    /** Whether files can be made there. Makes the folder when it is missing. */
    boolean prepare() {
        try {
            if (folder == null) {
                throw new IOException("not a path");
            }
            if (!Files.isDirectory(folder)) {
                Files.createDirectories(folder);
            }
            Files.delete(Files.createTempFile(folder, ".", ""));
            disk();
            return true;
        } catch (IOException | SecurityException e) {
            logger.warn("Files for devices that are switched off are not kept, because the folder of CC_HELD_FILES_DIR "
                    + "cannot be written ({}). Everything else works.", e.getClass().getSimpleName());
            return false;
        }
    }

    /** How much more may come here without filling the disk. Less than nothing when it is too full already. */
    long room() {
        try {
            return disk().getUsableSpace() - Math.max(LEAST_FREE, disk().getTotalSpace() / LEAST_FREE_PART);
        } catch (IOException e) {
            logger.warn("Could not find out how full the disk is ({})", e.getClass().getSimpleName());
            return 0;
        }
    }

    private FileStore disk() throws IOException {
        return Files.getFileStore(folder);
    }

    /** The parcels that have a file here, and how long it is. -1 for something else with such a name. */
    Map<String, Long> sizes() throws IOException {
        Map<String, Long> sizes = new HashMap<>();
        if (folder == null || !Files.isDirectory(folder)) {
            return sizes;
        }
        try (DirectoryStream<Path> files = Files.newDirectoryStream(folder)) {
            for (Path file : files) {
                String name = file.getFileName().toString();
                if (KeyForms.isId(name) && !Files.isDirectory(file, LinkOption.NOFOLLOW_LINKS)) {
                    sizes.put(name, Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS) ? Files.size(file) : -1);
                }
            }
        }
        return sizes;
    }

    /** An empty file. Refuses whatever is there already, links included. */
    void create(String id) throws IOException {
        FileAttribute<?>[] onlyForMe = folder.getFileSystem().supportedFileAttributeViews().contains("posix")
                ? new FileAttribute<?>[] { PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")) }
                : new FileAttribute<?>[0];
        FileChannel.open(path(id), Set.of(StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE), onlyForMe).close();
    }

    FileChannel open(String id, OpenOption purpose) throws IOException {
        return FileChannel.open(path(id), purpose, LinkOption.NOFOLLOW_LINKS);
    }

    /**
     * Writes so many bytes of the body at this place, or nothing. {@code goesOn} is asked all the time.
     *
     * @throws ClientAbortException when the body breaks off or takes too long. Tomcat then ends the connection
     *                              without reading the rest.
     * @throws IOException          when the disk is the reason
     */
    void append(String id, long at, long length, InputStream body, BooleanSupplier goesOn) throws IOException {
        try (FileChannel file = open(id, StandardOpenOption.WRITE)) {
            if (file.size() < at) {
                throw new IOException("Something is missing in the file");
            }
            boolean whole = false;
            try {
                file.truncate(at).position(at); // More is there when the server was stopped in the middle of it.
                copy(body, length, file, goesOn);
                file.force(false);
                whole = true;
            } finally {
                if (!whole) {
                    file.truncate(at);
                }
            }
        }
    }

    private static void copy(InputStream body, long length, FileChannel file, BooleanSupplier goesOn) throws IOException {
        byte[] chunk = new byte[(int) Math.min(CHUNK_BYTES, length)];
        for (long left = length; left > 0;) {
            int got = read(body, chunk, (int) Math.min(chunk.length, left));
            if (got < 0 || !goesOn.getAsBoolean()) {
                throw new ClientAbortException();
            }
            ByteBuffer waiting = ByteBuffer.wrap(chunk, 0, got);
            while (waiting.hasRemaining()) {
                file.write(waiting);
            }
            left -= got;
        }
    }

    private static int read(InputStream body, byte[] chunk, int most) throws ClientAbortException {
        try {
            return body.read(chunk, 0, most);
        } catch (IOException e) {
            throw new ClientAbortException(e);
        }
    }

    /** What cannot be deleted now is found again by {@link #sizes}. */
    void delete(String id) {
        try {
            Files.deleteIfExists(path(id));
        } catch (IOException e) {
            logger.info("The file of parcel {} could not be deleted yet ({})", id, e.getClass().getSimpleName());
        }
    }

    private Path path(String id) {
        if (!KeyForms.isId(id)) {
            throw new IllegalArgumentException("Not the id of a parcel");
        }
        return folder.resolve(id);
    }
}
