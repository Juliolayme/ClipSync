"""Remembers the server at home and finds it again after its address has changed. See docs/v1/GROUP3.md.

The app calls before_connecting() and connected() around each connection, on the thread that connects.
"""
import logging
import queue
import threading
import time

from files.network import own_addresses
from finding import identity
from finding.search import home_networks, look_around

SEARCH_AT_SEC = (20, 60, 120, 300)  # After the server was lost,
SEARCH_EVERY_SEC = 900  # and then for as long as it is gone.
BETWEEN_SEARCHES_SEC = 10
MAX_CANDIDATES = 8


def first_proven(urls, server_id):
    """The first of these addresses where the server proves its key, or None. A few seconds at most."""
    urls = list(dict.fromkeys(urls))[:MAX_CANDIDATES]
    results = queue.SimpleQueue()

    def ask(url):
        try:
            results.put(url if identity.ask_who(url) == server_id else None)
        except ConnectionError:
            results.put(None)

    for url in urls:
        threading.Thread(target=ask, args=(url,), name="AskServer", daemon=True).start()
    return next((url for _ in urls if (url := results.get()) is not None), None)


def find_again(server_id, before, last):
    """Where the server is now, or None.

    On the server's own computer it answers in every network, also in those of Docker and Hyper-V, whose addresses
    change with every start of Windows. So one next to the last address comes first.
    """
    urls = [before] if before and identity.is_home_server(before) else []
    if (found := first_proven(urls, server_id)) is not None:
        return found
    # Never one with https: the certificate says who that is, and a person has to choose it.
    urls = [answer.url for answer in look_around()
            if answer.id == server_id and identity.is_home_server(answer.url)]
    near = [url for url in urls if url.rpartition(".")[0] == last.rpartition(".")[0]]
    return first_proven(near, server_id) or first_proven(urls, server_id)


def forget(config):
    """Before signing in and after signing out. What stays: who the server was and where, for the list and is_stranger()."""
    config.data.update(server_id="", server_url_before="")


def is_stranger(config, url):
    """Whether another device than before answers at an address where this app was signed in. Before the
    password goes there again, a person has to say that the server was set up anew.

    Raises Unreachable. Then nothing may be sent either: a false server can keep silent when asked for a proof
    and show its sign-in page a moment later. After a proof everything that is sent while signing in needs its own.
    """
    data, url = config.data, url.rstrip("/")
    if url != data["server_known_at"] or not identity.is_home_server(url):
        return False
    try:
        if identity.ask_who(url) != data["server_known"]:
            return True
    except identity.NotProven:
        return True
    data["server_id"] = data["server_known"]
    return False


class HomeServer:
    def __init__(self, config, tell):
        self._config = config
        self._tell = tell  # tell("moved") or tell("stranger"), once each time it happens.
        self._found()

    def _found(self):
        self._lost_at = self._searched_at = self._networks = None
        self._searches = 0  # Of those in SEARCH_AT_SEC.
        self._told_stranger = False

    def before_connecting(self):
        """Raises unless the server may get the cookie. Can change the address first."""
        try:
            identity.require(self._config)
        except ConnectionError as error:
            if self._is_time() and self._look_again():
                return
            if isinstance(error, identity.NotProven) and self._searched_at is not None and not self._told_stranger:
                self._told_stranger = True
                self._tell("stranger")
            raise

    def connected(self, save):
        """The server has taken the cookie. `save` is False while the sign-in is still to be saved as a whole."""
        self._found()
        data = self._config.data
        url = data["server_url"].rstrip("/")
        if data["server_id"] or not identity.is_home_server(url):
            return
        try:
            server_id = identity.ask_who(url)
        except ConnectionError:
            return  # It does not do this. All stays as it was before there was such a thing.
        logging.info("This server can be found again when its address changes")
        kept = {"server_id": server_id, "server_known": server_id, "server_known_at": url}
        if save:
            self._config.save_preferences(kept)
        data.update(kept)

    def _is_time(self):
        now, networks = time.monotonic(), home_networks()
        if self._lost_at is None:
            self._lost_at, self._networks = now, networks
            return False
        if not networks:
            return False
        lost_for = now - self._lost_at
        if self._searches < len(SEARCH_AT_SEC):
            due = lost_for >= SEARCH_AT_SEC[self._searches]
        else:
            due = now - self._searched_at >= SEARCH_EVERY_SEC
        recently = self._searched_at is not None and now - self._searched_at < BETWEEN_SEARCHES_SEC
        if not due and (networks == self._networks or recently):
            return False
        while self._searches < len(SEARCH_AT_SEC) and lost_for >= SEARCH_AT_SEC[self._searches]:
            self._searches += 1
        self._searched_at, self._networks = now, networks
        return True

    def _look_again(self):
        """Returns whether the server is there, perhaps at another address."""
        data = self._config.data
        server_id, old = data["server_id"], data["server_url"]
        found = find_again(server_id, data["server_url_before"], old)
        if found is None or (data["server_id"], data["server_url"]) != (server_id, old):
            return False  # Nothing, or somebody has signed out meanwhile.
        if found != old.rstrip("/"):
            logging.info("The server is at another address now")
            if not self._config.change_server_address(found):
                logging.warning("The new address could not be saved. After a restart the app looks for it again")
            self._tell("moved")
        return True


def servers_nearby(known_id):
    """Yields servers as {"name", "url", "id", "known"}, as they are found. For the sign-in window.

    Each proved its id at its address. What it is called is its own word, so the window shows the address too.
    """
    results = queue.SimpleQueue()

    def ask(answer):
        if answer.url.startswith("https://"):
            # Its certificate may be one that the person has to choose first. Signing in checks that as always,
            # and until then nothing says that this is a known one.
            results.put((answer, False))
            return
        try:
            results.put((answer, identity.ask_who(answer.url) == answer.id))
        except ConnectionError:
            results.put((answer, False))

    def look():
        count = 0
        for answer in look_around():
            count += 1
            threading.Thread(target=ask, args=(answer,), name="AskServer", daemon=True).start()
        results.put(count)

    threading.Thread(target=look, name="LookAround", daemon=True).start()
    done, count, own = 0, None, None
    while done != count:
        result = results.get()
        if isinstance(result, int):
            count = result
            continue
        done += 1
        answer, proven = result
        url = answer.url
        if url.startswith("https://"):
            yield {"name": answer.name, "url": url, "id": answer.id, "known": False}
        elif proven:
            own = own_addresses() if own is None else own
            _, host, port = url.replace("//", "").split(":")
            # This computer's own address can change. The name for itself never does.
            url = f"http://localhost:{port}" if host in own else url
            yield {"name": answer.name, "url": url, "id": answer.id, "known": answer.id == known_id}
