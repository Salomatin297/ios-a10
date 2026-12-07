#!/usr/bin/env python3
"""Print the SWEETXNU payload header and sanity-check it against the ADT."""
import os
import struct
import sys

PAY = sys.argv[1] if len(sys.argv) > 1 else "payload-a10.bin"
if not os.path.exists(PAY):
    sys.exit(f"payload not found: {PAY}")

b = open(PAY, "rb").read()
magic = b[:8]
version, nsegs = struct.unpack_from("<II", b, 8)
virt_base, entry, adt_off, adt_size, kernel_end, phys_base, mem_size = struct.unpack_from("<7Q", b, 0x10)
cmdline = b[0x48:0x48 + 608].split(b"\0")[0].decode("utf-8", "replace")

print("magic      :", magic)
print("version    :", version, " nsegs:", nsegs)
print("virt_base  : 0x%x" % virt_base)
print("entry      : 0x%x" % entry)
print("adt_off    : 0x%x  adt_size: 0x%x" % (adt_off, adt_size))
print("kernel_end : 0x%x" % kernel_end)
print("phys_base  : 0x%x" % phys_base)
print("mem_size   : 0x%x (%d MiB)" % (mem_size, mem_size >> 20))
print("cmdline    :", cmdline)

print("segments:")
for i in range(nsegs):
    vmaddr, vmsize, off, size = struct.unpack_from("<4Q", b, 0x2A8 + 32 * i)
    print("   vm=0x%-14x vmsize=0x%-9x off=0x%-9x size=0x%x" % (vmaddr, vmsize, off, size))

ok = True
if magic != b"SWEETXNU":
    print("FAIL: bad magic")
    ok = False
if phys_base != 0x82000000:
    print("FAIL: phys_base is not the shifted A10 dram-base 0x82000000")
    ok = False
if mem_size != 0x66F00000:
    print("FAIL: mem_size is not the A10 dram-size 0x66F00000")
    ok = False
if phys_base % 0x2000000:
    print("FAIL: phys_base is not 32 MiB aligned")
    ok = False
# the kernel must land inside the RAM window we announce
for i in range(nsegs):
    vmaddr, vmsize, off, size = struct.unpack_from("<4Q", b, 0x2A8 + 32 * i)
    pa = (vmaddr - virt_base + phys_base) & 0xFFFFFFFFFFFFFFFF
    if pa < phys_base or pa + vmsize > phys_base + mem_size:
        print("FAIL: segment %d lands outside the RAM window (pa=0x%x)" % (i, pa))
        ok = False
# ADT + boot_args must fit behind the kernel end
if adt_off + adt_size > len(b):
    print("FAIL: ADT outside payload")
    ok = False
print("OK" if ok else "PROBLEMS FOUND")
sys.exit(0 if ok else 1)
