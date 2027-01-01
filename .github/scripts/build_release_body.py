"""
Compose the GitHub Release title and body.

Env:
    PR_BODY       - PR body markdown (full)
    PR_NUMBER     - merged PR number
    REPO          - github 'owner/repo' string (for PR link)
    RELEASE_VERSION - global release version, x.y.z
    VERSIONS_JSON - version.json contents for the platform version table
    ASSET_DIR     - the files of the release (default: release-assets)

Title format:   ClipCascade v{X.Y.Z}
Body format:    fixed template with PR-extracted "What's New" and the files that are there.

The PR body is expected to contain a section starting with "## Description"
or "## What's New". Everything from that header up to the next "##" header
(or end of body) becomes the "What's New" content. HTML comments are
stripped. If the section is missing or empty, a default fallback is used.

Outputs (GITHUB_OUTPUT):
    title=<release title>
    body_path=<temp file with full release body>
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

BODY_TEMPLATE = """## Có gì mới / What's new

{whats_new}
{pr_reference}

## Tải về / Downloads

| Dùng cho / For | Tệp / File |
|---|---|
{downloads}

## Cập nhật / Updating

App không tự cài. Tải tệp cần dùng rồi cài đè lên bản đang dùng. **Đang dùng bản dùng thử trên Android** thì phải gỡ bản đó ra một lần rồi mới cài được bản này, và đăng nhập lại: bản dùng thử ký bằng khóa khác. Windows có thể cảnh báo vì tệp chưa ký số: bấm **More info** rồi **Run anyway**.

Nothing installs itself. Download what you need and install it over what you have. **With a trial version on Android**, uninstall that once first and sign in again: trial versions are signed with another key. Windows may warn because the files carry no paid signature: choose **More info**, then **Run anyway**.

{platform_versions}

Dựa trên / Based on [ClipCascade](https://github.com/Sathvik-Rao/ClipCascade) của / by Sathvik Rao, [GPL-3.0]({repository}/blob/{tag}/LICENSE). Mã nguồn của bản này / Source of this version: {repository}/tree/{tag}
"""

# In this order. Only what is in the release is listed.
DOWNLOADS = (
    ("Windows", ("ClipCascade.exe", "chạy ngay, không phải cài / runs without installing"), ("ClipCascade.msi", "bộ cài / installer")),
    ("Android", ("ClipCascade.apk", "")),
    ("Máy chủ trên Windows / Server on Windows", ("ClipCascade-May-chu-Windows.zip", "có sẵn Java / with its own Java")),
    ("Máy chủ trên máy thuê Ubuntu / Server on a rented Ubuntu machine", ("clipcascade-may-chu.tar.gz", "")),
    ("Máy chủ, cần Java 21 / Server, needs Java 21", ("ClipCascade-Server-JRE_21.jar", ""), ("docker-compose.yml", "Docker"),
     ("ClipCascade-Server-licences.txt", "giấy phép của các phần bên trong / licences of what is inside")),
    ("macOS", ("ClipCascade-Apple_macOS.ARM_M-Series.zip", "Apple Silicon"), ("ClipCascade-Apple_macOS.Intel-Series.zip", "Intel")),
    ("Linux", ("ClipCascade_Linux.zip", ""), ("ClipCascade_Linux.tar.xz", "")),
)


def list_downloads(present: set[str]) -> str:
    rows = []
    for use, *files in DOWNLOADS:
        named = [f"`{name}`" + (f" ({about})" if about else "") for name, about in files if name in present]
        if named:
            rows.append(f"| {use} | {'<br>'.join(named)} |")
    unknown = present - {name for _, *files in DOWNLOADS for name, _ in files}
    if unknown:
        sys.exit(f"::error::No description for {sorted(unknown)}. Add it to build_release_body.py.")
    return "\n".join(rows)


DEFAULT_WHATS_NEW = "_See PR linked below for details._"

SECTION_HEADERS = ("description", "what's new", "whats new", "release notes")

HEADER_RE = re.compile(r"^\s*##\s+(.+?)\s*$", re.MULTILINE)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def extract_whats_new(pr_body: str) -> str:
    if not pr_body:
        return ""

    headers = [(m.start(), m.end(), m.group(1).strip().lower())
               for m in HEADER_RE.finditer(pr_body)]
    if not headers:
        return ""

    target_idx = None
    for i, (_, _, name) in enumerate(headers):
        if name in SECTION_HEADERS:
            target_idx = i
            break
    if target_idx is None:
        return ""

    start = headers[target_idx][1]
    end = headers[target_idx + 1][0] if target_idx + 1 < len(headers) else len(pr_body)

    section = pr_body[start:end]
    section = HTML_COMMENT_RE.sub("", section)
    return section.strip()


def emit_output(key: str, value: str) -> None:
    out = os.environ.get("GITHUB_OUTPUT")
    if not out:
        print(f"{key}={value}")
        return
    with open(out, "a", encoding="utf-8") as f:
        f.write(f"{key}<<__BODY_END__\n{value}\n__BODY_END__\n")


def main() -> None:
    pr_body = os.environ.get("PR_BODY", "")
    pr_number = os.environ.get("PR_NUMBER", "").strip()
    repo = os.environ.get("REPO", "").strip()
    release_version = os.environ.get("RELEASE_VERSION", "").strip()
    if not release_version:
        sys.exit("RELEASE_VERSION env var is empty")
    versions = json.loads(os.environ.get("VERSIONS_JSON", "{}"))
    platform_labels = {
        "windows": "Windows",
        "macos": "macOS",
        "linux_gui": "Linux GUI",
        "linux_non_gui": "Linux CLI",
        "android": "Android",
        "server": "Server / Docker",
    }
    present = {path.name for path in Path(os.environ.get("ASSET_DIR", "release-assets")).iterdir()}
    # The other platforms have a number in version.json too, from before this project's first release.
    released = {
        "windows": "ClipCascade.exe", "macos": "ClipCascade-Apple_macOS.ARM_M-Series.zip", "linux_gui": "ClipCascade_Linux.zip",
        "linux_non_gui": "ClipCascade_Linux.zip", "android": "ClipCascade.apk", "server": "ClipCascade-Server-JRE_21.jar",
    }
    platform_versions = "\n".join(
        ["| Platform | Version |", "|---|---|"]
        + [f"| {label} | {versions[key]} |" for key, label in platform_labels.items()
           if key in versions and released[key] in present]
    )

    whats_new = extract_whats_new(pr_body) or DEFAULT_WHATS_NEW

    if pr_number and repo:
        pr_reference = f"\n_— from [PR #{pr_number}](https://github.com/{repo}/pull/{pr_number})_"
    elif pr_number:
        pr_reference = f"\n_— from PR #{pr_number}_"
    else:
        pr_reference = ""

    title = f"ClipCascade v{release_version}"
    body = BODY_TEMPLATE.format(
        version=release_version,
        platform_versions=platform_versions,
        downloads=list_downloads(present),
        repository=f"https://github.com/{repo}",
        tag=f"v{release_version}",
        whats_new=whats_new,
        pr_reference=pr_reference,
    )

    fd, path = tempfile.mkstemp(prefix="release-body-", suffix=".md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body)

    # Title via GITHUB_OUTPUT (single line, no special chars expected)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"title={title}\n")
            f.write(f"body_path={path}\n")
    else:
        print(f"title={title}")
        print(f"body_path={path}")

    print(f"--- title ---\n{title}\n--- body ---\n{body}")


if __name__ == "__main__":
    main()
