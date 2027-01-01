package com.acme.clipcascade.config;

import java.io.IOException;
import java.net.SocketTimeoutException;
import java.nio.ByteBuffer;
import java.time.Duration;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

import org.apache.catalina.Lifecycle;
import org.apache.coyote.ActionCode;
import org.apache.coyote.Adapter;
import org.apache.coyote.CloseNowException;
import org.apache.coyote.InputBuffer;
import org.apache.coyote.ProtocolHandler;
import org.apache.coyote.Request;
import org.apache.coyote.Response;
import org.apache.tomcat.util.net.ApplicationBufferHandler;
import org.apache.tomcat.util.net.SocketEvent;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.embedded.tomcat.TomcatServletWebServerFactory;
import org.springframework.boot.web.server.WebServerFactoryCustomizer;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

import com.acme.clipcascade.utils.IpAddressResolver;

import jakarta.servlet.ServletRequest;

/**
 * Keeps slow visitors from taking all threads, see "Slow visitors" in docs/v1/SHARE.md. Tomcat keeps a thread
 * for as long as a body takes to arrive, and for as long as somebody does not read an answer. So whoever can
 * make it wait needs a place here first, and only half of the threads are for that.
 *
 * This stands between Tomcat's connections and everything that answers, so nothing reads a body past it, whether
 * a page, a filter, or Tomcat itself when nobody wanted the body.
 */
@Component
public class SlowVisitors implements WebServerFactoryCustomizer<TomcatServletWebServerFactory> {

    /** A body may take longer than longestWait when it comes at least at this speed, 4 KiB a second. */
    private static final long NANOSECONDS_FOR_A_BYTE = Duration.ofSeconds(1).toNanos() / (4 << 10);
    /** So long and so much is still read of a body that nobody wants. See also server.tomcat.max-swallow-size. */
    private static final long UNWANTED_WAIT = Duration.ofSeconds(10).toNanos();
    private static final long MOST_UNWANTED = 9 << 20;

    /** The longest name there is. An answer that leads to another page repeats it, and has to fit on its way unread. */
    private static final int LONGEST_HOST = 253;

    static final String RETRY_AFTER_SECONDS = "5";
    private static final String VISIT = SlowVisitors.class.getName();

    private final IpAddressResolver ipAddressResolver;
    private final int places;
    private final long longestWait = Duration.ofSeconds(60).toNanos(); // Tests make it shorter.
    private final Map<String, Integer> taken = new HashMap<>(); // By address.
    private int takenByAll;

    SlowVisitors(IpAddressResolver ipAddressResolver, @Value("${server.tomcat.threads.max}") int threads) {
        this.ipAddressResolver = ipAddressResolver;
        this.places = threads / 2;
    }

    @Override
    public void customize(TomcatServletWebServerFactory factory) {
        factory.addConnectorCustomizers(connector -> {
            connector.addLifecycleListener(event -> {
                if (Lifecycle.AFTER_INIT_EVENT.equals(event.getType())) {
                    ProtocolHandler protocol = connector.getProtocolHandler();
                    protocol.setAdapter(new Door(protocol.getAdapter()));
                }
            });
            // Words around the pieces of a body. Nobody needs them, and Tomcat reads all of them, 8 KiB, before a Visit
            // sees how long it took. 1 is the least for those at the end, because 0 is no limit there.
            connector.setProperty("maxExtensionSize", "0");
            connector.setProperty("maxTrailerSize", "1");
        });
    }

    /**
     * Whether there is a place for whoever asks this. It is theirs until the answer is out. For what everybody can
     * ask, because its answer may never be read.
     */
    static boolean letIn(ServletRequest request) {
        return !(request.getAttribute(VISIT) instanceof Visit visit) || visit.takesPlace();
    }

    /** An address gets as many places as are left for all others: a hundred when nobody else has one, and never all. */
    synchronized boolean enter(String address) {
        int own = taken.getOrDefault(address, 0);
        if (own >= places - takenByAll) {
            return false;
        }
        taken.put(address, own + 1);
        takenByAll++;
        return true;
    }

    synchronized void leave(String address) {
        taken.computeIfPresent(address, (one, own) -> own == 1 ? null : own - 1);
        takenByAll--;
    }

    /** One request with its body. */
    private final class Visit implements InputBuffer, ApplicationBufferHandler {

        private final Request request;
        private final Response response;
        private final InputBuffer body;
        private String place; // The address that has it, null without one.
        private long waited;
        private ByteBuffer unwanted;

