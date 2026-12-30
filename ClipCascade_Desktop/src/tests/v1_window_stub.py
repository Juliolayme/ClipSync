"""Stands in for the history window: a second process that records what it is told."""


def run(connection, options):
    if options is None:  # Started ahead.
        try:
            assert "language" in connection.recv()
        except (EOFError, OSError):
            return
    connection.send({"op": "list", "seq": 1})
    answer = connection.recv()
    connection.send({"op": "copy", "seq": 2, "id": answer["value"]["items"][0]["id"]})
    connection.recv()
    while True:
        message = connection.recv()
        if message.get("event") == "focus":
            connection.send({"op": "pin", "seq": 3, "id": answer["value"]["items"][0]["id"], "pinned": True})
        elif message.get("event") == "close":
            return


def wait_to_be_closed(connection, options):
    """Stands in for the window with a code for a phone."""
    connection.send({"op": "new", "seq": 1})
    while connection.recv().get("event") != "close":
        pass
