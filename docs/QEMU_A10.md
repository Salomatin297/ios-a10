# A10 (Galaxy A10 / SM-A105F) QEMU runner

`tools/qemu-a10.py` boots an A10 `SWEETXNU` payload on QEMU's `virt`
board with GICv2, 16K kernel VM pages, the A10 framebuffer geometry and the
`SWHOLES1` reservation list. It is an offline smoke test; it is not a
substitute for the phone.

## Full-RAM requirement

The A10 payload uses:

| item | value |
| --- | --- |
| DRAM base | `0x82000000` |
| XNU `memSize` | `0x66F00000` (1647 MiB) |
| panic log | `0xE8F00000` + `0x100000` |
| framebuffer | `0xEC000000` + `720*1600*4` |
| highest touched address | `0xEC465000` |

QEMU `virt` RAM starts at `0x40000000`, so the full A10 window needs a
guest of at least **2757 MiB** above `0x40000000`. The runner computes that
minimum and defaults to `3G`. Do **not** replace it with `-m 1G`/`-m 2G`
just to fit the host. A smaller guest does not cover the A10 window and
does not exercise the 16K mixed-page path (`PAGE_SHIFT=14`,
`ARM_PGSHIFT=12`, `PAGE_RATIO=4`). Do not shrink `mem_size`.

## Host commit and Windows workarounds

