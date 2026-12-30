package com.acme.clipcascade.config;

import org.apache.tomcat.util.net.AbstractEndpoint.Handler.SocketState;
import org.apache.tomcat.util.net.SocketEvent;
import org.apache.tomcat.util.net.SocketWrapperBase;
import org.apache.tomcat.websocket.server.WsHttpUpgradeHandler;

/**
 * Tomcat's own part of one WebSocket, with what it does not tell a handler of messages: every frame that
 * goes through, also the pings it answers by itself, and when it has really let go of the connection.
 * Tomcat makes it, see {@link ShareFilter}.
 */
public class ShareUpgradeHandler extends WsHttpUpgradeHandler {

    private ShareLine line;
    private volatile SocketWrapperBase<?> socket;
    private volatile boolean isDestroyed;

    void belongsTo(ShareLine line) {
        this.line = line;
        line.goesThrough(this);
    }

    @Override
    public void setSocketWrapper(SocketWrapperBase<?> socketWrapper) {
        super.setSocketWrapper(socketWrapper);
        socket = socketWrapper;
    }

    /**
     * Runs on one of the threads that answer every request of this server. The answer to a ping is written
     * right here, and that waits when the visitor does not read. So only a few of these threads are for the
     * Share page, and whoever finds none has to try again in a moment without keeping one.
     */
    @Override
    public SocketState upgradeDispatch(SocketEvent event) {
        if (event != SocketEvent.OPEN_READ) {
            return super.upgradeDispatch(event);
        }
        if (!line.beginsReading()) {
            line.inAMoment(this::readAgain);
            return SocketState.SUSPENDED; // Tomcat waits until it is told to look again.
        }
        try {
            return super.upgradeDispatch(event);
        } finally {
            line.endsReading();
        }
    }

    private void readAgain() {
        SocketWrapperBase<?> now = socket;
        if (now != null && !now.isClosed()) {
            now.registerReadInterest();
        }
    }

    @Override
    public void destroy() {
        super.destroy();
        isDestroyed = true;
        line.isGone();
    }

    /** Tomcat only calls destroy() when it was reading at the end. */
    boolean isClosed() {
        SocketWrapperBase<?> now = socket;
        return isDestroyed || now != null && now.isClosed();
    }

    /** What went through in both directions, with something for each frame. */
    long traffic() {
        return getUpgradeInfo().getBytesReceived() + getUpgradeInfo().getBytesSent()
                + ShareLine.FRAME_COST * (getUpgradeInfo().getMsgsReceived() + getUpgradeInfo().getMsgsSent());
    }
}
