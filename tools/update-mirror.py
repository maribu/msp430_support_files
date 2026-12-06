#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marian Buschsieweke
# SPDX-License-Identifier: BSD-3-Clause
"""Update the `mirror` branch with MSP430 GCC support files releases from TI.

The releases are listed in `releases.json` (in the root of the `main` branch),
oldest first. This script looks up the most recent tag in the worktree of the
`mirror` branch and imports every release listed after it: one commit per
release, with the zip contents byte for byte, tagged `v<version>`. The release
notes of each release are taken from `upstream/CHANGELOG.md`.

Releases marked as `manual` in `releases.json` are not available as zip
archive. The script stops at such a release; import it by hand as described in
README.md, then run the script again to continue after it. With
`--print-message <version>`, the script prints the commit message to use.

The location of the mirror worktree is read from `.setup.json` in the root of
the `main` branch. See README.md for details.

Only the Python standard library is used.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import NoReturn, NotRequired, TypedDict

SCRIPT = Path(__file__).resolve()
REPO = SCRIPT.parent.parent
SCRIPT_PATH = SCRIPT.relative_to(REPO).as_posix()
SETUP_FILE = REPO / ".setup.json"
RELEASES_FILE = REPO / "releases.json"
CHANGELOG_FILE = REPO / "upstream" / "CHANGELOG.md"
TAG_PREFIX = "v"

SETUP_HELP: str = f"""\
A git worktree of the `mirror` branch needs to be set up and configured in
{SETUP_FILE}.

You probably want to clone the `main` branch into `msp430-support-files/main`
and create the worktree in `msp430-support-files/mirror` from there:

    cd msp430-support-files/main
    git worktree add ../mirror mirror

(To start a mirror from scratch instead, use
`git worktree add --orphan -b mirror ../mirror`.)

Then create {SETUP_FILE.name} in msp430-support-files/main containing:

    {{"mirror_worktree": "../mirror"}}

