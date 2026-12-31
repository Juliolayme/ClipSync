"""Read pictures in a process of their own: a damaged one must not take the app down with it."""
import importlib.util
import io
import multiprocessing
import multiprocessing.connection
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


def _run(work, connection):
    try:
        connection.send("ready")
        work(connection)
    except Exception:
        # Without a console, an error that leaves this process opens a window that nobody asked for.
        pass  # The app sees that no answer came. What went wrong could quote the picture, so it is not logged.


class Job:
    """One picture being read, or about to be."""
    process = None


class PictureReader:
    """Reads one picture at a time. A new one ends the one before."""

    def __init__(self, work=_work, time_limit=TIME_LIMIT_SEC):
        self._work, self._time_limit = work, time_limit
        self._lock = threading.Lock()  # Guards the current job and its process.
        self._job = None

    def begin(self):
        """End what is being read, and return the job to give to read(). From here on stop() is about this one."""
        with self._lock:
            self._end()
            self._job = Job()
            return self._job

    def read(self, content, job=None):
        """Wait for the text on an image given as file bytes. Returns (state, text)."""
        job = job or self.begin()
        context = multiprocessing.get_context("spawn")
        connection, other_end = context.Pipe()
        process = context.Process(
            target=_run, args=(self._work, other_end), name="ClipCascadeReading", daemon=True)
        too_long = threading.Event()

        def give_up():
            too_long.set()
            process.terminate()

        timer = threading.Timer(self._time_limit, give_up)
        timer.daemon = True
        state, text = FAILED, ""
        try:
            with self._lock:
                if self._job is not job:
                    return STOPPED, ""
                process.start()
                job.process = process
            other_end.close()
            timer.start()
            # Until it is ready, Windows keeps its end of the pipe open in this process too. If it dies before
            # that, the pipe never closes, so look at the process as well.
            multiprocessing.connection.wait([connection, process.sentinel])
            if connection.poll():
                connection.recv()
                connection.send_bytes(content)
                state, text = DONE, connection.recv()
        except (EOFError, OSError):
            pass  # It ended without an answer: stopped, or the picture was too much for it.
        finally:
            timer.cancel()
            connection.close()
            other_end.close()
            with self._lock:
                stopped = self._job is not job
                if not stopped:
                    self._end()
        if state != DONE:
            state = STOPPED if stopped else SLOW if too_long.is_set() else FAILED
        return state, text

    def stop(self):
        with self._lock:
            self._end()

    def _end(self):
        job, self._job = self._job, None
        if job is not None and job.process is not None:
            job.process.terminate()
            job.process.join(timeout=2)