        private Visit(Request request, Response response) {
            this.request = request;
            this.response = response;
            body = request.getInputBuffer();
        }

        private boolean takesPlace() {
            if (place == null) {
                request.action(ActionCode.REQ_HOST_ADDR_ATTRIBUTE, request);
                String address = ipAddressResolver.placeKey(request.remoteAddr().toString(),
                        Collections.list(request.getMimeHeaders().values(IpAddressResolver.HEADER)));
                place = enter(address) ? address : null;
            }
            return place != null;
        }

        private void leaves() {
            if (place != null) {
                leave(place);
            }
        }

        /** Answers when something has come, however little, or when it is over. */
        @Override
        public int doRead(ApplicationBufferHandler handler) throws IOException {
            long began = System.nanoTime();
            int got;
            try {
                got = body.doRead(handler);
            } catch (SocketTimeoutException e) {
                throw cut();
            }
            waited += System.nanoTime() - began;
            if (waited - longestWait > request.getBytesRead() * NANOSECONDS_FOR_A_BYTE) {
                throw cut();
            }
            return got;
        }

        /** Like a line that breaks. An answer would only confuse whoever reads the body and gives one as well. */
        private IOException cut() {
            request.action(ActionCode.CLOSE_NOW, null);
            return new CloseNowException();
        }

        @Override
        public int available() {
            return body.available();
        }

        /**
         * The answer is out, but perhaps nobody wanted the body. A little of it is still read, or an app that is
         * sending would only see a broken connection and not the answer.
         */
        private void readsTheRest() {
            AtomicBoolean isCut = new AtomicBoolean();
            response.action(ActionCode.IS_ERROR, isCut);
            if (isCut.get() || request.isFinished()) {
                return;
            }
            long until = waited + UNWANTED_WAIT;
            long most = request.getBytesRead() + MOST_UNWANTED;
            try {
                // Who still waits to be asked for the body will not send it after an answer.
                while (!request.hasExpectation() && waited < until && request.getBytesRead() < most
                        && request.doRead(this) >= 0 && !request.isFinished()) {
                    // It goes nowhere.
                }
            } catch (IOException e) {
                // Too slow, or gone.
            }
            if (!request.isFinished()) {
                request.action(ActionCode.DISABLE_SWALLOW_INPUT, null); // Or Tomcat would go on reading.
            }
        }

        @Override
        public void setByteBuffer(ByteBuffer buffer) {
            unwanted = buffer;
        }

        @Override
        public ByteBuffer getByteBuffer() {
            return unwanted;
        }

        @Override
        public void expand(int size) {
            // Only for heads.
        }
    }

    /** What Tomcat calls for each request. */
    private final class Door implements Adapter {
        private final Adapter inside;

        private Door(Adapter inside) {
            this.inside = inside;
        }

        @Override
        public void service(Request request, Response response) throws Exception {
            Visit visit = new Visit(request, response);
            if (request.serverName().getLength() > LONGEST_HOST) {
                refuse(request, response, HttpStatus.BAD_REQUEST);
                return;
            }
            if (!request.isFinished() && !visit.takesPlace()) { // Before anybody makes a session for it.
                response.setHeader(HttpHeaders.RETRY_AFTER, RETRY_AFTER_SECONDS);
                refuse(request, response, HttpStatus.SERVICE_UNAVAILABLE);
                return;
            }
            request.setInputBuffer(visit);
            request.setAttribute(VISIT, visit);
            try {
                inside.service(request, response);
                visit.readsTheRest();
            } finally {
                request.setInputBuffer(visit.body); // Tomcat uses it again for the next request.
                visit.leaves();
            }
        }

        /** Tomcat sends it, and closes the connection when there is a body, without reading that. */
        private static void refuse(Request request, Response response, HttpStatus status) {
            response.setStatus(status.value());
            response.setContentLength(0);
            request.action(ActionCode.DISABLE_SWALLOW_INPUT, null);
        }

        @Override
        public boolean prepare(Request request, Response response) throws Exception {
            return inside.prepare(request, response);
        }

        @Override
        public boolean asyncDispatch(Request request, Response response, SocketEvent status) throws Exception {
            return inside.asyncDispatch(request, response, status);
        }

        @Override
        public void log(Request request, Response response, long time) {
            inside.log(request, response, time);
        }

        @Override
        public void checkRecycled(Request request, Response response) {
            inside.checkRecycled(request, response);
        }

        @Override
        public String getDomain() {
            return inside.getDomain();
        }
    }
}
