"""The release, without releasing: every script on made-up data, with a stand-in for `gh`.

    python3 -m unittest discover -s .github/scripts/tests -v

Also reads release.yml itself for what no script can check.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".github" / "scripts"
WORKFLOW = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
OWNER_GUIDE = ROOT / "docs" / "v1" / "PHAT_HANH.md"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

import bump_version  # noqa: E402
import release_notes  # noqa: E402
import write_signing  # noqa: E402

PUBLIC = {"release": "3.5.1", "android": "3.5.1", "windows": "3.5.0", "linux_gui": "3.5.0",
          "linux_non_gui": "3.5.0", "macos": "3.5.0", "server": "3.5.0"}
MUST_HAVE = ["ClipCascade.exe", "ClipCascade.msi", "ClipCascade.apk", "ClipCascade-Server-JRE_21.jar",
             "clipcascade-may-chu.tar.gz", "ClipCascade-May-chu-Windows.zip"]
MAC = ["ClipCascade-Apple_macOS.ARM_M-Series.zip", "ClipCascade-Apple_macOS.Intel-Series.zip"]
LINUX = ["ClipCascade_Linux.zip", "ClipCascade_Linux.tar.xz"]

# Keeps releases as folders: <tag>/<file>, with <tag>.draft beside a draft.
FAKE_GH = r'''#!/usr/bin/env python3
import fnmatch, json, os, shutil, subprocess, sys
root, args = os.environ["FAKE_RELEASES"], sys.argv[1:]
with open(root + "/log", "a") as log: log.write(" ".join(args) + "\n")
if args[:2] == os.environ.get("FAKE_FAIL", "").split(): sys.exit(1)
def option(name): return args[args.index(name) + 1]
def out(value):
    if "--jq" in args: value = subprocess.run(["jq", "-r", option("--jq")], input=json.dumps(value), text=True, capture_output=True, check=True).stdout.rstrip("\n")
    else: value = json.dumps(value)
    print(value)
tags = sorted((n for n in os.listdir(root) if os.path.isdir(f"{root}/{n}")), key=lambda t: os.path.getmtime(f"{root}/{t}"), reverse=True)
draft = lambda tag: os.path.exists(f"{root}/{tag}.draft")
if args[0] != "release": sys.exit("only releases")
if args[1] == "list": out([{"tagName": t, "isDraft": draft(t)} for t in tags]); sys.exit()
tag = args[2]
if args[1] == "create":
    os.mkdir(f"{root}/{tag}"); open(f"{root}/{tag}.draft", "w").close(); assert "--draft" in args
elif tag not in tags: sys.exit(1)
elif args[1] == "view": out({"isDraft": draft(tag), "assets": [{"name": n} for n in sorted(os.listdir(f"{root}/{tag}"))]})
elif args[1] == "upload":
    for file in args[3:]:
        if not file.startswith("--"): shutil.copy(file, f"{root}/{tag}/")
elif args[1] == "edit": assert "--draft=false" in args; os.remove(f"{root}/{tag}.draft")
elif args[1] == "download":
    wanted = [args[i + 1] for i, a in enumerate(args) if a == "--pattern"]
    for name in os.listdir(f"{root}/{tag}"):
        if any(fnmatch.fnmatch(name, w) for w in wanted): shutil.copy(f"{root}/{tag}/{name}", option("--dir"))
'''


def run(command, cwd=None, **env):
    return subprocess.run(command, cwd=cwd, env={**os.environ, **env}, capture_output=True, text=True, timeout=60)


def outputs(path):
    """What a later step sees of GITHUB_OUTPUT."""
    found, lines = {}, iter(Path(path).read_text(encoding="utf-8").split("\n"))
    for line in lines:
        if "<<" in line.split("=")[0]:
            name, end = line.split("<<")
            value = []
            for inner in lines:
                if inner == end:
                    break
                value.append(inner)
            found[name] = "\n".join(value)
        elif "=" in line:
            name, value = line.split("=", 1)
            found[name] = value
    return found


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def copy_of_the_repository(self):
        """The files that a release changes, and the scripts that change them."""
        repo = self.folder / "repo"
        for name in ("version.json", ".github/scripts", ".github/workflows/v1-trial.yml", "ClipCascade_Desktop/src/core/constants.py",
                     "ClipCascade_Mobile/src/AppVersion.js", "ClipCascade_Mobile/src/android/app/build.gradle",
                     "ClipCascade_Server/ClipCascade_Backend/src/main/java/com/acme/clipcascade/constants/ServerConstants.java",
                     "ClipCascade_Server/docker-compose/docker-compose.yml"):
            target = repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            (shutil.copytree if (ROOT / name).is_dir() else shutil.copy)(ROOT / name, target)
        return repo

    @staticmethod
    def contents(repo):
        return {str(path.relative_to(repo)): path.read_bytes() for path in repo.rglob("*") if path.is_file() and "__pycache__" not in path.parts}


class TestNumbers(Case):
    def test_above_every_trial_build(self):
        floor = bump_version.trial_version()
        self.assertGreaterEqual(tuple(map(int, floor.split("."))), (3, 12, 0))
        for level in ("patch", "minor", "major"):
            new = bump_version.advance_versions(PUBLIC, {"android": level}, floor)
            number = tuple(map(int, new["release"].split(".")))
            self.assertGreater(number, tuple(map(int, floor.split("."))))
            self.assertEqual(new["android"], new["release"])
            self.assertEqual(new["macos"], "3.5.0")

    def test_the_first_release(self):
        self.assertEqual(bump_version.advance_versions(PUBLIC, {"android": "minor"}, "3.12.0")["release"], "3.13.0")
        self.assertEqual(bump_version.advance_versions(PUBLIC, {"android": "patch"}, "3.12.0")["release"], "3.12.1")
        self.assertEqual(bump_version.advance_versions({**PUBLIC, "release": "3.13.0"}, {"android": "patch"}, "3.12.0")["release"], "3.13.1")

    def test_the_number_is_read_from_the_trial_workflow(self):
        for text, expected in (
            ("env:\n  VERSIONS_JSON: '{\"release\":\"3.12.0\",\"server\":\"3.20.1\"}'\n", "3.20.1"), ("env: {}\n", bump_version.TRIAL_FLOOR),
            ("env:\n  VERSIONS_JSON: '{\"release\":\"3.9.0\"}'\n", bump_version.TRIAL_FLOOR)):
            path = self.folder / "trial.yml"
            path.write_text(text)
            self.assertEqual(bump_version.trial_version(path), expected)
        self.assertEqual(bump_version.trial_version(self.folder / "gone.yml"), bump_version.TRIAL_FLOOR)
        self.assertRegex((ROOT / ".github/workflows/v1-trial.yml").read_text(encoding="utf-8"), r"VERSIONS_JSON: '\{")

    def test_all_places_name_the_same_trial_build(self):
        kit, server = ((ROOT / f".github/workflows/v1-{name}.yml").read_text(encoding="utf-8") for name in ("trial", "server-kit"))
        number = bump_version.TRIAL_FLOOR
        self.assertEqual(set(json.loads(re.search(r"VERSIONS_JSON: '(.*)'", kit)[1]).values()), {number})
        self.assertEqual(set(re.findall(r"dung-thu-(\d+\.\d+\.\d+)", kit)), {number})
        self.assertIn(f'{{"server":"{number}"}}', server)
        for guide in ("HUONG_DAN_CAI.md", "THU_TREN_MAY_THAT.md"):
            self.assertIn(number, (ROOT / "docs/v1/trial" / guide).read_text(encoding="utf-8").splitlines()[0], guide)

    def test_the_step_with_notes_of_the_version_before(self):
        repo = self.copy_of_the_repository()
        before = {**PUBLIC, "notes": {"vi": "Bản trước"}}
        (repo / "version.json").write_text(json.dumps(before), encoding="utf-8")
        out = self.folder / "out"
        result = run([sys.executable, str(repo / ".github/scripts/bump_version.py")], BUMPS_JSON='{"windows":"minor","android":"minor","server":"minor"}', GITHUB_OUTPUT=str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        seen = outputs(out)
        self.assertEqual(json.loads(seen["old_versions"]), before)
        new = json.loads(seen["new_versions"])
        self.assertNotIn("notes", new)
        self.assertEqual(seen["tag"], f"v{new['release']}")
        self.assertEqual((new["windows"], new["macos"]), (new["release"], "3.5.0"))
        gradle = 10000 * int(new["release"].split(".")[0]) + 100 * int(new["release"].split(".")[1]) + int(new["release"].split(".")[2])
        self.assertGreater(gradle, 31200, "Android compares this number")


class TestNotes(Case):
    BODY = "## Description\n- x\n\n## Notice (vi)\n<!-- viết ở đây -->\nGửi cả\nthư mục.\n\n## Notice (EN)\r\nSend whole folders.\r\n\n## Checklist\n- [ ] a\n"

    def test_both_languages(self):
        self.assertEqual(release_notes.read_notes(self.BODY), {"vi": "Gửi cả thư mục.", "en": "Send whole folders."})

    def test_none(self):
        for body in ("", "## Description\nx", "## Notice (vi)\n<!-- x -->\n\n## Notice (en)\n"):
            self.assertEqual(release_notes.read_notes(body), {})

    def test_the_template_as_it_is_gives_none(self):
        self.assertEqual(release_notes.read_notes((ROOT / ".github/pull_request_template.md").read_text(encoding="utf-8")), {})

    def test_too_long_stops_the_release(self):
        self.assertEqual(len(release_notes.read_notes("## Notice (vi)\n" + "đ" * 300)["vi"]), 300)
        with self.assertRaises(SystemExit) as stop:
            release_notes.read_notes("## Notice (vi)\n" + "đ" * 301)
        self.assertIn("301", str(stop.exception))

    def test_the_step(self):
        out = self.folder / "out"
        result = run([sys.executable, str(SCRIPTS / "release_notes.py")], PR_BODY=self.BODY, GITHUB_OUTPUT=str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(outputs(out)["notes"]), {"vi": "Gửi cả thư mục.", "en": "Send whole folders."})


class TestAnnouncing(Case):
    NEW = {**PUBLIC, **dict.fromkeys(("release", "android", "windows", "server"), "3.13.0")}

    def finalize(self, repo, **env):
        env = {"OLD_VERSIONS_JSON": json.dumps(PUBLIC), "VERSIONS_JSON": json.dumps(self.NEW), **env}
        return run([sys.executable, str(repo / ".github/scripts/finalize_versions.py")], **env)

    def test_the_file_and_the_sources(self):
        repo = self.copy_of_the_repository()
        (repo / "version.json").write_text(json.dumps(PUBLIC))
        notes = {"vi": "Gửi cả thư mục.", "en": "Send whole folders."}
        compose = (repo / "ClipCascade_Server/docker-compose/docker-compose.yml").read_bytes()
        result = self.finalize(repo, NOTES_JSON=json.dumps(notes))
        self.assertEqual(result.returncode, 0, result.stderr)
        text = (repo / "version.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(text), {**self.NEW, "notes": notes})
        self.assertIn("Gửi cả thư mục.", text, "readable for people too")
        self.assertIn("'3.13.0'", (repo / "ClipCascade_Mobile/src/AppVersion.js").read_text())
        self.assertIn("versionCode 31300", (repo / "ClipCascade_Mobile/src/android/app/build.gradle").read_text())
        self.assertIn('APP_VERSION = "3.13.0"', (repo / "ClipCascade_Desktop/src/core/constants.py").read_text(encoding="utf-8"))
        self.assertEqual((repo / "ClipCascade_Server/docker-compose/docker-compose.yml").read_bytes(), compose,
                         "a number of ours never goes behind the original project's image")
        before = self.contents(repo)
        again = self.finalize(repo, NOTES_JSON=json.dumps(notes))
        self.assertEqual((again.returncode, self.contents(repo)), (0, before), again.stderr)

    def test_with_an_image_of_our_own(self):
        repo = self.copy_of_the_repository()
        (repo / "version.json").write_text(json.dumps(PUBLIC))
        self.assertEqual(self.finalize(repo, DOCKER_IMAGE_NAME="someone/clip").returncode, 0)
        path = repo / "ClipCascade_Server/docker-compose/docker-compose.yml"
        text = path.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^    image: someone/clip:3\.13\.0$")
        self.assertRegex(text, r"(?m)^    # image: someone/clip:latest$")

    def test_somebody_changed_the_file_meanwhile(self):
        repo = self.copy_of_the_repository()
        (repo / "version.json").write_text(json.dumps({**PUBLIC, "android": "3.6.0", "release": "3.6.0"}))
        before = self.contents(repo)
        self.assertNotEqual(self.finalize(repo).returncode, 0)
        self.assertEqual(self.contents(repo), before)

    def test_a_failure_leaves_the_file_alone(self):
        repo = self.copy_of_the_repository()
        (repo / "version.json").write_text(json.dumps(PUBLIC))
        (repo / "ClipCascade_Mobile/src/android/app/build.gradle").write_text("nothing to replace")
        self.assertNotEqual(self.finalize(repo).returncode, 0)
        self.assertEqual(json.loads((repo / "version.json").read_text()), PUBLIC)

    def test_what_the_apps_read(self):
        """The file has what docs/v1/update_vectors.json says they understand."""
        self.assertRegex(self.NEW["android"], r"^\d+\.\d+\.\d+$")
        for reader in ("ClipCascade_Mobile/src/UpdateChecker.js", "ClipCascade_Desktop/src/core/constants.py",
                       "ClipCascade_Server/ClipCascade_Backend/src/main/java/com/acme/clipcascade/constants/ServerConstants.java"):
            self.assertIn("https://raw.githubusercontent.com/Juliolayme/ClipSync/main/version.json", (ROOT / reader).read_text(encoding="utf-8"), reader)


@unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs bash and jq")
class TestPublishing(Case):
    def setUp(self):
        super().setUp()
        tools, self.releases, self.assets = self.folder / "bin", self.folder / "releases", self.folder / "assets"
        for folder in (tools, self.releases, self.assets):
            folder.mkdir()
        (tools / "gh").write_text(FAKE_GH.replace("/usr/bin/env python3", sys.executable))
        (tools / "gh").chmod(0o755)
        self.env = {"PATH": f"{tools}:{os.environ['PATH']}", "FAKE_RELEASES": str(self.releases)}

    def released(self, tag, names, draft=False):
        (self.releases / tag).mkdir()
        for name in names:
            (self.releases / tag / name).write_text(f"{tag} {name}")
        if draft:
            (self.releases / f"{tag}.draft").touch()

    def built(self, *names):
        for name in names:
            (self.assets / name).write_text(f"new {name}")

    def carry(self, *bumped, **env):
        return run(["bash", str(SCRIPTS / "carry_artifacts.sh")], BUMPED_KEYS=json.dumps(bumped), OUT_DIR=str(self.assets), **self.env, **env)

    def publish(self, **env):
        body = self.folder / "body.md"
        body.write_text("x")
        return run(["bash", str(SCRIPTS / "publish_release.sh")], TAG="v3.13.0", RELEASE_TITLE="ClipCascade v3.13.0", BODY_PATH=str(body),
                   TARGET_SHA="abc", ASSET_DIR=str(self.assets), **self.env, **env)

    def test_the_first_release_without_macos_and_linux(self):
        self.built(*MUST_HAVE)
        result = self.carry("windows", "android", "server")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("macOS is not in this release", result.stdout)
        self.assertEqual(self.publish().returncode, 0)
        self.assertEqual(sorted(os.listdir(self.releases / "v3.13.0")), sorted(MUST_HAVE))
        self.assertFalse((self.releases / "v3.13.0.draft").exists())

    def test_the_first_release_needs_the_three_parts(self):
        for built in ((), ("ClipCascade.apk",), MUST_HAVE[:-1]):
            with self.subTest(built):
                shutil.rmtree(self.assets)
                self.assets.mkdir()
                self.built(*built)
                self.assertNotEqual(self.publish().returncode, 0)
                self.assertFalse((self.releases / "v3.13.0").exists(), "nothing was created")

    def test_files_of_the_other_parts_come_along(self):
        self.released("v3.13.0", MUST_HAVE + MAC)
        self.built("ClipCascade.apk")
        result = self.carry("android")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(os.listdir(self.assets)), sorted(MUST_HAVE + MAC))
        self.assertEqual((self.assets / "ClipCascade.apk").read_text(), "new ClipCascade.apk")
        self.assertEqual((self.assets / "ClipCascade.exe").read_text(), "v3.13.0 ClipCascade.exe")
        self.assertIn("Linux is not in this release", result.stdout)

    def test_the_docker_file_and_the_licences_only_when_they_were_there(self):
        self.released("v3.13.0", MUST_HAVE + ["docker-compose.yml", "ClipCascade-Server-licences.txt"])
        self.assertEqual(self.carry("windows").returncode, 0)
        self.assertTrue((self.assets / "docker-compose.yml").exists())
        self.assertTrue((self.assets / "ClipCascade-Server-licences.txt").exists())

    def test_a_part_of_the_files_missing_is_an_error(self):
        self.released("v3.13.0", [name for name in MUST_HAVE if name != "ClipCascade.msi"])
        self.assertNotEqual(self.carry("android").returncode, 0)
        self.released("v3.13.1", MUST_HAVE + MAC[:1])
        self.assertNotEqual(self.carry("android").returncode, 0)

    def test_drafts_are_not_a_release(self):
        self.released("v3.13.0", MUST_HAVE, draft=True)
        self.assertEqual(self.carry("android").returncode, 0)
        self.assertEqual(os.listdir(self.assets), [])

    def test_github_does_not_answer(self):
        self.assertNotEqual(self.carry("android", FAKE_FAIL="release list").returncode, 0)

    def test_a_failure_half_way_shows_nothing_and_can_be_repeated(self):
        self.built(*MUST_HAVE)
        self.assertNotEqual(self.publish(FAKE_FAIL="release upload").returncode, 0)
        self.assertTrue((self.releases / "v3.13.0.draft").exists(), "only a draft, which nobody sees")
        self.assertEqual(self.publish().returncode, 0)
        self.assertFalse((self.releases / "v3.13.0.draft").exists())
        again = self.publish()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("already published", again.stdout)

    def test_the_page_lists_what_is_there(self):
        self.built(*MUST_HAVE, "ClipCascade-Server-licences.txt")
        out = self.folder / "out"
        env = {"PR_BODY": "## Description\n- Gửi cả thư mục {x}\n", "PR_NUMBER": "7", "REPO": "Juliolayme/ClipSync", "RELEASE_VERSION": "3.13.0",
               "VERSIONS_JSON": json.dumps(TestAnnouncing.NEW), "ASSET_DIR": str(self.assets), "GITHUB_OUTPUT": str(out)}
        result = run([sys.executable, str(SCRIPTS / "build_release_body.py")], **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        body = Path(outputs(out)["body_path"]).read_text(encoding="utf-8")
        for name in MUST_HAVE + ["ClipCascade-Server-licences.txt"]:
            self.assertIn(f"`{name}`", body)
        for text in ("macOS", "Linux", "docker-compose"):
            self.assertNotIn(text, body)
        self.assertIn("- Gửi cả thư mục {x}", body)
        self.assertIn("gỡ bản đó ra một lần", body)
        self.assertIn("https://github.com/Juliolayme/ClipSync/blob/v3.13.0/LICENSE", body)
        self.assertNotIn("Sathvik-Rao/ClipCascade/releases", body)
        self.built("other.bin")
        self.assertNotEqual(run([sys.executable, str(SCRIPTS / "build_release_body.py")], **env).returncode, 0)

    def test_the_guides_use_these_names(self):
        guides = "".join((ROOT / name).read_text(encoding="utf-8") for name in (
            "docs/v1/trial/HUONG_DAN_CAI.md", "docs/v1/server/HUONG_DAN_LIGHTSAIL.md", "docs/v1/PHAT_HANH.md", ".github/workflows/README.md", "README.md"))
        for name in MUST_HAVE + MAC + LINUX + ["docker-compose.yml"]:
            self.assertTrue(name in guides, name)


class TestSigning(Case):
    KEY = b"\x30\x82" + bytes(range(256))
    ENV = {"ANDROID_KEYSTORE_BASE64": base64.b64encode(KEY).decode(), "MYAPP_UPLOAD_STORE_FILE": "clipcascade.jks",
           "MYAPP_UPLOAD_KEY_ALIAS": "clipcascade", "MYAPP_UPLOAD_STORE_PASSWORD": "a&b|c\\d e#f!g=h:i", "MYAPP_UPLOAD_KEY_PASSWORD": " mật khẩu"}

    def android(self):
        folder = self.folder / "android"
        (folder / "app").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "ClipCascade_Mobile/src/android/gradle.properties.ci", folder)
        return folder

    @staticmethod
    def read(path):
        """As java.util.Properties reads a value."""
        found = {}
        for line in path.read_text(encoding="ascii").splitlines():
            if line.startswith("MYAPP_"):
                key, value = line.split("=", 1)
                value = re.sub(r"\\u([0-9a-f]{4})|\\(.)", lambda m: chr(int(m[1], 16)) if m[1] else m[2], value.lstrip(" "))
                found[key] = value
        return found

    def test_every_sign_of_a_password_arrives(self):
        android = self.android()
        write_signing.write(android, self.ENV)
        self.assertEqual((android / "app/clipcascade.jks").read_bytes(), self.KEY)
        self.assertEqual(self.read(android / "gradle.properties"), {k: v for k, v in self.ENV.items() if k.startswith("MYAPP_")})
        self.assertEqual((android / "gradle.properties").stat().st_mode & 0o777, 0o600)
        self.assertIn("hermesEnabled=true", (android / "gradle.properties").read_text())

    def test_base64_with_line_breaks(self):
        android = self.android()
        text = "\r\n".join(re.findall(".{1,64}", self.ENV["ANDROID_KEYSTORE_BASE64"])) + "\r\n"
        write_signing.write(android, {**self.ENV, "ANDROID_KEYSTORE_BASE64": text})
        self.assertEqual((android / "app/clipcascade.jks").read_bytes(), self.KEY)

    def test_mistakes_are_named_and_no_value_is_shown(self):
        for change, word in (
            ({"MYAPP_UPLOAD_KEY_PASSWORD": ""}, "MYAPP_UPLOAD_KEY_PASSWORD"), ({"ANDROID_KEYSTORE_BASE64": "%%%"}, "Base64"),
            ({"ANDROID_KEYSTORE_BASE64": base64.b64encode(b"hello").decode()}, "key store"), ({"MYAPP_UPLOAD_STORE_FILE": "../x"}, "FILENAME"),
            ({"MYAPP_UPLOAD_STORE_FILE": "debug.keystore"}, "debug.keystore")):
            android = self.android()
            with self.assertRaises(SystemExit) as stop:
                write_signing.write(android, {**self.ENV, **change})
            self.assertIn(word, str(stop.exception))
            self.assertNotIn("a&b", str(stop.exception))
            self.assertFalse((android / "gradle.properties").exists())

    def test_both_files_are_ignored_by_git(self):
        for name in ("gradle.properties", "app/clipcascade.jks", "app/upload.keystore"):
            result = run(["git", "check-ignore", "-q", f"ClipCascade_Mobile/src/android/{name}"], cwd=ROOT)
            self.assertEqual(result.returncode, 0, name)

    def signer(self, *lines):
        tool = self.folder / "apksigner"
        tool.write_text("#!/bin/sh\ncat <<'END'\n" + "\n".join(lines) + "\nEND\n")
        tool.chmod(0o755)
        return run(["bash", str(SCRIPTS / "check_apk_signer.sh"), "x.apk"], APKSIGNER=str(tool))

    def test_the_debug_key_is_refused(self):
        debug = "Signer #1 certificate SHA-256 digest: fac61745dc0903786fb9ede62a962b399f7348f0bb6f899b8332667591033b9c"
        self.assertNotEqual(self.signer("Signer #1 certificate DN: CN=Android Debug, OU=Android", "Signer #1 certificate SHA-256 digest: " + "ab" * 32).returncode, 0)
        self.assertNotEqual(self.signer("Signer #1 certificate DN: CN=X", debug).returncode, 0)
        self.assertNotEqual(self.signer("DOES NOT VERIFY").returncode, 0)
        good = self.signer("Signer #1 certificate DN: CN=ClipCascade", "Signer #1 certificate SHA-256 digest: " + "ab" * 32)
        self.assertEqual(good.returncode, 0, good.stderr)

    def test_missing_keys_are_said_before_anything_is_built(self):
        names = ("ANDROID_KEYSTORE_BASE64", "ANDROID_KEYSTORE_PASSWORD", "ANDROID_KEY_PASSWORD", "ANDROID_KEYSTORE_FILENAME", "ANDROID_KEY_ALIAS")
        script = ["bash", str(SCRIPTS / "check_keys.sh")]
        nothing = run(script, ANDROID="true", DOCKER="false", **dict.fromkeys(names, "false"))
        self.assertNotEqual(nothing.returncode, 0)
        for name in names:
            self.assertIn(name, nothing.stderr)
        self.assertEqual(run(script, ANDROID="true", DOCKER="false", **dict.fromkeys(names, "true")).returncode, 0)
        self.assertEqual(run(script, ANDROID="false", DOCKER="false").returncode, 0)
        self.assertIn("DOCKERHUB_TOKEN", run(script, ANDROID="false", DOCKER="true", DOCKERHUB_USERNAME="true").stderr)


class TestTheWorkflow(unittest.TestCase):
    def test_it_only_runs_for_main(self):
        trigger = WORKFLOW[WORKFLOW.index("\non:"):WORKFLOW.index("\npermissions:")]
        self.assertEqual(trigger.split(), ["on:", "push:", "branches:", "[main]"])
        self.assertIn("github.ref == 'refs/heads/main'", WORKFLOW)

    def test_nothing_a_stranger_writes_and_no_secret_gets_into_a_script(self):
        # Every "run" with the lines that belong to it.
        for match in re.finditer(r"(?m)^( +)(?:- )?run: (.*(?:\n(?:\1 +.*|\s*$))*)", WORKFLOW):
            self.assertNotRegex(match[2], r"\$\{\{[^}]*(?:github\.event|secrets\.|pr_body|\.body|title)", match[2][:200])

    def test_the_file_with_the_versions_is_written_last(self):
        steps = re.findall(r"(?m)^      - name: (.*)$", WORKFLOW[WORKFLOW.index("\n  release:\n"):])
        self.assertEqual(steps[-1], "Announce published versions on main")
        self.assertLess(steps.index("Publish GitHub Release with all downloads"), len(steps) - 1)
        self.assertEqual(WORKFLOW.count("finalize_versions.py"), 1)
        self.assertEqual(WORKFLOW.count("git push"), 1)

    def test_a_failed_part_stops_the_release(self):
        needs = re.search(r"(?m)^  release:\n    needs: \[(.*)\]", WORKFLOW)[1].split(", ")
        jobs = re.findall(r"(?m)^  ([a-z-]+):$", WORKFLOW[WORKFLOW.index("\njobs:"):])
        self.assertEqual(sorted(needs), sorted(set(jobs) - {"release"}))
        self.assertIn("!contains(needs.*.result, 'failure')", WORKFLOW)

    def test_the_owner_is_told_every_name(self):
        names = set(re.findall(r"\b(?:secrets|vars)\.([A-Z0-9_]+)", WORKFLOW))
        self.assertEqual(names, {
            "GITHUB_TOKEN", "ANDROID_KEYSTORE_BASE64", "ANDROID_KEYSTORE_PASSWORD", "ANDROID_KEY_PASSWORD", "ANDROID_KEYSTORE_FILENAME",
            "ANDROID_KEY_ALIAS", "DOCKERHUB_USERNAME", "DOCKERHUB_TOKEN", "DOCKER_IMAGE_NAME"})
        for guide in (OWNER_GUIDE, ROOT / ".github/workflows/README.md"):
            text = guide.read_text(encoding="utf-8")
            for name in names:
                self.assertTrue(f"`{name}`" in text, f"{guide.name}: {name}")
        self.assertLessEqual(len(OWNER_GUIDE.read_text(encoding="utf-8").splitlines()), 80)


if __name__ == "__main__":
    unittest.main()