On Windows, QEMU also allocates a TCG JIT buffer. The runner passes
`-accel tcg,tb-size=128` by default (QEMU's default is 888 MiB) and checks
the host commit charge before launching. If guest + JIT cannot fit it exits
with status 4 and a clear message:

```
host commit: 1.09 GiB available, need ~3.12 GiB (guest 3G + JIT 128M)
[!] not enough host commit for full-RAM QEMU. ...
```

Free host RAM or enlarge the pagefile. `--force-low-mem` tries anyway for
diagnosis; a host-memory QEMU exit is not a kernel verdict.

On a tight host use all of:

```sh
python3 tools/qemu-a10.py PAYLOAD OUTDIR --secs 5 --smp 2 \
    --tb-size 8 --share-ram --ram-mb 2757 --force-low-mem \
    --kernel xnu/out/kernel.development.sweet
```

- `--tb-size 8` shrinks the TCG JIT buffer.
- `--share-ram` uses `memory-backend-ram,share=on,prealloc=off` plus
  `-numa node,memdev=ram`; this can fit when the default anonymous backend
  cannot be committed.
- `--ram-mb 2757` is the exact minimum; it leaves more host commit than
  `3G`. The runner rejects a value that does not cover the A10 window.

If QEMU fails at startup with `Could not allocate ...` or
`cannot set up guest memory 'virt.flash0'`, wait 15-20 s and retry. Windows
releases the previous guest's committed pages with a lag; this is not a
kernel result.

## ADT and payload

The device full-RAM ADT (`work/a10-fullram-4cpu.adt`) works under QEMU
with `cpus=2`. QEMU's own vCPU 0 reports MPIDR `0x0` while the ADT names
`0x100` as the boot core, but the early-boot smoke test only adopts and
runs the boot logical CPU, so the mismatch does not block the run. Using
the device ADT keeps the QEMU payload and the phone boot image identical
apart from the command line:

```sh
python3 tools/mkpayload.py xnu/out/kernel.development.sweet \
    work/a10-fullram-4cpu.adt /tmp/payload-a10-qemu-2cpu.bin \
    --cmdline 'debug=0xc serial=3 cpus=2 keepsyms=1 -noprogress wdt=-1 sweet_mem4g=1 nointr_consio=1'
python3 tools/qemu-a10.py /tmp/payload-a10-qemu-2cpu.bin /tmp/qemu-a10-2cpu \
    --secs 40 --smp 2 --ram-mb 2757 --tb-size 8 --share-ram --force-low-mem \
    --kernel xnu/out/kernel.development.sweet
```

`--smp N` must not exceed the number of CPU nodes in the payload ADT; the
runner rejects that before starting QEMU. `mkadt-a10.py --qemu
--qemu-cpus 2` still generates a QEMU-native ADT (`0x0,0x1`) if a test
needs those MPIDRs, but it is optional. Never flash the QEMU ADT; the
device ADT is the one used for the phone.

## Validated 0168 runs

Kernel CI `46043627792` (`544c1a1`), sha256
`27D27B8365C65D6FDA2CA6749C42C1A4E2FEBC9BAC9EE7D9B803AAB23DF9455E`.
All runs below booted with no panic and no `write_pte_fast`/waitq/turnstile
message:

| run | CPUs | time | ADT | kmem `free0` / `free` |
| --- | --- | --- | --- | --- |
| 1-core | 1 | 3 s | original | `b85dfc000` / `302364000` |
| 2-core | 2 | 8 s | original | `b69dfc000` / `2e6364000` |
| 2-core | 2 | 3 s | fresh seed1, 3G | `b5bdfc000` / `2d8364000` |
| 2-core | 2 | 3 s | fresh seed2, 2757M | `b6bdfc000` / `2e8364000` |
| 4-core | 4 | 5 s | fresh seed3, 2757M | `b69dfc000` / `2e6364000` |
| 2-core audit | 2 | 3 s | original, 2757M | `b55dfc000` / `2d2364000` |

`kmem claims=883a98000` and `placed=free0` in every run; `free0` varies
with the random ADT seed, not with a leak. CPUs published N/N and
`max_cpus` followed the payload. The 4-core QEMU pass does **not** resolve
probe70's hardware waitq/turnstile instability; timing and interrupt load
differ, so the 4-core hardware retry stays deferred.

## 0169/0170 early-boot runs and the touch blind spot

Kernel CI `46685264264` (`92761a4`) built 0169; CI `47858161214`
(`a1a9f9c`) built 0170. Both artifacts are 16,741,064 bytes with sha256
`B992563635D60AEE650C57A9BCF6849D37531821C78DFBE40686B28879224706`.
They are byte-identical: all current `sec_ts_write()` callers pass
`len=0` or `len=2`, so the 0170 bound change does not alter the generated
code. Treat 0170 as source hardening, not a different kernel.

| run | CPUs | time | result |
| --- | --- | --- | --- |
| `qemu-0169-1core-fresh` | 1 | 5 s | no panic, 174 sweetlog lines |
| `qemu-0169-2core` | 2 | 8 s | no panic, 179 sweetlog lines |
| `qemu-0169-4core-fresh` | 4 | 5 s | no panic, 189 sweetlog lines |
| `qemu-0170-2core` | 2 | 8 s | no panic, 179 sweetlog lines |

All four runs stop at `SWEET CPU: boot logical=0` in
`_processor_idle`/`_ml_get_timebase`. They never reach
`sweet_emmc_rootdev()`, so `a10_touch_init()` is not called and none of
the HSI2C/QCH/PCLK/USI MMIO executes. The 62.5 MHz guard, QCH/PCLK
readback, pinmux and timing paths are therefore **not exercised by
QEMU**. Do not cite these runs as touch validation; the QEMU result only
covers early boot and the absence of a general-code regression.

## Output and exit codes

The runner always writes `fb.png`, `fb.txt` (with `--kernel`), `regs.txt`,
`qemu.log`, `paniclog.bin`, `paniclog.txt` and `result.json` into the
output directory. With `--kernel` it also resolves `_sweet_log_ring` and
`_sweet_log_total` from the Mach-O and writes `sweetlog.bin`,
`sweetlog.pos` and `sweetlog.txt`.

- `paniclog.bin` is the 1 MiB buffer at `0xE8F00000`. On a clean boot it is
  all zero: normal `kprintf` output goes to the 4 MiB `sweet_log_ring`, not
  to `debug_putc`. After a panic the `FUNK` header supplies the panic and
  other-log offsets; `paniclog.txt` is empty on a clean boot.
- `sweetlog.txt` is the reconstructed 4 MiB console ring: the full boot log
  (`Darwin Kernel`, kmem, CPU publish, SweetFB). A short `pmemsave` is
  rejected (`sweetlog_error`) and a missing `Darwin Kernel` banner sets
  `sweetlog_banner: false`.
- A short framebuffer dump becomes `status: dump_failed` and exit 1, not
  `blank_screen`.
- `result.json` adds `paniclog_lines`, `sweetlog_lines`, `sweetlog_banner`
  and, on failure, `sweetlog_error` to the screen decode result.

| code | meaning |
| --- | --- |
| 0 | run completed; no panic observed (not proof of boot) |
| 1 | QEMU exited before the time limit, or a memory dump was short |
| 2 | visible panic (`--fail-on-panic`) |
| 3 | blank/undecodable framebuffer (`--fail-on-panic`) |
| 4 | insufficient host commit for the full-RAM guest |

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
