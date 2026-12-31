"""Read pictures in a process of their own: a damaged one must not take the app down with it."""
import importlib.util
import io
import multiprocessing
import os
import threading

from ocr.reading import data_folder, read_picture

TIME_LIMIT_SEC = 30

DONE = "done"
STOPPED = "stopped"  # By the user, or because the window is gone.
SLOW = "slow"
FAILED = "failed"


def is_available():
    """The Windows app brings what is needed along; the others do not yet."""
    return importlib.util.find_spec("tesserocr") is not None and os.path.exists(
        os.path.join(data_folder(), "vie.traineddata"))


def _work(connection):
    """The other process. It reads one picture and ends."""
    from PIL import Image

    # Tesseract cannot open a path with Vietnamese letters on Windows, such as a user's folder. "." always works.
    os.chdir(data_folder())
    with Image.open(io.BytesIO(connection.recv_bytes())) as image:
        text = read_picture(image, folder=".")
    connection.send(text)


class PictureReader:
    """Reads one picture at a time. A new one ends the one before."""

    def __init__(self, work=_work, time_limit=TIME_LIMIT_SEC):
        self._work, self._time_limit = work, time_limit
        self._lock = threading.Lock()  # Guards the current process.
        self._process = None

    def read(self, content):
        """Wait for the text on an image given as file bytes. Returns (state, text)."""
        context = multiprocessing.get_context("spawn")
        connection, other_end = context.Pipe()
        process = context.Process(target=self._work, args=(other_end,), name="ClipCascadeReading", daemon=True)
        with self._lock:
            self._end()
            process.start()
            self._process = process
        other_end.close()
        too_long = threading.Event()

        def give_up():
            too_long.set()
            process.terminate()  # Which ends the wait below, wherever it is.

        timer = threading.Timer(self._time_limit, give_up)
        timer.daemon = True
        timer.start()
        state, text = FAILED, ""
        try:
            connection.send_bytes(content)
            state, text = DONE, connection.recv()
        except (EOFError, OSError):
            pass  # It ended without an answer: stopped, or the picture was too much for it.
        finally:
            timer.cancel()
            connection.close()
            with self._lock:
                stopped = self._process is not process
                if not stopped:
                    self._end()
        if state != DONE:
            state = STOPPED if stopped else SLOW if too_long.is_set() else FAILED
        return state, text

    def stop(self):
        with self._lock:
            self._end()

    def _end(self):
        process, self._process = self._process, None
        if process is not None:
            process.terminate()
            process.join(timeout=2)
