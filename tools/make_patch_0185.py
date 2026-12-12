#!/usr/bin/env python3
"""Build 0185 (A10 real cache maintenance + gather experiments).

Base: work/ci49006903562/buildtree/x/xnu, the tree CI produced from
0184 (SHA-256 verified against work/probe130-stage before the probe131
edits).  Changed sources: SweetMali.cpp, SweetSurface.cpp,
SweetFramebuffer.cpp.
"""
import os
import shutil
import subprocess
import sys

ROOT = r"C:\Users\User\iOS-Port"
BASE = os.path.join(ROOT, "work", "ci49006903562", "buildtree", "x", "xnu")
STAGE = os.path.join(ROOT, "work", "probe130-stage")
TMP = os.path.join(ROOT, "work", "patchgen-0185")
REPO = os.path.join(TMP, "repo")
OUT = os.path.join(ROOT, "work", "diag-sweetgl", "xnu", "patches",
                   "0185-a10-real-cache-maintenance.patch")

FILES = [
    "iokit/Kernel/arm/SweetFramebuffer.cpp",
    "iokit/Kernel/arm/SweetMali.cpp",
    "iokit/Kernel/arm/SweetSurface.cpp",
]

MARKERS = {
    "SweetMali.cpp": [
        "extern \"C\" void sweet_flush_dcache(vm_offset_t, size_t);",
        "sweet_flush_dcache(page, PAGE_SIZE);",
        "sweet_flush_dcache(va, (size_t)bo->size);",
        "SWEET MALI: import surface id %u %ux%u %llu bytes",
        "kIOMapDefaultCache, false);",
        "bo->kernelMap = md->map(cache);",
    ],
    "SweetSurface.cpp": [
        "sweet_gather_map",
        "sweet_flush_dcache((vm_offset_t)base, len);",
        "SWEET SURF: unlock flush id %u %s len %llu %llu ns nz %u/%u",
        "off %u cache %u",
    ],
    "SweetFramebuffer.cpp": [
        "sweet_fb_gather_raw",
        "sweet_flush_dcache(sbase, (size_t)slen);",
        "SWEET FB: gather raw id %u %dx%d sw %d raw %llu ns down %llu ns",
        "map %d va 0x%llx phys 0x%llx",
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
    for rel in FILES:
        a = read(os.path.join(BASE, rel.replace("/", os.sep)))
        b = read(os.path.join(STAGE, rel.replace("/", os.sep)))
        if a == b:
            sys.exit("%s: no change to diff" % rel)

    for name, marks in MARKERS.items():
        rel = "iokit/Kernel/arm/" + name
        text = read(os.path.join(STAGE, rel.replace("/", os.sep)))
        for m in marks:
            if m not in text:
                sys.exit("%s is missing %r" % (name, m))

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
        sys.exit("git add (0185) failed")
    d = git(["diff", "--cached", "--no-color"], REPO)
    if d.returncode != 0 or not d.stdout:
        sys.exit("git diff failed: %s" % d.stderr)
    write(OUT, d.stdout)
    print("wrote %s (%d bytes)" % (OUT, len(d.stdout)))

    rev = os.path.join(TMP, "rev")
    clean(rev)
    for rel in FILES:
        write(os.path.join(rev, rel.replace("/", os.sep)),
              read(os.path.join(STAGE, rel.replace("/", os.sep))))
    chk = subprocess.run(["git", "apply", "--reverse", "--check", OUT],
                         cwd=rev, capture_output=True, text=True)
    print("reverse-check rc=%d %s" % (chk.returncode, chk.stderr.strip()))

    fwd = os.path.join(TMP, "fwd")
    clean(fwd)
    for rel in FILES:
        write(os.path.join(fwd, rel.replace("/", os.sep)),
              read(os.path.join(BASE, rel.replace("/", os.sep))))
    app = subprocess.run(["git", "apply", "-p1", OUT],
                         cwd=fwd, capture_output=True, text=True)
    print("forward apply rc=%d %s" % (app.returncode, app.stderr.strip()))
    if app.returncode != 0:
        return 1
    for rel in FILES:
        if read(os.path.join(fwd, rel.replace("/", os.sep))) != \
                read(os.path.join(STAGE, rel.replace("/", os.sep))):
            print("mismatch after apply: %s" % rel)
            return 1
    print("apply ok")
    return 0 if chk.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
