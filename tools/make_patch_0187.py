#!/usr/bin/env python3
"""Build 0187 (display off keeps the frame) and 0188 (surface flush skip).

Base: work/patchgen-0185/fwd, the tree CI built from 0185.  Patch 0186
only touches SweetSurface.cpp, so the SweetFramebuffer.cpp and
SweetMali.cpp there are exactly what 0186 leaves in place.

0187 stops the display-off fade from halving fPixels: fPixels is the
published default framebuffer surface, and destroying it leaves CA with
a black frame that a static UI never replaces.

0188 skips surface BOs in the pre-submit cache flush (the unlock and
swap paths already clean them) and logs how long the remaining flushes
take per queue window.
"""
import os
import shutil
import subprocess
import sys

ROOT = r"C:\Users\User\iOS-Port"
BASE = os.path.join(ROOT, "work", "patchgen-0185", "fwd")
STAGE = os.path.join(ROOT, "work", "probe136-stage")
TMP = os.path.join(ROOT, "work", "patchgen-0187")
REPO = os.path.join(TMP, "repo")
OUT_DIR = os.path.join(ROOT, "work", "diag-sweetgl", "xnu", "patches")
OUTS = [
    ("0187-a10-display-off-keeps-frame.patch",
     ["iokit/Kernel/arm/SweetFramebuffer.cpp"]),
    ("0188-a10-mali-skip-preflush-surfaces.patch",
     ["iokit/Kernel/arm/SweetMali.cpp"]),
]

MARKERS = {
    "SweetFramebuffer.cpp": ["do not fade the panel pixels"],
    "SweetMali.cpp": [
        "surfaces are clean via unlock/swap",
        "cache flush %llu ms",
        "g_q_flush_abs",
    ],
}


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
    for name, marks in MARKERS.items():
        rel = "iokit/Kernel/arm/" + name
        text = read(os.path.join(STAGE, rel.replace("/", os.sep)))
        for m in marks:
            if m not in text:
                sys.exit("%s is missing %r" % (name, m))

    clean(REPO)
    os.makedirs(REPO)
    for rel in MARKERS:
        rel = "iokit/Kernel/arm/" + rel
        dst = os.path.join(REPO, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(BASE, rel.replace("/", os.sep)), dst)
    if git(["init", "-q"], REPO).returncode != 0:
        sys.exit("git init failed")
    if git(["add", "-A"], REPO).returncode != 0:
        sys.exit("git add (base) failed")
    if git(["commit", "-q", "-m", "base"], REPO).returncode != 0:
        sys.exit("git commit failed")

    # 0187 first, then 0188, each diffed against the previous staged state.
    for out_name, files in OUTS:
        for rel in files:
            shutil.copyfile(os.path.join(STAGE, rel.replace("/", os.sep)),
                            os.path.join(REPO, rel.replace("/", os.sep)))
        if git(["add", "-A"], REPO).returncode != 0:
            sys.exit("git add (%s) failed" % out_name)
        d = git(["diff", "--cached", "--no-color"], REPO)
        if d.returncode != 0 or not d.stdout:
            sys.exit("git diff failed: %s" % d.stderr)
        out = os.path.join(OUT_DIR, out_name)
        write(out, d.stdout)
        print("wrote %s (%d bytes)" % (out, len(d.stdout)))
        if git(["commit", "-q", "-m", out_name], REPO).returncode != 0:
            sys.exit("git commit (%s) failed" % out_name)

        rev = os.path.join(TMP, "rev-" + out_name)
        clean(rev)
        for rel in files:
            write(os.path.join(rev, rel.replace("/", os.sep)),
                  read(os.path.join(STAGE, rel.replace("/", os.sep))))
        chk = subprocess.run(["git", "apply", "--reverse", "--check", out],
                             cwd=rev, capture_output=True, text=True)
        if chk.returncode != 0:
            sys.exit("reverse check failed: %s" % chk.stderr)
        print("reverse check ok")


if __name__ == "__main__":
    main()
