package com.acme.clipcascade.config;

import org.springframework.stereotype.Component;

import com.acme.clipcascade.config.TrafficBudget.UsedUp;

/** What someone on the Share page may use. Everything asks here, so that it can depend on the account later. */
@Component
public class ShareLimits {

    // Mobile networks put thousands of people behind one address.
    private static final int SOCKETS_PER_ADDRESS = 40;
    private static final int SOCKETS_PER_ADDRESS_SIGNED_IN = 60;

    /**
     * How much one pair may send through the server and whose day it counts for. 0 is nothing, -1 no
     * limit. When it is nothing only because something is used up, that is named.
     */
    record Relay(long bytes, String payer, UsedUp usedUp) {
        static final Relay NONE = new Relay(0, "", null);

        private boolean isMoreThan(Relay other) {
            if (bytes == 0 && other.bytes == 0) {
                return other.usedUp == null; // Whoever has nothing can at least say why.
            }
            return bytes < 0 || other.bytes >= 0 && bytes >= other.bytes;
        }
    }

    private final ClipCascadeProperties clipCascadeProperties;
    private final TrafficBudget budget;

    public ShareLimits(ClipCascadeProperties clipCascadeProperties, TrafficBudget budget) {
        this.clipCascadeProperties = clipCascadeProperties;
        this.budget = budget;
    }

    /**
     * Two people get the larger one of what each could get alone. What they had before their lines broke
     * counts: the limit is for all of it, but the budget has it already.
     */
    Relay relay(ShareConnection one, ShareConnection other, long before) {
        Relay first = relay(one, before);
        Relay second = relay(other, before);
        return first.isMoreThan(second) ? first : second;
    }

    private Relay relay(ShareConnection visitor, long before) {
        boolean isGuest = visitor.username() == null;
        long limit = isGuest ? clipCascadeProperties.getShareGuestRelayLimitInBytes()
                : clipCascadeProperties.getFileRelayLimitInBytes();
        String payer = isGuest ? TrafficBudget.address(visitor.address()) : TrafficBudget.account(visitor.username());
        TrafficBudget.Left left = budget.relayLeft(payer);
        if (limit == 0 || left.bytes() < 0) {
            return new Relay(limit, payer, null);
        }
        long fits = withoutFrames(left.bytes());
        return fits == 0 ? new Relay(0, payer, left.usedUp())
                : new Relay(limit < 0 ? before + fits : Math.min(limit, before + fits), payer, null);
    }

    /** A limit for files, with what surrounds them on the way. */
    static long withFrames(long bytes) {
        return bytes == 0 ? 0 : bytes + bytes / 1_000 + (64 << 10);
    }

    private static long withoutFrames(long bytes) {
        return Math.max(0, (bytes - (64 << 10)) / 1_001 * 1_000);
    }

    int socketsPerAddress(String username) {
        return username == null ? SOCKETS_PER_ADDRESS : SOCKETS_PER_ADDRESS_SIGNED_IN;
    }
}
