package com.acme.clipcascade;

import static org.junit.jupiter.api.Assertions.*;

import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

import org.junit.jupiter.api.Test;

import com.acme.clipcascade.service.DeviceLinkService;
import com.acme.clipcascade.service.DeviceLinkService.Claim;
import com.acme.clipcascade.service.DeviceLinkService.ClaimResult;
import com.acme.clipcascade.service.DeviceLinkService.Finish;
import com.acme.clipcascade.service.DeviceLinkService.State;

/** The rules of a link that do not need a running server: its times, its limits, and who comes first. */
class DeviceLinkServiceTests {

    private static final byte[] KEY = bytes(1);
    private static final byte[] TICKET = bytes(2);
    private static final byte[] OTHER = bytes(3);

    // Starts just before the clock of the JVM would run over, which it may do.
    private final AtomicLong nanoTime = new AtomicLong(Long.MAX_VALUE - 1_000_000_000L);
    private final DeviceLinkService links = new DeviceLinkService(nanoTime::get);

    private static byte[] bytes(int value) {
        byte[] bytes = new byte[32];
        Arrays.fill(bytes, (byte) value);
        return bytes;
    }

    private static byte[] verifier() {
        try {
            return MessageDigest.getInstance("SHA-256").digest(KEY);
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    private void pass(double seconds) {
        nanoTime.addAndGet((long) (seconds * 1_000_000_000L));
    }

    private String create(String username, String loginId) {
        return links.create(username, loginId, loginId, verifier(), "box of " + loginId);
    }

    private Claim claim(String id) {
        return links.claim(id, KEY, TICKET, "phone", "android", null);
    }

    private State state(String id) {
        return links.status(id, "computer").state();
    }

    private String approved() {
        String id = create("lan", "computer");
        assertTrue(links.approve(id, "computer", claim(id).number(), null, null));
        return id;
    }

    private static <T> List<T> together(int threads, Callable<T> action) throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        try {
            CyclicBarrier start = new CyclicBarrier(threads);
            List<Future<T>> running = new ArrayList<>();
            for (int i = 0; i < threads; i++) {
                running.add(pool.submit(() -> {
                    start.await(10, TimeUnit.SECONDS);
                    return action.call();
                }));
            }
            List<T> results = new ArrayList<>();
            for (Future<T> result : running) {
                results.add(result.get(10, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    void eachStepHasItsOwnTime() {
        String id = create("lan", "computer");
        assertTrue(id.matches("[A-Za-z0-9_-]{22}"), id);
        pass(119.9);
        assertEquals(State.WAITING, state(id));
        String number = claim(id).number();
        pass(59.9);
        assertEquals(State.CLAIMED, state(id));
        assertEquals(State.CLAIMED, links.finish(id, TICKET).state());
        assertTrue(links.approve(id, "computer", number, null, null));
        pass(59.9);
        assertEquals(State.APPROVED, state(id));
        assertEquals("box of computer", links.finish(id, TICKET).signIn().box());
        assertTrue(links.done(id));
        pass(29.9);
        assertEquals(State.DONE, state(id));
        pass(0.1);
        assertEquals(State.GONE, state(id));
    }

    @Test
    void nothingWorksAfterItsTime() {
        String id = create("lan", "computer");
        pass(120);
        assertEquals(State.GONE, state(id));
        assertEquals(ClaimResult.GONE, claim(id).result());

        id = create("lan", "computer");
        String number = claim(id).number();
        pass(60);
        assertEquals(State.GONE, state(id));
        assertEquals(ClaimResult.GONE, claim(id).result());
        assertFalse(links.approve(id, "computer", number, null, null));
        assertEquals(State.GONE, links.finish(id, TICKET).state());

        id = approved();
        pass(30);
        assertTrue(links.approve(id, "computer", links.status(id, "computer").number(), null, null), "a repeated yes is no error");
        assertEquals(ClaimResult.CLAIMED, claim(id).result());
        pass(30);
        assertEquals(State.GONE, links.finish(id, TICKET).state(), "repeating a step gives no more time");
        assertEquals(State.GONE, state(id));
    }

    @Test
    void aPhoneThatIsBeingLetInTooSlowlyIsNotLetIn() {
        String id = approved();
        assertNotNull(links.finish(id, TICKET).signIn());
        pass(60);
        links.removeExpired();
        assertFalse(links.done(id));
    }

    @Test
    void aPhoneCanLeaveAndTheComputerLearnsIt() {
        String id = create("lan", "computer");
        assertFalse(links.leave(id, TICKET), "it is nobody's link yet");
        String number = claim(id).number();
        assertFalse(links.leave(id, OTHER));
        assertEquals(State.CLAIMED, state(id));
        assertTrue(links.leave(id, TICKET));
        assertEquals(State.LEFT, state(id));
        assertNull(links.status(id, "computer").number());
        assertEquals(State.GONE, links.status(id, "laptop").state(), "nobody else learns it");
        assertFalse(links.approve(id, "computer", number, null, null), "a yes that comes too late");
        assertEquals(ClaimResult.GONE, claim(id).result());
        assertEquals(State.GONE, links.finish(id, TICKET).state());
        pass(20);
        assertTrue(links.leave(id, TICKET), "saying it again is no error");
        pass(10);
        assertEquals(State.GONE, state(id));
        assertFalse(links.leave(id, TICKET));

        id = approved();
        assertTrue(links.leave(id, TICKET), "also after a yes");
        assertEquals(State.GONE, links.finish(id, TICKET).state());
        assertNotNull(create("lan", "computer"));
        assertEquals(State.GONE, state(id), "a new code takes its place");
    }

    @Test
    void aPhoneThatLeavesWhileItIsLetInIsNotLetIn() {
        String id = approved();
        assertNotNull(links.finish(id, TICKET).signIn());
        assertTrue(links.leave(id, TICKET));
        assertFalse(links.done(id), "its session has to end");
        links.failed(id);
        assertEquals(State.LEFT, state(id));

        id = approved();
        links.finish(id, TICKET);
        assertTrue(links.done(id));
        assertFalse(links.leave(id, TICKET), "it is signed in and has to sign out");
        assertEquals(State.DONE, state(id));
    }

    @Test
    void aNewLinkOfTheSameLoginReplacesTheOldOne() {
        String old = create("lan", "computer");
        String other = create("lan", "laptop");
        String id = create("lan", "computer");
        assertEquals(State.GONE, state(old));
        assertEquals(ClaimResult.GONE, claim(old).result());
        assertEquals(State.WAITING, state(id));
        assertEquals(State.WAITING, links.status(other, "laptop").state());
    }

    @Test
    void aUserHasAtMostTenLinksAndTheServerAThousand() {
        for (int user = 0; user < 100; user++) {
            for (int login = 0; login < 10; login++) {
                assertNotNull(create("user" + user, user + "/" + login));
            }
            if (user == 0) {
                assertNull(create("user0", "one more"));
                assertNotNull(create("user0", "0/3"), "replacing is always possible");
            }
        }
        assertNull(create("someone else", "computer"));
        pass(120);
        assertNotNull(create("someone else", "computer"), "links that ran out take no place");
        assertNotNull(create("user0", "one more"));
    }

    @Test
    void onlySomeoneWhoSawTheCodeGetsAnswersAndFiveWrongKeysEndTheLink() {
        String id = create("lan", "computer");
        for (int i = 0; i < 4; i++) {
            assertEquals(ClaimResult.WRONG_KEY, links.claim(id, OTHER, TICKET, "x", "android", null).result());
        }
        assertEquals(State.WAITING, state(id));
        assertNotNull(claim(id).number());
        assertEquals(ClaimResult.WRONG_KEY, links.claim(id, OTHER, TICKET, "x", "android", null).result(), "also once claimed");
        assertEquals(ClaimResult.GONE, claim(id).result());
        assertEquals(State.GONE, state(id));
        assertEquals(ClaimResult.GONE, links.claim("A".repeat(22), KEY, TICKET, "x", "android", null).result());
    }

    @Test
    void theFirstPhoneKeepsTheLink() {
        String id = create("lan", "computer");
        Claim first = claim(id);
        assertTrue(first.number().matches("\\d{4}"));
        assertEquals(first, links.claim(id, KEY, TICKET, "another name", "windows", null));
        assertEquals(ClaimResult.TAKEN, links.claim(id, KEY, OTHER, "thief", "android", null).result());
        assertEquals("phone", links.status(id, "computer").name());
        assertEquals("android", links.status(id, "computer").kind());
        assertEquals(first.number(), links.status(id, "computer").number());

        assertEquals(State.GONE, links.finish(id, OTHER).state());
        assertEquals(State.CLAIMED, links.finish(id, TICKET).state(), "a wrong ticket takes nothing from the right one");
    }

    @Test
    void finishBeforeAnybodyClaimed() {
        String id = create("lan", "computer");
        assertEquals(State.GONE, links.finish(id, TICKET).state());
        assertEquals(State.WAITING, state(id));
    }

    @Test
    void ofManyPhonesAtOnceExactlyOneGetsTheLink() throws Exception {
        AtomicLong next = new AtomicLong();
        for (int round = 0; round < 200; round++) {
            String id = create("lan", "computer");
            List<ClaimResult> results = together(4,
                    () -> links.claim(id, KEY, bytes((int) (next.incrementAndGet() % 100)), "phone", "android", null).result());
            assertEquals(1, results.stream().filter(ClaimResult.CLAIMED::equals).count());
            assertEquals(3, results.stream().filter(ClaimResult.TAKEN::equals).count());
        }
    }

    @Test
    void theSignInIsHandedOutOnce() throws Exception {
        for (int round = 0; round < 200; round++) {
            String id = approved();
            List<Finish> results = together(4, () -> links.finish(id, TICKET));
            assertEquals(1, results.stream().filter(finish -> finish.signIn() != null).count());
            assertEquals(3, results.stream().filter(finish -> finish.state() == State.GONE).count());
            assertTrue(links.done(id));
            assertEquals(State.GONE, links.finish(id, TICKET).state());
        }
    }

    @Test
    void onlyTheLoginThatMadeALinkCanSeeApproveOrEndIt() {
        String id = create("lan", "computer");
        String number = claim(id).number();
        assertEquals(State.GONE, links.status(id, "laptop").state());
        assertNull(links.status(id, "laptop").number());
        assertFalse(links.approve(id, "laptop", number, null, null));
        links.end(id, "laptop");
        assertEquals(State.CLAIMED, state(id));
        assertFalse(links.approve(id, "computer", number.equals("0000") ? "0001" : "0000", null, null));
        assertFalse(links.approve(id, "computer", null, null, null));
        assertEquals(State.CLAIMED, state(id));
        links.end(id, "computer");
        assertEquals(State.GONE, state(id));
        assertEquals(State.GONE, links.finish(id, TICKET).state());
    }

    @Test
    void aLinkThatNobodyClaimedCannotBeApproved() {
        String id = create("lan", "computer");
        for (String number : new String[] { null, "", "null", "0000" }) {
            assertFalse(links.approve(id, "computer", number, null, null));
        }
        assertEquals(State.WAITING, state(id));
    }

    @Test
    void linksEndWithTheirLoginAlsoWhileAPhoneIsBeingLetIn() {
        List<Runnable> endings = List.of(
                () -> links.endLogin("computer"),
                () -> assertEquals("result", links.endUser("lan", () -> "result")),
                () -> links.endAll(() -> { }),
                () -> links.end(links.create("lan", "computer", "computer", verifier(), "box"), "computer"));
        for (Runnable ending : endings) {
            String others = create("minh", "tablet");
            String id = approved();
            ending.run();
            assertEquals(State.GONE, state(id));
            assertEquals(State.GONE, links.finish(id, TICKET).state());
            if (ending != endings.get(2)) {
                assertEquals(State.WAITING, links.status(others, "tablet").state());
            }

            id = approved();
            assertNotNull(links.finish(id, TICKET).signIn());
            ending.run();
            assertFalse(links.done(id), "the session that was made meanwhile has to end");
        }
    }

    @Test
    void noLinkCanBeMadeOrUsedWhileTheLoginsOfItsUserEnd() throws Exception {
        String id = approved();
        List<Boolean> order = new ArrayList<>();
        Thread phone = new Thread(() -> order.add(links.finish(id, TICKET).signIn() == null));
        links.endUser("lan", () -> {
            phone.start();
            try {
                phone.join(300);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            assertTrue(order.isEmpty(), "waits until the logins have ended");
            return null;
        });
        phone.join(10_000);
        assertEquals(List.of(true), order);
    }

    @Test
    void numbersHaveFourDigitsAndTheSignInIsNotPrinted() {
        boolean leadingZero = false;
        for (int i = 0; i < 1000; i++) {
            String number = claim(create("lan", "computer")).number();
            assertTrue(number.matches("\\d{4}"), number);
            leadingZero |= number.startsWith("0");
        }
        assertTrue(leadingZero);
        assertFalse(links.finish(approved(), TICKET).toString().contains("box of"));
    }
}
