"""Check the Git index locally before sharing SeeU. Never print matching values."""

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

# Review the visible content, metadata and provenance before updating these pins.
# An ignored filename can still be added with git add -f or replace a tracked asset.
REVIEWED = {
    "docs/cameras.png": "9b715060a2f8336b637a9d80e265d7b1b25c31739b8bd04f477a92451b2ce34c",
    "docs/commands.png": "7387870fb25693ebcc37915f718474e5c1933785d561105a161a5fceb54ac8e3",
    "docs/history.png": "1df9cf488b5dea68c8b73d79ba6f2906a27704e6e3fc6a0aa0c45ebfb62e8e54",
    "docs/live.png": "14f3d02b08e418689d91276722d8693be5a23ae6f9b60e5590a5003e58033670",
    "docs/mobile.png": "0d00204a96dc520d476c81bdb032845926f3f26856f77a2bfc15377551526842",
    "seeu/sample.jpg": "f631c02209e65cfea1f21a06ef0980ab8669d652aa6d23f100c0e7a4398e8dfa",
    "seeu/loop-sample.mp4": "44109645d051080bbc14cb15b34d0c0415ba6f196256685dac641007ddd5943e",
    "seeu/models/nanodet.onnx": "4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186",
    "seeu/web/InterVariable.woff2": "d83a742b24f62473b562d424476bafc5ee39d499e32e0c69651880081e5a2aa0",
}
ROOT = Path(__file__).resolve().parents[1]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[a-zA-Z][\w-]*)+")
PAIR = re.compile(r"(?<![A-Za-z0-9])[A-HJ-NP-Z2-9]{5}-[A-HJ-NP-Z2-9]{5}(?![A-Za-z0-9])")
RULES = {
    "home directory": re.compile(r"(?i)(?:/(?:Users|home)/|[a-z]:\\Users\\)[\w.-]+"),
    "private IPv4": re.compile(
        r"(?<![\d.])(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)"
        r"(?:\.\d{1,3}){2}(?![\d.])"
    ),
    "credential": re.compile(
        r"(?i)(?:\bbearer\s+|seeu_session=|#pair=)[a-z0-9_.-]{8,}"
        r"|-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
        r"|(?:github_pat_|gh[pousr]_)[a-zA-Z0-9_]{20,}"
    ),
}


def private_mail(address):
    domain = address.rsplit("@", 1)[-1].lower()
    return domain not in {
        "users.noreply.github.com",
        "example.com",
        "example.org",
        "example.net",
    } and not domain.endswith(".invalid")


def findings(text):
    reasons = [label for label, pattern in RULES.items() if pattern.search(text)]
    if any(private_mail(mail) for mail in EMAIL.findall(text)):
        reasons.append("email")
    if any(code != "XXXXX-XXXXX" for code in PAIR.findall(text)):
        reasons.append("pairing code")
    return reasons


def check_file(path, body):
    if path in REVIEWED:
        if hashlib.sha256(body).hexdigest() != REVIEWED[path]:
            return ["review changed asset"]
        return []
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return ["unreviewed binary"]
    if "\0" in text:
        return ["unreviewed binary"]
    return findings(text)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def scan(identity=False):
    # Check tracked files that match project ignores, including forced additions.
    ignored = set(git("ls-files", "-ci", "--exclude-per-directory=.gitignore", "-z").split(b"\0"))
    problems = []
    files = git("ls-files", "--stage", "-z").split(b"\0")[:-1]
    if not files or git("rev-parse", "--show-prefix").strip():
        raise ValueError("Run from a SeeU checkout with a populated Git index.")
    for entry in files:
        metadata, raw = entry.split(b"\t", 1)
        mode, oid, stage = metadata.decode().split()
        path = raw.decode("utf-8", "replace")
        reasons = findings(path)
        display = "<redacted path>" if reasons else path
        if raw in ignored:
            reasons.append("matches .gitignore")
        elif stage != "0" or mode not in {"100644", "100755"}:
            reasons.append("conflict, symlink or submodule")
        else:
            reasons.extend(check_file(path, git("cat-file", "blob", oid)))
        if reasons:
            problems.append(f"{display} — {', '.join(reasons)}")
    if identity:
        for role in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
            ident = git("var", role).decode()
            email = re.search(r"<([^>]+)>", ident)
            if not email or "@" not in email[1] or private_mail(email[1]):
                problems.append(f"{role} — check the commit email")
    return len(files), problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--identity", action="store_true", help="also check the next commit's email addresses"
    )
    args = parser.parse_args()
    try:
        count, problems = scan(args.identity)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(
            f"Privacy check could not complete ({type(error).__name__}). Use a Git checkout.",
            file=sys.stderr,
        )
        return 2
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1
    print(f"Checked {count} staged files. No matches in the configured privacy checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
