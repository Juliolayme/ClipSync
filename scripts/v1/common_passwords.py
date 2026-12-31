"""Writes docs/v1/common_passwords.txt: passwords of 10 characters or more that everybody tries first.

Made here from well-known words and habits, not copied from anywhere. Every app and the page has the same list
(docs/v1/KEYS.md, section 3). Small letters, one in each line, sorted by code point.

    python scripts/v1/common_passwords.py            # writes the list, and the copies of the page and the desktop app
    python scripts/v1/common_passwords.py --check    # fails when a file says something else
"""
import pathlib
import sys
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parents[2]
TARGET = ROOT / "docs" / "v1" / "common_passwords.txt"
PAGE = ROOT / "ClipCascade_Server/ClipCascade_Backend/src/main/resources/static/assets/js/common-passwords.js"
DESKTOP = ROOT / "ClipCascade_Desktop/src/account/common_passwords.py"

WORDS = """
password passwort passw0rd p@ssword p@ssw0rd pass admin administrator root user guest test demo login welcome letmein
secret master changeme default system server clipcascade clipsync clipboard windows android google facebook youtube
gmail zalo iphone samsung computer internet hello iloveyou loveyou sunshine princess football baseball superman batman
pokemon dragon monkey shadow michael jordan charlie freedom whatever qwerty qwertyuiop asdfgh asdfghjkl zxcvbnm qazwsx
abc abcd abcde abcdef abcdefgh matkhau matkhaumoi mk doimatkhau quantri quantrivien dangnhap xinchao anhyeuem emyeuanh
yeuem yeuanh yeuemnhieu yeuanhnhieu tinhyeu giadinh hanhphuc maiyeuem maiyeuanh nhoem nhoanh vietnam hanoi saigon
sinhnhat bongda concho conmeo cunyeu cuncon meocon khongbiet khongco thanhcong mayman phattai congty nhanvien ketoan
giamdoc nguyen nguyenvana tranvan levan minh hung tuan thanh huong linh trang lan hoa mai
""".split()
TAILS = """
1 12 123 1234 12345 123456 1234567 12345678 123456789 321 4321 654321 111 1111 000 666 888 8888 999
6789 11 88 99 01 789 ! @ 1! 123! @1 @12 @123 @1234 @123456 #123 !@#
123@ 123a abc123
""".split()
YEARS = [str(year) for year in range(1985, 2031)]
SHORT = "password matkhau admin welcome qwerty iloveyou anhyeuem vietnam abc clipcascade facebook iphone samsung hanoi saigon".split()
ALONE = """
qwertyuiopasdfghjklzxcvbnm 1qaz2wsx3edc 1qaz2wsx3edc4rfv 1q2w3e4r5t 1q2w3e4r5t6y q1w2e3r4t5 q1w2e3r4t5y6 zaq12wsx!@ qazwsxedcrfv
qwer1234qwer asdf1234asdf qweasdzxc123 123qweasdzxc qwe123qwe123 abc123abc123 abcd1234abcd a123456789 a1234567890 aa123456789
aa12345678 1234567890a 123456789a 0987654321 09876543210 9876543210 987654321a 0123456789 01234567890 1234567890 12345678900
12345678910 1234567891 123456789123 123456123456 12345678901 123456789012 1231231231 123123123123 1234512345 1122334455
112233445566 1112223334 111222333444 1357924680 2468013579 1020304050 1a2b3c4d5e abcdefghij abcdefghijkl abcdefghijklmnopqrstuvwxyz
correct horse battery staple
""".split("\n")


def build():
    found = {line for group in ALONE if group for line in ([group] if "horse" in group else group.split())}
    found |= {"correcthorsebatterystaple", "matkhaucuatoi", "matkhaucuaban", "mật khẩu 123", "mậtkhẩu123", "mật khẩu mới",
              "anh yêu em 123", "anh yeu em", "i love you 123", "password password", "khong co mat khau", "khongcomatkhau"}
    for word in WORDS:
        found |= {word, word + word} | {word + tail for tail in TAILS} | {word + " " + tail for tail in ("123", "123456")}
    for word in SHORT:
        found |= {word + mark + year for year in YEARS for mark in ("", "@")}
    for letter in "abcdefghijklmnopqrstuvwxyz0123456789":
        found |= {letter * length for length in range(10, 17)}
    for pair in ("12", "10", "01", "69", "88", "ab", "az", "qw"):
        found.add((pair * 8)[:10])
        found.add((pair * 8)[:12])
    result = sorted(word for word in {unicodedata.normalize("NFC", word) for word in found} if len(word) >= 10)
    assert len(result) < 5000 and all(word == word.lower() for word in result)
    return result


def main():
    words = build()
    page = ("/* Made by scripts/v1/common_passwords.py from docs/v1/KEYS.md: what everybody tries first. */\n"
            "window.ClipCascadeCommonPasswords = new Set(`" + "\n".join(words) + "`.split(\"\\n\"));\n")
    # A module, so that the packaged app has it without being told to.
    desktop = ('"""Made by scripts/v1/common_passwords.py from docs/v1/KEYS.md: what everybody tries first."""\n'
               'COMMON = frozenset("""' + "\n".join(words) + '""".splitlines())\n')
    for path, text in ((TARGET, "\n".join(words) + "\n"), (PAGE, page), (DESKTOP, desktop)):
        if "--check" not in sys.argv[1:]:
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"Wrote {len(words)} passwords to {path.relative_to(ROOT)}")
        elif path.read_text(encoding="utf-8") != text:
            sys.exit(f"{path} is not what this script makes")
    if "--check" in sys.argv[1:]:
        print("The lists are up to date.")


if __name__ == "__main__":
    main()
