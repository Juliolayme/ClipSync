package com.acme.clipcascade.config;

import org.springframework.stereotype.Component;

/** What someone on the Share page may use. Everything asks here, so that it can depend on the account later. */
@Component
public class ShareLimits {

    private static final int SOCKETS_PER_ADDRESS = 10;
    private static final int SOCKETS_PER_ADDRESS_SIGNED_IN = 30;

    private final ClipCascadeProperties clipCascadeProperties;

    public ShareLimits(ClipCascadeProperties clipCascadeProperties) {
        this.clipCascadeProperties = clipCascadeProperties;
    }

    /** How much one pair may send through the server. 0 is nothing, -1 no limit. The username is null for guests. */
    long relayLimitBytes(String username) {
        return username == null ? clipCascadeProperties.getShareGuestRelayLimitInBytes()
                : clipCascadeProperties.getFileRelayLimitInBytes();
    }

    /** Two people share the larger of their limits. */
    long relayLimitBytes(String oneUsername, String otherUsername) {
        long one = relayLimitBytes(oneUsername);
        long other = relayLimitBytes(otherUsername);
        return one < 0 || other < 0 ? -1 : Math.max(one, other);
    }

    int socketsPerAddress(String username) {
        return username == null ? SOCKETS_PER_ADDRESS : SOCKETS_PER_ADDRESS_SIGNED_IN;
    }
}
