package com.acme.clipcascade.model;

/**
 * Where people without an account can leave files for the device that made it, see docs/v1/HELD.md, section 6.
 *
 * @param device    its id in /my-devices
 * @param mostBytes how much may come through it altogether
 * @param cameBytes how much has come, what broke off on the way included
 * @param endsAt    in milliseconds
 */
public record HeldInbox(String id, String username, String device, long mostBytes, long cameBytes, long endsAt) {

    @Override
    public String toString() {
        return "HeldInbox[" + id + "]";
    }
}
