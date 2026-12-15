#!/usr/bin/env python3
"""Build 0190 (bounded colour-order scan of composed surface and panel).

Base: work/patchgen-0190/fwd, a snapshot of work/probe136-stage after 0189.

The icon placeholders are filled with known centre colours (sweetgl
icon_placeholder_fill).  At present milestones this scans the composed
display surface and the panel copy, decoding each pixel both as B,G,R,A
(the a8r8g8b8 panel/BGRA display order) and as R,G,B,A, and logs how many
samples match the known palette under each decode.  That proves whether the
composed frame reaches the panel with the right channel order or with red
and blue swapped, without another trace-only probe.  The scan samples
every fourth pixel and is capped at 12 milestones.
"""
import os
import shutil
import subprocess
import sys

ROOT = r"C:\Users\User\iOS-Port"
BASE = os.path.join(ROOT, "work", "patchgen-0190", "fwd")
STAGE = os.path.join(ROOT, "work", "probe136-stage")
TMP = os.path.join(ROOT, "work", "patchgen-0190")
REPO = os.path.join(TMP, "repo")
OUT_DIR = os.path.join(ROOT, "work", "diag-sweetgl", "xnu", "patches")
OUT_NAME = "0190-a10-framebuffer-color-order-scan.patch"
FILES = ["iokit/Kernel/arm/SweetFramebuffer.cpp"]

MARKERS = [
    "SWEET_FB_COLOR_SCANS 12",
    "sweet_fb_color_scan",
    "SWEET FB: color scan %u fc %u surf",
    "SWEET FB: color scan %u fc %u panel",
    "bytes B,G,R,A",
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
            sys.exit("SweetFramebuffer.cpp is missing %r" % m)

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
