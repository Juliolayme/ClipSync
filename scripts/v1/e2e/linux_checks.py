"""What both transports must do, seen from two Linux desktops."""
import hashlib
import os
import random
import statistics
import time

from harness import picture, pixels, same_picture, wait

SERVER_LIMIT = 1024 * 1024
TEXTS = {
    "accents": "Đường Nguyễn Huệ, Thừa Thiên Huế: ắ ằ ẳ ẵ ặ ỗ ữ ỵ",
    "emoji": "👍🏽 👨‍👩‍👧‍👦 🇻🇳 xong",
    "lines": "dòng một\n\n\tdòng ba\r\ndòng cuối\n",
    "outer spaces": "  khoảng trắng hai đầu  ",
    "looks like JSON": '{"payload": "x", "type": "image"}',
}


def settle(*screens, quiet=1.2, limit=20):
    """Wait until no clipboard has changed for a while."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        last = max([0, *(screen.changes[-1] for screen in screens if screen.changes)])
        if time.monotonic() - last >= quiet:
            return
        time.sleep(0.05)
    raise AssertionError(f"the clipboards kept changing for {limit} s")


def arrives(source, target, text, seconds=15):
    source.screen.copy(text)
    try:
        wait(lambda: target.screen.text() == text, "", seconds)
    except AssertionError:
        got = target.screen.text()
        raise AssertionError(
            f"{target.name} did not get {len(text)} characters from {source.name}; it has {str(got)[:60]!r}") from None


def texts(first, second):
    for name, text in TEXTS.items():
        for source, target in ((first, second), (second, first)):
            arrives(source, target, f"{text} [{source.name}]" if name != "lines" else f"[{source.name}] {text}")
            settle(first.screen, second.screen, quiet=0.7)
    return ", ".join(TEXTS)


def empty_and_blank(first, second):
    arrives(first, second, "có nội dung")
    settle(first.screen, second.screen)
    first.screen.copy("")
    time.sleep(1.5)
    assert second.screen.text() == "có nội dung", "an empty copy replaced the other clipboard"
    arrives(first, second, "  \n ")
    assert first.ready() and second.ready()
    kept = [item["text"] for item in second.history()]
    assert "" not in kept, "blank text is in the history"
    return "an empty copy is ignored; spaces and line breaks sync but are not kept in the history"


def limits(first, second):
    """The largest text the server takes, in letters of three bytes each."""
    largest = "ế" * (SERVER_LIMIT // 3) + "x" * (SERVER_LIMIT % 3)
    assert len(largest.encode()) == SERVER_LIMIT
    started = time.monotonic()
    arrives(first, second, largest, 30)
    return f"{SERVER_LIMIT} bytes arrived in {time.monotonic() - started:.1f} s"


def over_the_limit(first, second):
    arrives(first, second, "trước khi quá cỡ")
    settle(first.screen, second.screen)
    first.screen.copy("ế" * (SERVER_LIMIT // 3 + 1))
    time.sleep(3)
    assert second.screen.text() == "trước khi quá cỡ", "a text over the limit changed the other clipboard"
    assert first.ready() and second.ready(), "the connection did not survive"
    arrives(first, second, "sau khi quá cỡ")
    return "not sent, connection kept, the next copy arrives"


def over_the_limit_message(first, second):
    before = len(first.notifications())
    first.screen.copy("ệ" * (SERVER_LIMIT // 3 + 2))
    time.sleep(3)
    menu = first.ask("status")["menu"]
    shown = first.notifications()[before:]
    assert shown, f"the user is told nothing; the menu starts with {menu[:2]}"
    return shown[-1]


def images(first, second):
    for red, source, target in ((10, first, second), (20, second, first)):
        content = picture(red)
        source.screen.copy_image(content)
        wait(lambda: same_picture(target.screen.image(), content), f"the picture from {source.name}", 15)
        settle(first.screen, second.screen)
    large = picture(0, (560, 560), noise=True)
    first.screen.copy_image(large)
    wait(lambda: same_picture(second.screen.image(), large), f"a picture of {len(large)} bytes", 30)
    settle(first.screen, second.screen)
    return f"small ones both ways and one of {len(large)} bytes, same pixels"


def transparent_image(first, second):
    """Everything outside a logo is see-through and must not arrive as black."""
    content = picture(33, mode="RGBA")
    first.screen.copy_image(content)
    wait(lambda: same_picture(second.screen.image(), content), "the picture", 15)
    settle(first.screen, second.screen)
    assert pixels(second.screen.image(), "RGBA") == pixels(content, "RGBA"), "transparent parts arrived as solid black"


def image_after_replaced_image(first, second):
    """A received picture is replaced at once; the next picture the user copies must still go out."""
    for attempt in range(6):
        first.screen.copy_image(picture(100 + attempt))
        wait(lambda: second.screen.image(), "the picture", 15, 0.005)
        second.screen.copy(f"thay ngay {attempt}")
        settle(first.screen, second.screen)
        own = picture(140 + attempt)
        second.screen.copy_image(own)
        wait(lambda: same_picture(first.screen.image(), own),
             f"{second.name}'s own picture was never sent (attempt {attempt + 1})", 6)
        settle(first.screen, second.screen)


def files(first, second, downloads):
    """A name with accents and spaces, and content with every byte."""
    for source, target in ((first, second), (second, first)):
        path = source.home / f"Báo cáo {source.name} (bản 1).bin"
        content = bytes(range(256)) * 3000 + os.urandom(100_000)
        path.write_bytes(content)
        source.screen.copy_files(path)
        wait(lambda: "download" in target.ask("status")["keys"], "the download entry in the tray menu", 20, 0.2)
        target.ask("click", key="download")
        saved = downloads(target) / path.name
        wait(saved.exists, f"{saved} to be saved", 15)
        time.sleep(0.3)
        assert hashlib.sha256(saved.read_bytes()).digest() == hashlib.sha256(content).digest(), "the file differs"
    return f"{len(content)} bytes, identical"


def one_copy_one_update(first, second, wire=None):
    """`wire` tells how many bytes each app has sent to the server."""
    for kind in ("text", "image"):
        for source, target in ((first, second), (second, first)):
            settle(first.screen, second.screen)
            mine, theirs = len(source.screen.changes), len(target.screen.changes)
            sent = wire(target) if wire else 0
            if kind == "text":
                arrives(source, target, f"một lần duy nhất {source.name} {time.time()}")
            else:
                content = picture(random.randrange(256), (50, 40), noise=True)
                source.screen.copy_image(content)
                wait(lambda: same_picture(target.screen.image(), content), "the picture", 15)
            time.sleep(2)
            assert len(target.screen.changes) - theirs == 1, (
                f"one {kind} changed {target.name}'s clipboard {len(target.screen.changes) - theirs} times")
            assert len(source.screen.changes) - mine == 1, f"the {kind} came back to {source.name}"
            if wire:
                assert wire(target) - sent < 1500, f"{target.name} sent {wire(target) - sent} bytes after receiving"
    return "text and image, both ways"


def rapid_copies(first, second):
    """Bursts at speeds around the 0.3 s at which the app looks at an X11 clipboard."""
    for source, target in ((first, second), (second, first)):
        for pause, count in ((0.02, 25), (0.17, 20), (0.31, 20)):
            settle(first.screen, second.screen)
            before = len(source.screen.changes)
            for number in range(count):
                source.screen.copy(f"nhanh {source.name} {pause} {number}")
                time.sleep(pause)
            settle(first.screen, second.screen, quiet=2)
            last = f"nhanh {source.name} {pause} {count - 1}"
            both = source.screen.text(), target.screen.text()
            assert both == (last, last), f"every {pause} s: expected {last!r} on both, got {both}"
            extra = len(source.screen.changes) - before - count
            assert not extra, f"every {pause} s: {extra} copies came back to {source.name}"
    return "130 copies at 0.02, 0.17 and 0.31 s apart; the last one is on both, none came back"


def at_the_same_moment(first, second):
    """Two people copy at once. Whatever wins, both should end up with the same thing."""
    same = 0
    for number in range(4):
        first.screen.copy(f"cùng lúc A{number}")
        second.screen.copy(f"cùng lúc B{number}")
        settle(first.screen, second.screen, quiet=1.5)
        same += first.screen.text() == second.screen.text()
    return f"both ended with the same text in {same} of 4 tries"


def latency(first, second, count=20):
    times = []
    settle(first.screen, second.screen)
    for number in range(count):
        time.sleep(random.uniform(0.3, 0.7))
        before = len(second.screen.changes)
        started = time.monotonic()
        first.screen.copy(f"đo thời gian {number}")
        wait(lambda: len(second.screen.changes) > before, "the text", 15, 0.002)
        times.append(second.screen.changes[before] - started)
    assert max(times) < 3, f"the slowest took {max(times):.2f} s"
    return f"{count} short texts: median {statistics.median(times) * 1000:.0f} ms, worst {max(times) * 1000:.0f} ms"


def idle_cost(app, seconds=60):
    """Includes the xclip calls the app makes to look at the clipboard."""
    process = f"/proc/{app.process.pid}"

    def used():
        with open(process + "/stat") as source:
            fields = source.read().rsplit(") ", 1)[1].split()
        return sum(int(value) for value in fields[11:15]) / os.sysconf("SC_CLK_TCK")

    before = used()
    time.sleep(seconds)
    spent = used() - before
    with open(process + "/status") as source:
        memory = {line.split(":")[0]: int(line.split()[1]) // 1024 for line in source if line.startswith(("VmRSS", "VmHWM"))}
    return f"{spent / seconds * 100:.1f}% of one CPU over {seconds} s, {memory['VmRSS']} MB now, {memory['VmHWM']} MB at most"
