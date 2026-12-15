#!/usr/bin/env python3
"""Build 0189 (completion cache flush also skips surface BOs).

Base: work/patchgen-0189/fwd, a snapshot of work/probe136-stage after
0187/0188 (what CI built for probe136).

0188 stopped the pre-submit flush from cleaning surface BOs; completion
still flushed surfaces for fragment jobs.  present() flushes the presented
surface itself after waiting for its job sequence (and CPU writes are
cleaned by IOSurface unlock), so the completion flush can skip surfaces as
well.  Vertex/tiler and other non-surface BOs keep their completion flush.
"""
import os
import shutil
import subprocess
import sys

ROOT = r"C:\Users\User\iOS-Port"
BASE = os.path.join(ROOT, "work", "patchgen-0189", "fwd")
STAGE = os.path.join(ROOT, "work", "probe136-stage")
TMP = os.path.join(ROOT, "work", "patchgen-0189")
REPO = os.path.join(TMP, "repo")
OUT_DIR = os.path.join(ROOT, "work", "diag-sweetgl", "xnu", "patches")
OUT_NAME = "0189-a10-mali-skip-completion-surface-flush.patch"
FILES = ["iokit/Kernel/arm/SweetMali.cpp"]

MARKERS = [
    "completion flush can skip surfaces too",
    "not that the surface cache is clean",
    "mali_flush_bos(bos, nbo, false);",
]


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read().replace("\r\n", "\n")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def git(args, cwd):
    return subprocess.run(["git", "-c", "core.autocrlf=false",
                           "-c", "user.name=patchgen",
                           "-c", "user.email=patchgen@localhost"] + args,
                          cwd=cwd, capture_output=True, text=True)


def clean(path):
    if os.path.exists(path):
        subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", path],
                       capture_output=True)


def main():
    text = read(os.path.join(STAGE, FILES[0].replace("/", os.sep)))
    for m in MARKERS:
        if m not in text:
            sys.exit("SweetMali.cpp is missing %r" % m)
    if "mali_flush_bos(bos, nbo, (req & 1) != 0);" in text:
        sys.exit("old completion flush is still present")

    clean(REPO)
    os.makedirs(REPO)
    for rel in FILES:
        dst = os.path.join(REPO, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(BASE, rel.replace("/", os.sep)), dst)
    if git(["init", "-q"], REPO).returncode != 0:
        sys.exit("git init failed")
    if git(["add", "-A"], REPO).returncode != 0:
        sys.exit("git add (base) failed")
    if git(["commit", "-q", "-m", "base"], REPO).returncode != 0:
        sys.exit("git commit failed")

    for rel in FILES:
        shutil.copyfile(os.path.join(STAGE, rel.replace("/", os.sep)),
                        os.path.join(REPO, rel.replace("/", os.sep)))
    if git(["add", "-A"], REPO).returncode != 0:
        sys.exit("git add failed")
    d = git(["diff", "--cached", "--no-color"], REPO)
    if d.returncode != 0 or not d.stdout:
        sys.exit("git diff failed: %s" % d.stderr)
    out = os.path.join(OUT_DIR, OUT_NAME)
    write(out, d.stdout)
    print("wrote %s (%d bytes)" % (out, len(d.stdout)))

    rev = os.path.join(TMP, "rev-" + OUT_NAME)
    clean(rev)
    for rel in FILES:
        write(os.path.join(rev, rel.replace("/", os.sep)),
              read(os.path.join(STAGE, rel.replace("/", os.sep))))
    chk = subprocess.run(["git", "apply", "--reverse", "--check", out],
                         cwd=rev, capture_output=True, text=True)
    if chk.returncode != 0:
        sys.exit("reverse check failed: %s" % chk.stderr)
    print("reverse check ok")


if __name__ == "__main__":
    main()
