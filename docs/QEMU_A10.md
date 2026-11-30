# A10 (Galaxy A10 / SM-A105F) QEMU runner

`tools/qemu-a10.py` boots an A10 `SWEETXNU` payload on QEMU's `virt`
board with GICv2, 16K kernel pages, the A10 framebuffer geometry and the
`SWHOLES1` reservation list. It is an offline smoke test; it is not a
substitute for the phone.

## Full-RAM requirement

The A10 payload uses:

| item | value |
| --- | --- |
| DRAM base | `0x80000000` |
| XNU `memSize` | `0x68F00000` (1679 MiB) |
| panic log | `0xE8F00000` + `0x100000` |
| framebuffer | `0xEC000000` + `720*1600*4` |
| highest touched address | `0xEC465000` |

QEMU `virt` RAM starts at `0x40000000`, so the full A10 window needs
`-m 3G`. The runner computes this from the payload; do **not** replace it
with `-m 1G`/`-m 2G` just to fit the host. A smaller guest does not cover
the A10 window and does not exercise the 16K mixed-page path
(`PAGE_SHIFT=14`, `ARM_PGSHIFT=12`, `PAGE_RATIO=4`).

On Windows, QEMU also allocates a TCG JIT buffer. The runner passes
`-accel tcg,tb-size=128` (QEMU's default is 888 MiB) and checks the host
commit charge before launching. If guest + JIT cannot fit it exits with
status 4 and a clear message:

```
host commit: 1.09 GiB available, need ~3.12 GiB (guest 3G + JIT 128M)
[!] not enough host commit for full-RAM QEMU. ...
```

Free host RAM or enlarge the pagefile. `--force-low-mem` tries anyway for
diagnosis; a host-memory QEMU exit is not a kernel verdict.

## QEMU ADT and payload

QEMU's boot vCPU reports MPIDR `0x0`, not the A10 boot core `0x100`.
Generate a QEMU-specific ADT with the required vCPU count:

```sh
python3 tools/mkadt-a10.py /tmp/qemu-a10-2cpu.adt --qemu --qemu-cpus 2
python3 tools/mkpayload.py xnu/out/kernel.development.sweet \
    /tmp/qemu-a10-2cpu.adt /tmp/payload-a10-qemu-2cpu.bin \
    --cmdline 'debug=0xc serial=3 cpus=2 keepsyms=1 -enable_kprintf_spam -noprogress wdt=-1 sweet_mem4g=1 nointr_consio=1'
python3 tools/qemu-a10.py /tmp/payload-a10-qemu-2cpu.bin /tmp/qemu-a10-2cpu \
    --secs 4 --smp 2 --kernel xnu/out/kernel.development.sweet
```

`--smp N` must not exceed the number of CPU nodes in the payload ADT; the
runner rejects that before starting QEMU.

## Device ADT is different

For the phone, use the full-RAM A10 enumeration:

```
0x100 (A53, boot core), 0x000 (A73), 0x001 (A73), 0x101 (A53)
```

`cpus=2` selects `0x100+0x000`; `cpus=4` selects all four. Three cores are
forbidden. Validate the device ADT before building a boot image:

```sh
python3 tools/check_adt.py work/a10-fullram-4cpu.adt
```

The QEMU ADT (`0x0,0x1`) must not be flashed, and the device ADT must not
be booted under QEMU: the boot-core MPIDR does not match.

## Output and exit codes

The runner writes `fb.png`, `fb.txt`, `regs.txt`, `qemu.log` and
`result.json` into the output directory. With `--kernel` it decodes the
early console with `_iso_font`.

| code | meaning |
| --- | --- |
| 0 | run completed; no panic observed (not proof of boot) |
| 1 | QEMU exited before the time limit |
| 2 | visible panic (`--fail-on-panic`) |
| 3 | blank/undecodable framebuffer (`--fail-on-panic`) |
| 4 | insufficient host commit for the full-RAM guest |
