"""Connections straight between two devices: addresses, listening, dialling and the proof of who is there."""
import hmac
import ipaddress
import logging
import queue
import selectors
import socket
import threading
import time
import uuid

from files import crypto

MAX_ADDRESSES = 8
PROOF_TIMEOUT_SEC = 3
CONNECT_TIMEOUT_SEC = 8
_HELLO = b"CCFS1"
_HELLO_BYTES = len(_HELLO) + 16 + 1 + 32
_MAX_WAITING_PROOFS = 16
# Another device must not be able to make this one connect to the internet.
_NEARBY = [ipaddress.ip_network(text) for text in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16", "fc00::/7", "fe80::/10")]


def is_nearby(address):
    """Whether this is an address of a home, office or VPN network."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(parsed.version == network.version and parsed in network for network in _NEARBY)


def _main_address(family, target):
    """The address this computer uses towards the outside. Nothing is sent."""
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.connect((target, 9))
            return [probe.getsockname()[0]]
    except OSError:
        return []


def own_addresses():
    """This computer's addresses that others can reach nearby, the most useful ones first."""
    found = _main_address(socket.AF_INET, "192.0.2.1")
    try:
        import ifaddr  # Comes with aiortc, which direct mode needs too.

        for adapter in ifaddr.get_adapters():
            found += [ip.ip if ip.is_IPv4 else ip.ip[0] for ip in adapter.ips]
    except (ImportError, OSError) as error:
        logging.warning("Could not list the network addresses (%s)", type(error).__name__)
    usable = [address for address in dict.fromkeys(found) if is_nearby(address) and not address.startswith("fe80:")]
    # Windows gives 169.254 to adapters that are not connected.
    usable.sort(key=lambda address: (address.startswith("169.254."), ":" in address))
    return usable[:MAX_ADDRESSES]


def _read_exactly(connection, size, deadline):
    data = b""
    while len(data) < size:
        connection.settimeout(max(0.01, deadline - time.monotonic()))
        part = connection.recv(size - len(data))
        if not part:
            raise ConnectionError("Closed before the proof")
        data += part
    return data


class Rendezvous:
    """Finds a direct connection to the other device of one transfer, whichever side can reach the other."""

    def __init__(self, secret, transfer_id, role, listen):
        self._secret, self._transfer_id, self._role = secret, transfer_id, role
        self._proven = queue.Queue()
        self._closed = threading.Event()
        self._proofs = threading.Semaphore(_MAX_WAITING_PROOFS)
        self._listener = None
        self.met = False  # Whether any connection was proven.
        self.port = 0
        if listen:
            try:
                self._listener = self._listen()
                self.port = self._listener.getsockname()[1]
                threading.Thread(target=self._accept, name="FilesListen", daemon=True).start()
            except OSError as error:
                logging.warning("Could not listen for a direct connection (%s)", type(error).__name__)

    @property
    def closed(self):
        return self._closed.is_set()

    @staticmethod
    def _listen():
        if socket.has_dualstack_ipv6():
            return socket.create_server(("", 0), family=socket.AF_INET6, dualstack_ipv6=True)
        return socket.create_server(("", 0))

    # Both sides of the proof ------------------------------------------------

    def _accept(self):
        self._listener.settimeout(0.5)  # Closing a socket does not wake a thread that waits for it.
        try:
            while not self._closed.is_set():
                try:
                    connection, _ = self._listener.accept()
                except TimeoutError:
                    continue
                if not self._proofs.acquire(blocking=False):
                    connection.close()
                    continue
                threading.Thread(
                    target=self._check, args=(connection,), name="FilesProof", daemon=True).start()
        except OSError:
            pass  # Closed.
        finally:
            self._listener.close()

    def _check(self, connection):
        """The listening side: the other one has to prove first that it knows the secret."""
        other_role = crypto.RECEIVER if self._role == crypto.SENDER else crypto.SENDER
        expected = (_HELLO + uuid.UUID(self._transfer_id).bytes + bytes([other_role])
                    + crypto.connect_proof(self._secret, self._transfer_id, other_role))
        try:
            hello = _read_exactly(connection, _HELLO_BYTES, time.monotonic() + PROOF_TIMEOUT_SEC)
            if not hmac.compare_digest(hello, expected):
                raise ConnectionError("Wrong proof")
            connection.sendall(crypto.accept_proof(self._secret, self._transfer_id, other_role))
            self._add(connection)
        except OSError as error:
            logging.info("A direct connection was turned away (%s)", type(error).__name__)
            connection.close()
        finally:
            self._proofs.release()

    def dial(self, addresses, port):
        """Try every address at once, in the background."""
        if not 1024 <= port <= 65535:
            return
        for address in [address for address in addresses if is_nearby(address)][:MAX_ADDRESSES]:
            threading.Thread(target=self._dial, args=(address, port), name="FilesDial", daemon=True).start()

    def _dial(self, address, port):
        connection = None
        try:
            connection = socket.create_connection((address, port), timeout=CONNECT_TIMEOUT_SEC)
            deadline = time.monotonic() + PROOF_TIMEOUT_SEC
            connection.sendall(
                _HELLO + uuid.UUID(self._transfer_id).bytes + bytes([self._role])
                + crypto.connect_proof(self._secret, self._transfer_id, self._role))
            answer = _read_exactly(connection, 32, deadline)
            if not hmac.compare_digest(answer, crypto.accept_proof(self._secret, self._transfer_id, self._role)):
                raise ConnectionError("Wrong proof")
            self._add(connection)
        except OSError as error:
            logging.debug("No direct connection to one address (%s)", type(error).__name__)
            if connection is not None:
                connection.close()

    def _add(self, connection):
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.met = True
        self._proven.put(connection)
        if self._closed.is_set():
            self._close_proven()

    # Choosing ---------------------------------------------------------------

    def first(self, timeout):
        """For the sender: the first proven connection, or None when there is none in time."""
        try:
            return self._proven.get(timeout=timeout)
        except queue.Empty:
            return None

    def first_with_data(self, candidates, timeout):
        """For the receiver: the connection the sender chose, which shows by its first record.

        `candidates` is a list the caller keeps between calls. The one returned is taken out of it.
        """
        while not self._proven.empty():
            connection = self._proven.get()
            if connection is not None:
                candidates.append(connection)
        if not candidates:
            self._closed.wait(timeout)
            return None
        with selectors.DefaultSelector() as selector:
            for connection in candidates:
                selector.register(connection, selectors.EVENT_READ)
            ready = [key.fileobj for key, _ in selector.select(timeout)]
        for connection in ready:
            candidates.remove(connection)
            try:
                if connection.recv(1, socket.MSG_PEEK):
                    return connection
            except OSError:
                pass
            connection.close()  # The sender chose another one.
        return None

    def close(self):
        """Stop listening and drop every connection that was not taken."""
        self._closed.set()
        self._proven.put(None)  # Wakes first().
        self._close_proven()

    def _close_proven(self):
        while True:
            try:
                connection = self._proven.get_nowait()
            except queue.Empty:
                self._proven.put(None)
                return
            if connection is not None:
                connection.close()
