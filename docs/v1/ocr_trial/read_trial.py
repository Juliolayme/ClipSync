"""The reading trial: 40 made-up pictures with Vietnamese text, read by the code the app uses.

    python read_trial.py [folder for the pictures and what was read]

Counts the letters that would have to be corrected by hand, marks and capitals included. Line breaks and
spaces do not count. Needs tesserocr and Pillow, and the language file in ClipCascade_Desktop/src/tessdata.
Ends with code 1 when the screenshots or the scanned pages are over the limits of OCR_PLAN.md.
"""
import concurrent.futures
import os
import pathlib
import sys
import time
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "ClipCascade_Desktop" / "src")]
LIMITS = {"screens and chats": 3.0, "pages": 5.0}  # Percent.


def in_one_line(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def without_marks(text):
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(char for char in text if not unicodedata.combining(char))


def corrections(read, wanted):
    """The fewest letters to add, remove or replace."""
    before = list(range(len(wanted) + 1))
    for row, char in enumerate(read, 1):
        now = [row]
        for column, other in enumerate(wanted, 1):
            now.append(min(before[column] + 1, now[-1] + 1, before[column - 1] + (char != other)))
        before = now
    return before[-1]


def read_one(job):
    kind, name, picture, wanted = job
    from ocr.reading import read_picture

    started = time.perf_counter()
    text = read_picture(picture)
    seconds = time.perf_counter() - started
    read, wanted = in_one_line(text), in_one_line(wanted)
    words = wanted.split()
    left = read.split()
    found = sum(1 for word in words if word in left and (left.remove(word) or True))
    return {"kind": kind, "name": name, "wrong": corrections(read, wanted), "letters": len(wanted),
            "wrong_bare": corrections(without_marks(read), without_marks(wanted)),
            "words": len(words), "words_right": found, "seconds": seconds, "text": text}


def main():
    import pictures

    folder = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
    jobs = list(pictures.pictures())
    os.environ["OMP_THREAD_LIMIT"] = "1"  # The pictures already use every processor.
    with concurrent.futures.ProcessPoolExecutor() as readers:
        results = list(readers.map(read_one, jobs))
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
        for (kind, name, picture, _), result in zip(jobs, results):
            picture.save(folder / f"{kind} {name}.png")
            (folder / f"{kind} {name}.txt").write_text(result["text"], encoding="utf-8")

    def share(some, of="wrong", total="letters"):
        return 100 * sum(result[of] for result in some) / sum(result[total] for result in some)

    print(f"{'picture':32}{'wrong %':>9}{'no marks %':>12}{'words right %':>15}{'seconds':>9}")
    for result in results:
        print(f"{result['kind'] + ' ' + result['name']:32}{share([result]):9.1f}{share([result], 'wrong_bare'):12.1f}"
              f"{share([result], 'words_right', 'words'):15.1f}{result['seconds']:9.2f}")
    groups = {kind: [result for result in results if result["kind"] == kind]
              for kind in ("screens", "chats", "receipts", "pages", "photos")}
    groups["screens and chats"] = groups["screens"] + groups["chats"]
    groups["all"] = results
    print()
    for name, some in groups.items():
        print(f"{name + f' ({len(some)})':32}{share(some):9.2f}{share(some, 'wrong_bare'):12.2f}"
              f"{share(some, 'words_right', 'words'):15.1f}{max(result['seconds'] for result in some):9.2f}")
    for result in results:
        if share([result]) > 5:
            print(f"\n--- read badly: {result['kind']} {result['name']}\n{result['text']}")
    print()
    over = [name for name, limit in LIMITS.items() if share(groups[name]) > limit]
    print("Over the limit: " + ", ".join(over) if over else "Within the limits.")
    return 1 if over else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
