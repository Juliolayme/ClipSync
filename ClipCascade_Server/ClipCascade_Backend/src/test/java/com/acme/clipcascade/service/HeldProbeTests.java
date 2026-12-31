package com.acme.clipcascade.service;

import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.*;

import java.io.ByteArrayInputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.SecureRandom;
import java.time.Clock;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

import org.apache.coyote.CloseNowException;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;
import org.springframework.test.util.ReflectionTestUtils;

import com.acme.clipcascade.config.FileShareWebSocketHandler;
import com.acme.clipcascade.config.TrafficBudget;
import com.acme.clipcascade.model.HeldParcel;
import com.acme.clipcascade.model.Refused;
import com.acme.clipcascade.service.HeldFiles.Device;
import com.acme.clipcascade.utils.KeyForms;

/** Temporary. */
class HeldProbeTests {
    @TempDir
    Path place;

    @Test
    void manyThingsAtOnce() throws Exception {
        DriverManagerDataSource source = new DriverManagerDataSource("jdbc:h2:mem:p" + UUID.randomUUID() + ";DB_CLOSE_DELAY=-1;MODE=PostgreSQL");
        new ResourceDatabasePopulator(new ClassPathResource("schema.sql")).execute(source);
        JdbcTemplate database = new JdbcTemplate(source);
        Set<String> signedIn = ConcurrentHashMap.newKeySet();
        List<Device> devices = new ArrayList<>();
        for (int i = 0; i < 6; i++) {
            devices.add(new Device(i < 3 ? "lan" : "minh", id()));
        }
        devices.forEach(one -> signedIn.add(one.id()));
        SignedInDevices logins = mock(SignedInDevices.class, withSettings().stubOnly());
        when(logins.ids(anyString())).thenAnswer(call -> {
            Set<String> ids = new HashSet<>();
            devices.stream().filter(one -> one.username().equals(call.getArgument(0)) && signedIn.contains(one.id())).forEach(one -> ids.add(one.id()));
            return ids;
        });
        when(logins.takesHeldFiles(anyString(), anyString())).thenReturn(true);
        Path folder = place.resolve("held");
        long account = 40L << 20;
        HeldFiles held = new HeldFiles(account, account * 3 / 2, new HeldFolder(folder.toString()), database, new TrafficBudget(-1, 0, Clock.systemUTC(), null),
                logins, mock(FileShareWebSocketHandler.class, withSettings().stubOnly()), Clock.systemUTC());
        List<String> ids = new CopyOnWriteArrayList<>();
        for (int i = 0; i < 12; i++) ids.add(id());
        Map<String, AtomicInteger> seen = new ConcurrentHashMap<>();
        AtomicLong worst = new AtomicLong();
        long end = System.nanoTime() + 20_000_000_000L;
        String note = KeyForms.b64u(new byte[60]);
        ExecutorService threads = Executors.newFixedThreadPool(24);
        List<Future<?>> all = new ArrayList<>();
        for (int t = 0; t < 24; t++) {
            all.add(threads.submit(() -> {
                Random random = new Random();
                byte[] record = new byte[8 * ((1 << 20) + 28)];
                while (System.nanoTime() < end) {
                    String id = ids.get(random.nextInt(ids.size()));
                    Device one = devices.get(random.nextInt(6)), other = devices.get(random.nextInt(6));
                    int what = random.nextInt(11);
                    String result = "ok";
                    try {
                        switch (what) {
                            case 0, 1 -> held.announce(one, id, other.id(), note, 3 * (1 << 20) + 5);
                            case 2, 3, 4 -> {
                                HeldParcel parcel = held.parcels(one.username()).stream().filter(p -> p.sender().equals(one.id()) && p.isKept()).findAny().orElse(null);
                                if (parcel == null) { result = "none"; break; }
                                int count = 1 + random.nextInt(2);
                                int from = parcel.received();
                                long length = parcel.offset(from + count) - parcel.offset(from);
                                long given = random.nextInt(5) == 0 ? length / 2 : length;
                                held.append(one, parcel.id(), from, length, new ByteArrayInputStream(record, 0, (int) given));
                                held.ready(one, parcel.id());
                            }
                            case 5, 6 -> {
                                HeldParcel parcel = held.parcels(one.username()).stream().filter(p -> p.receiver().equals(one.id()) && p.state().equals("ready")).findAny().orElse(null);
                                if (parcel == null) { result = "none"; break; }
                                try (HeldFiles.Records records = held.read(one, parcel.id(), 0, 8)) {
                                    records.sendTo(OutputStream.nullOutputStream());
                                }
                                if (random.nextBoolean()) held.taken(one, parcel.id(), "saved");
                            }
                            case 7 -> held.delete(one, id);
                            case 8 -> { if (random.nextInt(20) == 0) { signedIn.remove(one.id()); held.tidy(one.username()); Thread.sleep(5); signedIn.add(one.id()); } }
                            case 9 -> held.tidy();
                            default -> {
                                long used = HeldFiles.usedBytes(held.parcels("lan"));
                                worst.accumulateAndGet(used, Math::max);
                            }
                        }
                    } catch (Refused e) {
                        result = e.reason();
                    } catch (CloseNowException e) {
                        result = "cut";
                    } catch (Throwable e) {
                        result = "BAD " + e;
                    }
                    seen.computeIfAbsent(what + " " + result, x -> new AtomicInteger()).incrementAndGet();
                }
                return null;
            }));
        }
        for (Future<?> one : all) one.get();
        System.out.println("PROBE race " + new TreeMap<>(seen));
        System.out.println("PROBE race worst " + worst + " of " + account);
        signedIn.clear();
        held.tidy();
        try (var files = Files.list(folder)) {
            System.out.println("PROBE race left files=" + files.toList() + " rows=" + database.queryForObject("SELECT COUNT(*) FROM held_parcels", Integer.class)
                    + " running=" + ReflectionTestUtils.getField(held, "running") + " written=" + ReflectionTestUtils.getField(held, "written")
                    + " fetched=" + ReflectionTestUtils.getField(held, "fetched"));
        }
    }

    private static String id() {
        byte[] bytes = new byte[16];
        new SecureRandom().nextBytes(bytes);
        return KeyForms.b64u(bytes);
    }
}
