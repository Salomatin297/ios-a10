#!/usr/bin/env python3
"""Validate the A10 full-RAM ADT before an XNU boot image is built.

The port must use the real A10 DRAM window and a CPU enumeration whose
first two entries are the only legal 2-core set:

    cpus=2 -> 0x100 (A53, boot core) + 0x000 (A73)
    cpus=4 -> 0x100 + 0x000 + 0x001 (A73) + 0x101 (A53)

Any other order silently tests a different machine.  This checker exists
because probe95 was built with dist/a10.adt (dram-base 0xC4000000, wrong
size, no sweet_mem4g=1) and was not a valid full-RAM test.

probe96 used the unshifted 0x80000000 base and overwrote SBOOT's
sec_debug_magic.  The current layout starts at 0x82000000 (32 MiB up,
still 32 MiB aligned) and ends at the unchanged panic log 0xE8F00000.

Usage:
    python tools/check_adt.py work/a10-fullram-4cpu.adt
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt  # noqa: E402

DRAM_BASE = 0x82000000
DRAM_SIZE = 0x66F00000
PANIC_BASE = 0xE8F00000
PANIC_SIZE = 0x100000
FB_BASE = 0xEC000000
FB_SIZE = 0x1400000

# First four nodes after the mandatory boot core.  cpus=2 takes the first
# two, cpus=4 takes all four.
EXPECTED = [
    (0x100, 'arm,cortex-a53'),
    (0x000, 'arm,cortex-a73'),
    (0x001, 'arm,cortex-a73'),
    (0x101, 'arm,cortex-a53'),
]


def child(node, name):
    for c in node.children:
        if c.name == name:
            return c
    return None


def find(node, name):
    if node.name == name:
        return node
    for c in node.children:
        got = find(c, name)
        if got is not None:
            return got
    return None


def raw(node, name):
    return node.prop(name)


def le32(node, name):
    v = raw(node, name)
    if v is None:
        raise ValueError(f'{node.name}: missing {name}')
    if len(v) == 0:
        return 0
    if len(v) != 4:
        raise ValueError(f'{node.name}.{name}: expected 4 bytes, got {len(v)}')
    return struct.unpack('<I', v)[0]


def le64(node, name):
    v = raw(node, name)
    if v is None:
        raise ValueError(f'{node.name}: missing {name}')
    if len(v) != 8:
        raise ValueError(f'{node.name}.{name}: expected 8 bytes, got {len(v)}')
    return struct.unpack('<Q', v)[0]


def u64_pair(node, name):
    v = raw(node, name)
    if v is None:
        raise ValueError(f'{node.name}: missing {name}')
    if len(v) != 16:
        raise ValueError(f'{node.name}.{name}: expected 16 bytes, got {len(v)}')
    return struct.unpack('<2Q', v)


def cstr(node, name):
    v = raw(node, name)
    if v is None:
        return None
    return v.split(b'\0')[0].decode('ascii', 'replace')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('adt', help='raw A10 ADT (or IM4P-wrapped DeviceTree)')
    ap.add_argument('--qemu', action='store_true',
                    help='accept QEMU MPIDRs 0..N-1 instead of A10 MPIDRs')
    ap.add_argument('--qemu-cpus', type=int, default=2,
                    help='number of QEMU vCPUs to require with --qemu')
    args = ap.parse_args()

    if args.qemu:
        qemu_cpus = args.qemu_cpus
        if qemu_cpus < 1:
            print('FAIL: --qemu-cpus must be >= 1')
            return 1
        expected = [(i, 'arm,cortex-a53') for i in range(qemu_cpus)]
    else:
        expected = EXPECTED

    errors = []
    try:
        root, end = adt.parse(adt.load(args.adt))
    except Exception as exc:
        print(f'FAIL: cannot parse {args.adt}: {exc}')
        return 1

    chosen = find(root, 'chosen')
    if chosen is None:
        print('FAIL: no /chosen node')
        return 1

    try:
        base = le64(chosen, 'dram-base')
        size = le64(chosen, 'dram-size')
    except ValueError as exc:
        print(f'FAIL: {exc}')
        return 1

    if base != DRAM_BASE:
        errors.append(f'dram-base=0x{base:x}, expected 0x{DRAM_BASE:x}')
    if size != DRAM_SIZE:
        errors.append(f'dram-size=0x{size:x}, expected 0x{DRAM_SIZE:x}')

    try:
        panic_size = le32(chosen, 'embedded-panic-log-size')
    except ValueError as exc:
        errors.append(str(exc))
        panic_size = None
    if panic_size is not None and panic_size != PANIC_SIZE:
        errors.append(f'embedded-panic-log-size=0x{panic_size:x}, '
                      f'expected 0x{PANIC_SIZE:x}')

    cpus = find(root, 'cpus')
    if cpus is None:
        errors.append('no /cpus node')
        cpu_nodes = []
    else:
        cpu_nodes = [c for c in cpus.children if c.name.startswith('cpu')]

    if len(cpu_nodes) < len(expected):
        errors.append(f'/cpus has {len(cpu_nodes)} nodes, need at least '
                      f'{len(expected)}')

    seen = set()
    for i, node in enumerate(cpu_nodes):
        try:
            reg = le32(node, 'reg')
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if reg in seen:
            errors.append(f'duplicate CPU reg 0x{reg:x}')
        seen.add(reg)
        if i < len(expected):
            want_reg, want_compat = expected[i]
            got_compat = cstr(node, 'compatible') or ''
            if reg != want_reg:
                errors.append(f'cpu{i} reg=0x{reg:x}, expected 0x{want_reg:x}')
            if want_compat not in got_compat:
                errors.append(f'cpu{i} compatible={got_compat!r}, '
                              f'expected {want_compat}')

    fb = find(root, 'sweet-fbcon')
    if fb is None:
        errors.append('no /sweet-fbcon node')
    else:
        try:
            fb_base, fb_size = u64_pair(fb, 'reg')
        except ValueError as exc:
            errors.append(str(exc))
        else:
            if (fb_base, fb_size) != (FB_BASE, FB_SIZE):
                errors.append(f'sweet-fbcon reg=<0x{fb_base:x} 0x{fb_size:x}>, '
                              f'expected <0x{FB_BASE:x} 0x{FB_SIZE:x}>')

    pram = find(root, 'pram')
    if pram is None:
        errors.append('no /pram node')
    else:
        try:
            panic_base, panic_len = u64_pair(pram, 'reg')
        except ValueError as exc:
            errors.append(str(exc))
        else:
            if (panic_base, panic_len) != (PANIC_BASE, PANIC_SIZE):
                errors.append(f'pram reg=<0x{panic_base:x} 0x{panic_len:x}>, '
                              f'expected <0x{PANIC_BASE:x} 0x{PANIC_SIZE:x}>')

    if errors:
        print(f'FAIL: {args.adt}')
        for e in errors:
            print(f'  - {e}')
        return 1

    n = min(len(expected), len(cpu_nodes))
    order = ', '.join(f'0x{le32(c, "reg"):x}' for c in cpu_nodes[:n])
    print(f'OK: {args.adt}')
    print(f'  dram-base=0x{base:x} dram-size=0x{size:x} '
          f'({size >> 20} MiB)')
    print(f'  panic-log=0x{PANIC_BASE:x}+0x{PANIC_SIZE:x} '
          f'fb=0x{FB_BASE:x}+0x{FB_SIZE:x}')
    print(f'  first CPUs: {order}')
    if args.qemu:
        print(f'  QEMU vCPUs 0..{len(expected) - 1} (MPIDR Aff1=0)')
    else:
        print('  cpus=2 -> 0x100+0x0; cpus=4 -> 0x100+0x0+0x1+0x101')
    return 0


if __name__ == '__main__':
    sys.exit(main())