Relative paths are resolved relative to the directory containing
{SETUP_FILE.name}.
"""

# Make sure the user's git configuration cannot alter the files on the way
# into the repository (e.g. line ending conversion), so that the mirror stays
# byte for byte identical to the zip contents.
GIT_BYTE_EXACT: list[str] = [
    "-c",
    "core.autocrlf=false",
    "-c",
    "core.eol=lf",
    "-c",
    "core.safecrlf=false",
    "-c",
    "core.attributesFile=/dev/null",
]


class Release(TypedDict):
    """One entry of `releases.json`. See README.md for the meaning of the fields."""

    version: str
    date: str
    date_source: str
    release_page: str
    md5: str
    zip: NotRequired[str]
    strip_prefix: NotRequired[str]
    manual: NotRequired[bool]
    source: NotRequired[str]


def die(msg: str) -> NoReturn:
    """Print an error message and exit with a non-zero exit code.

    :param msg: The error message to print
    :raises SystemExit: Always
    """
    sys.exit(f"error: {msg}")


def git(worktree: Path, *args: str, env: dict[str, str] | None = None) -> str:
    """Run a git command in the given worktree.

    The git configuration is overridden so that git cannot alter the content
    of files (see :data:`GIT_BYTE_EXACT`).

    :param worktree: The git worktree to run the command in
    :param args: The git subcommand and its arguments
    :param env: Additional environment variables to set for the command,
        defaults to None
    :raises subprocess.CalledProcessError: If git exits with a non-zero code
    :return: The standard output of the command, with surrounding whitespace
        removed
    """
    result = subprocess.run(
        ["git", "-C", str(worktree), *GIT_BYTE_EXACT, *args],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        env=None if env is None else {**os.environ, **env},
    )
    return result.stdout.strip()


def load_worktree() -> Path:
    """Read the location of the mirror worktree from the setup file and check it.

    :raises SystemExit: If the setup file is missing or invalid, or if the
        worktree is not a clean checkout of the `mirror` branch
    :return: The absolute path of the mirror worktree
    """
    try:
        setup = json.loads(SETUP_FILE.read_text())
        worktree = (SETUP_FILE.parent / Path(setup["mirror_worktree"])).resolve()
    except (OSError, ValueError, KeyError, TypeError) as e:
        sys.exit(
            f"error: cannot read the mirror worktree from {SETUP_FILE}: {e}\n\n{SETUP_HELP}"
        )
    if not (worktree / ".git").exists():
        sys.exit(f"error: {worktree} is not a git worktree\n\n{SETUP_HELP}")
    branch = git(worktree, "symbolic-ref", "--short", "HEAD")
    if branch != "mirror":
        die(f"{worktree} has `{branch}` checked out, expected `mirror`")
    if git(worktree, "status", "--porcelain", "--ignored"):
        die(f"{worktree} is not clean, refusing to touch it")
    return worktree


def latest_version(worktree: Path) -> str | None:
    """Get the version of the most recent release imported into the mirror.

    :param worktree: The mirror worktree
    :raises SystemExit: If the mirror branch has commits, but no release tag
    :return: The version of the most recent release tag (without
        :data:`TAG_PREFIX`), or None if the mirror branch has no commits yet
    """
    try:
        git(worktree, "rev-parse", "--verify", "--quiet", "HEAD")
    except subprocess.CalledProcessError:
        return None  # empty orphan branch, nothing imported yet
    try:
        tag = git(
            worktree, "describe", "--tags", "--abbrev=0", "--match", f"{TAG_PREFIX}*"
        )
    except subprocess.CalledProcessError:
        die("the mirror branch has commits, but no release tag")
    return tag.removeprefix(TAG_PREFIX)


def download(url: str, md5: str, dest: Path) -> None:
    """Download a file and verify its MD5 checksum.

    :param url: The URL to download
    :param md5: The expected MD5 checksum, as hex string
    :param dest: The path to store the downloaded file at
    :raises urllib.error.URLError: If the download fails
    :raises SystemExit: If the checksum does not match
    """
    print(f"  downloading {url}")
    with urllib.request.urlopen(url) as response, open(dest, "wb") as f:
        shutil.copyfileobj(response, f)
    actual = hashlib.md5(dest.read_bytes()).hexdigest()
    if actual != md5:
        die(f"MD5 mismatch for {url}: expected {md5}, got {actual}")


def extract(zip_path: Path, strip_prefix: str, dest: Path) -> None:
    """Extract a zip archive, removing a common prefix from all paths.

    The file contents are written byte for byte. Directories are not created
    explicitly, as git does not track them anyway.

    :param zip_path: The zip archive to extract
    :param strip_prefix: The prefix to remove from all paths in the archive
        (e.g. `"msp430-gcc-support-files/"`), may be empty
    :param dest: The directory to extract into
    :raises SystemExit: If a path does not start with `strip_prefix`, or if
        it would be written outside of `dest` or into `.git`
    """
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            if not info.filename.startswith(strip_prefix):
                die(f"{info.filename} does not start with {strip_prefix!r}")
            name = PurePosixPath(info.filename[len(strip_prefix) :])
            if name.is_absolute() or ".." in name.parts or name.parts[0] == ".git":
                die(f"refusing to extract suspicious path {info.filename}")
            target = dest.joinpath(*name.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(info))


def release_notes(version: str) -> str:
    """Get TI's release notes of a release from :data:`CHANGELOG_FILE`.

    The release notes are the lines between `<!-- BEGIN release notes <version> -->`
    and `<!-- END release notes <version> -->`. An enclosing ```` ```text ````
    fence, surrounding blank lines and trailing whitespace are removed.

    :param version: The version of the release
    :raises SystemExit: If the release notes are missing
    :return: The release notes
    """
    begin = f"<!-- BEGIN release notes {version} -->"
    end = f"<!-- END release notes {version} -->"
    lines = CHANGELOG_FILE.read_text(encoding="utf-8").splitlines()
    if lines.count(begin) != 1 or lines.count(end) != 1:
        die(f"{CHANGELOG_FILE} needs exactly one `{begin}` and one `{end}` line")
    notes = [line.rstrip() for line in lines[lines.index(begin) + 1 : lines.index(end)]]
    if notes and notes[0].startswith("```") and notes[-1] == "```":
        notes = notes[1:-1]
    text = "\n".join(notes).strip("\n")
    if not text:
        die(f"the release notes of version {version} in {CHANGELOG_FILE} are empty")
    return text


def commit_message(release: Release) -> str:
    """Build the commit message for a release.

    :param release: The release to build the commit message for
    :raises SystemExit: If the release notes are missing
    :return: The commit message
    """
    version = release["version"]
    if release.get("manual"):
        origin = (
            f"Source: {release['source']}\n"
            f"MD5: {release['md5']}\n"
            f"\n"
            f"Not available as zip archive; imported by hand as described in\n"
            f"README.md of the main branch.\n"
        )
    else:
        origin = f"Archive: {release['zip']}\nMD5: {release['md5']}\n"
    message = (
        f"feat: update MSP430 support files to version {version}\n"
        f"\n"
        f"Release page: {release['release_page']}\n"
        f"{origin}"
        f"\n"
        f"Release notes:\n"
        f"\n"
        f"{release_notes(version)}\n"
    )
    if not release.get("manual"):
        message += f"\nAssisted-by: Python Helper Script {SCRIPT_PATH}\n"
    return message


def import_release(worktree: Path, release: Release, tmpdir: Path) -> None:
    """Import a release into the mirror as a single, tagged commit.

    The content of the worktree is replaced with the content of the release's
    zip archive. The commit date is set to the release date.

    :param worktree: The mirror worktree
    :param release: The release to import
    :param tmpdir: A directory to download the zip archive to
    :raises SystemExit: If downloading or extracting the zip archive fails
    :raises subprocess.CalledProcessError: If a git command fails
    """
    version = release["version"]
    print(f"importing support files version {version}")
    message = commit_message(release)  # fail early if release notes are missing
    zip_path = tmpdir / f"{version}.zip"
    download(release["zip"], release["md5"], zip_path)

    # Replace the whole content of the worktree with the zip content
    git(worktree, "rm", "-r", "-q", "--ignore-unmatch", ".")
    extract(zip_path, release["strip_prefix"], worktree)
    git(worktree, "add", "--all", "--force", ".")

    date = f"{release['date']}T12:00:00+0000"
    git(
        worktree,
        "commit",
        "-q",
        "--cleanup=verbatim",
        "-m",
        message,
        env={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
    )
    git(worktree, "tag", f"{TAG_PREFIX}{version}")


def main() -> None:
    """Import all releases newer than the most recent one in the mirror.

    :raises SystemExit: If the mirror is not set up correctly, or if its most
        recent release tag is not listed in `releases.json`
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--print-message",
        metavar="VERSION",
        help="print the commit message for the given release and exit",
    )
    args = parser.parse_args()

    releases: list[Release] = json.loads(RELEASES_FILE.read_text())
    versions = [r["version"] for r in releases]

    if args.print_message is not None:
        if args.print_message not in versions:
            die(f"version {args.print_message} is not in {RELEASES_FILE.name}")
        print(commit_message(releases[versions.index(args.print_message)]), end="")
        return

    worktree = load_worktree()

    latest = latest_version(worktree)
    if latest is None:
        start = 0
    elif latest in versions:
        start = versions.index(latest) + 1
    else:
        die(
            f"latest tag in the mirror is {TAG_PREFIX}{latest}, which is not in {RELEASES_FILE.name}"
        )

    if start == len(releases):
        print(f"mirror is up to date (version {latest})")
        return

    with tempfile.TemporaryDirectory() as tmpdir:
        for release in releases[start:]:
            if release.get("manual"):
                die(
                    f"version {release['version']} is not available as zip archive.\n"
                    f"Import it by hand into {worktree} as described in README.md,\n"
                    f"then run this script again to continue after it."
                )
            import_release(worktree, release, Path(tmpdir))

    print(
        f"done. Review the result in {worktree}, then push with:\n"
        f"    git -C {worktree} push origin mirror --tags"
    )


if __name__ == "__main__":
    main()
