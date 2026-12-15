# iOS 16 on sweet (Redmi Note 10 Pro, SM7150) - working notes

## >>> A10 PORT (Samsung Galaxy A10, SM-A105F) - active work 2026-11-13 <<<

### >>> UPDATE 2026-12-09: probe111 first visible output; 1125x2436 canvas <<<

The black screen was the ADT canvas, not the shader: probe100-embedded.adt
(used since probe102) carries `display-scale` 2 and a 720x1560 `disp0`
canvas while the kernel presents 1125x2436.  probe111 uses
`work/a10-fullram-1125.adt`, patched in place (only display-scale=3,
canvas-width=1125, canvas-height=2436; CPU order/RAM untouched) and verified
with `tools/check_adt.py`.

sweetgl fix on `diag/sweetgl-missing` efb4cf3 (CI 48341204618 green):
fn 0x3d's template does not declare s0, so the fallback is now
`texture2D(texture0, texcoordN.xy)`; shader sources are dumped in 160-byte
pieces (`sweet_drm_log` keeps 240 bytes incl. the kernel prefix) and the
compile log is 200 bytes.

probe111 boot A32E3F... (kernel-0173, cpus=2, SWEETGL_TRACE=1), padded
sweetgl 29BCFF... written to the ramdisk extent (verified readback), flashed
with the user's explicit confirmation.

Boot result: surfaces are now `1125x2436 bpr 4608 keys 11`;
`texture function 0x3d = texture2D(texture0, texcoordN.xy): installed`;
`program 9 = shaders 1 8`; full-screen draws `vp 0,0 1125x2436`;
`SWEET FB: stats ... nz 56028/56028 sum 15941476 max d0bfcf77`; fit copy
runs (`fit copy 1125x2436 at 0,0 720x1560`).  The panel shows a color image
instead of black.

Open: the image is not a recognizable UI yet - large flat color blocks and
dense vertical stripes in the user's photo.  Either the presented surface is
corrupted (GL IOSurface import row length/format) or the stripes are camera
moiré.  The compositor also idles after ~17 swaps (`SWEET FB: 10269 ms:
0 swaps`).  PosterBoard `sig 5 code 0x600000001` crashes identically in
probe102/110, so it is not a probe111 regression.

State: boot = probe111 A32E3F...; userdata ramdisk first 64 MiB restored to
verified 10AD... (readback + byte compare).  Next: dump a coarse luminance
map of the presented surface from the kernel to separate surface corruption
from panel/camera artifacts; then fix the import path and the idle
compositor.

### >>> UPDATE 2026-12-08: Power+VolumeDown reset root cause; 0172 GPU stage 1 <<<

The Power+VolumeDown hardware reset was the pre-0117 kernel, not the PMIC.
The old ring `dist/logs/cur/a10-sweetlog.bin` shows the chord holding Power
past the 3 s limit:

```
A10 KEYS: power held 3000 ms, shutting down
A10 KEYS: power off requested, trying PSCI SYSTEM_OFF
A10 KEYS: PSCI SYSTEM_OFF returned -1
A10 KEYS: PS_HOLD 00005300 -> 00005200
A10 KEYS: PSCI SYSTEM_RESET returned -1
A10 KEYS: power off failed, still running
```

Driving PS_HOLD low cuts the PMIC rails, which matches the observed power
loss. `0117` sets `A10_POWER_HOLD_MS 0` and logs
`A10 KEYS: power-key shutdown disabled`; probe97 carries it. The safe-boot ring
`dist/logs/probe74/a10-sweetlog.bin` shows VolumeDown delivered to iOS as HID
`0xea` with `sosd`/SpringBoard activity and no shutdown. The iOS power menu
itself has not been seen yet; no PMIC/ACPM write work is needed for this path.

`0172` (stage 1 of `docs/GPU_BIFROST_PORT.md`) is a 34,617-byte patch
(sha256 `8F424904D2EEFCBADE5920F7941BE96CFC263471E97353157019ECC82CC5C091`).
It applies to the latest tree (base `SweetMali.cpp` sha256 `3A8587...`, git
blob `e587498`) and produces sha256
`7DC9327B466E0DA66F45A6BEAC98A59E0E72D0B9C1137E17751D88472F66909D`. The
earlier `E57E...` value was the patched file of the first 0172 draft, not a
different base tree; both CI source trees contain the same base file.

CI run `48142458776` failed at the compile-time check
`static_assert(sizeof(SweetMaliVM) <= 16 KB)`: `OSDefineMetaClassAndStructors`
rejects a larger object, and the inline `tablesVA[1024]`/`tablesPA[1024]` plus
the VA bitmap made the VM ~32 KB. v3 moves the two table arrays and `vaBits`
to `IOMalloc` pools (freed in `SweetMaliVM::free()`); `execBits[16]` stays
inline and the object is now well under 16 KB. The first v3 push
(`cef5515`) then failed on the flattened pointer type (`uint64_t` instead of
`uint64_t **` for `tablesVA`); that is corrected in this patch. The hardened draft also keeps
the four lifetime/state fixes: a full GPU reset forgets all AS bindings even
when the cores do not come back; client free frees the BOs before destroying
the VM; `boReply` captures the BO fields before dropping its reference; and
`vm_destroy` drains the queue itself.

CI run `48157387852` (`70dd39d`) passed the build, the ARMv8.1 LSE scan and
all 0172 markers in 6m19s. `xnu-kernel-only` is 16,759,592 B, sha256
`3AFC7521B82D044E33FA4D2C64E91D1918D9259BD98F4A2E9407E79B75161093`.
The 2-core full-RAM QEMU payload `work/qemu-0172-2core-base.bin` (device ADT
`work/a10-fullram-4cpu.adt`, `cpus=2 sweet_mem4g=1`, 16,757,216 B) reports
`no_panic_observed`, `paniclog_lines=0` and 208 sweetlog lines:
`RAM 0x82000000-0xe8f00000 ... 1488 MiB for the VM`, both CPUs published
(`1/2`, `2/2`). A second payload with `sweetmali=1` (209 lines) also has no
panic; it stops at `SWEET MALI: not a Mali-G71 (GPU_ID 0xffffffff)` and
publishes no GPU service, which only proves the missing-hardware path is
graceful because QEMU has no Mali model.

probe99 is built for the device: boot image 16,889,856 B sha256
`E8CDD65E96A6D5C9044A897AEBCEF9B7F635D7573EDCAC84B2FA2FD459B16EFC`,
payload 16,757,216 B sha256
`04D4DB2F2BE530B3FA12E71D941CF68F8FBECE5D904F9BF16133195DFDD014F5`,
ZIP 6,114,457 B sha256
`54256304AFA410EE9FABE9F1F6AE02E5C8135604673846CFA5F9A46D9B605CF3`.
`check_payload.py`/`check_bootimg.py` pass (`0x82000000 + 0x66F00000`,
CPUs `0x100,0x0`, payload info at `0x1f000`). Only `boot` may be written;
the flash waits for explicit confirmation and a TWRP ADB connection.

### >>> UPDATE 2026-12-08: 0171 QEMU touch self-test passes; ISA target is ARMv8.0 <<<

CI `48079080096` (`18de7e2`) passed the build, the ARMv8.1 LSE scan and
all A10 markers. `xnu-kernel-only` is 16,741,176 B, sha256
`E89EADDECCF9CE3CD1D4B4C38865CFBC0E6299015D349D471971D1E5BAF8B1D8`.
The 2-core full-RAM payload `work/qemu-0171-2core-final.bin` is
16,738,800 B and uses the device ADT `work/a10-fullram-4cpu.adt` with
`cpus=2 sweet_mem4g=1 a10touch_sim=1 a10touch_debug=1 a10touch_ms=50`.

QEMU run `work/qemu-0171-2core-final` (40 s, `--smp 2 --ram-mb 2757
--tb-size 8 --share-ram --force-low-mem`) reports
`no_panic_observed`, `paniclog_lines=0` and 251 sweetlog lines. The log
contains `sweet_mem4g: RAM 0x82000000-0xe8f00000, 9 holes of 158 MiB,
1488 MiB for the VM`, both ADT CPUs published (`0x100`, `0x0`),
`A10 TOUCH: ready`, 20 scripted `A10 TOUCH: ev` records and
`A10 TOUCH: model self-test done, 20 events after 400 polls`; there is
no I2C/NAK/bus-lost line. As before, the run stops at
`SWEET CPU: boot logical=0` before `bsd_init`; the touch model starts
from `SweetHIDTouch::start()` and does not execute A10 GPIO/HSI2C MMIO.

The effective kernel ISA target is ARMv8.0. `0004` still shows
`-march=armv8.2-a+crypto`, but `0086-a10-4k-user-va.patch` replaces
that line with plain `-DARM64_BOARD_CONFIG_SWEET` and adds
`LARGE_MEMORY_DEFINE=... -mcpu=cortex-a53+crypto`; `CFLAGS_ARM64` and
`SFLAGS_ARM64` expand that define. The CI build log has 1,210 compile
commands with `-mcpu=cortex-a53+crypto` and zero with `-march=armv8*`,
so A73/A53 (no LSE) code is what actually gets built.

### >>> UPDATE 2026-12-08: probe97 log was stale; probe98 built <<<

The 2026-12-07 probe97 image used the short diagnostic cmdline
(`debug=0xc ... sweet_mem4g=1 nointr_consio=1`) and did not include
`rd=emmcroot0` or `sweetlog=1`. The log read back afterwards therefore
still held the previous probe83 boot (long cmdline, 591 MiB / 139323 free
pages); it is not evidence that an old payload was still executing.
`payload_info` in the boot image points at the correct appended payload
(`0x1f800 -> 0x1f820`, size `0xff6980`).

probe98 now embeds the full userland cmdline plus `sweet_mem4g=1`:
payload 16,738,688 B `47090A...`, boot image 16,871,424 B `F6ED7B...`,
ZIP 6,111,395 B `BB7EC1...`. `check_payload.py`/`check_bootimg.py` pass
(`0x82000000 + 0x66F00000`, CPUs `0x100,0x0`). Device flash/test pending;
only `boot` may be written.

0171 adds a QEMU stand for touch. `a10touch_sim=1` selects an in-kernel
sec_ts model instead of GPC2 bit-bang/HSI2C: device ID `53 45 7a 70 00`,
fw `ff`, boot status `0x20`, the `0x30` function mask and `0x10` sense-on
are accepted, and a scripted tap/swipe is fed through the real event
decoder and SweetHID path. It touches no A10 GPIO/HSI2C MMIO and starts
from `SweetHIDTouch::start()` because a short QEMU run does not reach
`bsd_init`/`sweet_emmc_rootdev`. QEMU reaches this thread with timer
interrupts still masked, so SIM-mode timed waits are skipped; the model
runs 400 bounded polls and then parks, instead of hanging on a deadline
that never fires.

### >>> UPDATE 2026-11-30: 0168 passes QEMU 1/2/4-core; panic/sweetlog dumps <<<

**0168 is compiled (CI `46043627792`, success) and now executed in QEMU.**
The artifact is `kernel.development.sweet` 16,740,320 bytes, sha256
`27D27B8365C65D6FDA2CA6749C42C1A4E2FEBC9BAC9EE7D9B803AAB23DF9455E`.
The 1-core full-RAM payload `work/qemu-a10-payload-0168.bin` is 16,732,352
bytes and passes `tools/check_payload.py` (`phys=0x80000000`,
`mem=0x68F00000`, `sweet_mem4g=1`).

The old host blocker was QEMU's default RAM backend, not XNU. The runner
now supports `--share-ram` (`memory-backend-ram,share=on,prealloc=off` +
`-numa node,memdev=ram`), `--ram-mb 2757` (the exact minimum covering
`0x40000000-0xEC465000`), `--tb-size 8`, and `--force-low-mem`. A 3 GiB
guest needs ~2.70 GiB host commit with a 2757M guest + 8M JIT. On this
Windows host a run immediately after a previous one can still fail with
`Could not allocate ...` / `cannot set up guest memory 'virt.flash0'`;
wait 15-20 s and retry. That is host commit/pagefile release lag, not a
kernel verdict.

**QEMU results (0168, no panic in all runs):**

| run | CPUs | time | ADT seed | kmem `free0` / `free` |
| --- | --- | --- | --- | --- |
| 1-core | 1 | 3 s | original | `b85dfc000` / `302364000` |
| 2-core | 2 | 8 s | original | `b69dfc000` / `2e6364000` |
| 2-core | 2 | 3 s | fresh seed1 (3G) | `b5bdfc000` / `2d8364000` |
| 2-core | 2 | 3 s | fresh seed2 (2757M) | `b6bdfc000` / `2e8364000` |
| 4-core | 4 | 5 s | fresh seed3 (2757M) | `b69dfc000` / `2e6364000` |
| 2-core final audit | 2 | 3 s | original (2757M) | `b55dfc000` / `2d2364000` |

`kmem claims=883a98000` and `placed=free0` in every run; the `free0`
variation is the random ADT seed, not a leak. 1/2/4 cores all published
(`cpuN published (N/N)`), `max_cpus` followed the payload, and no
`write_pte_fast`, waitq or turnstile message appeared. The 4-core QEMU
pass does **not** reproduce probe70's hardware waitq/turnstile corruption;
timing and interrupt load differ, so the 4-core hardware retry stays
deferred.

**Runner output.** `paniclog.bin` is the 1 MiB embedded buffer at
`0xE8F00000`; on a clean boot it is all zero (normal `kprintf` goes to the
4 MiB `sweet_log_ring`, not `debug_putc`). `paniclog.txt` only carries a
panic (FUNK header) or other debug text. With `--kernel` the runner also
resolves `_sweet_log_ring`/`_sweet_log_total` from the Mach-O, dumps the
ring by physical address, and writes `sweetlog.txt` - that is the full
boot log (`Darwin Kernel`, kmem, CPU publish, SweetFB). Short dumps are
rejected; a missing `Darwin Kernel` banner is flagged. A short
framebuffer dump is `dump_failed` (exit 1), not a blank screen.

**Two 2-core payloads were prepared offline, for different boot cores:**

* `work/a10-2core-0168.bin` - device ADT `work/a10-fullram-4cpu.adt`
  (ADT size 0x32b4), A10 MPIDRs `0x100,0x0,0x1,0x101`; `cpus=2`,
  `sweet_mem4g=1`. Header verified.
* `work/qemu-a10-2core-0168.bin` - QEMU ADT
  `work/qemu-a10-fullram-2cpu.adt` (ADT size 0x200c), QEMU MPIDRs `0x0,0x1`
  and 62.5 MHz timebase; `cpus=2`, `sweet_mem4g=1`. Header verified.

QEMU must use the second payload: QEMU's boot vCPU is MPIDR 0x0, not the
A10 boot core 0x100. Fresh seeds are generated with `os.urandom(64)` by
`mkadt-a10.py`; do not reuse a seed across a boot comparison.

**Full-RAM build guard.** `tools/check_adt.py` rejects any ADT whose
`dram-base`/`dram-size` are not 0x80000000/0x68F00000, whose first CPUs
are not the legal 2/4-core order, or whose panic/FB windows moved.
`tools/build_a10_xnu.ps1` now defaults to `work/a10-fullram-4cpu.adt`,
requires `sweet_mem4g=1`, allows only `cpus=1,2,4`, and has `-CheckOnly`.
The old `dist/a10.adt` (0xC4000000/0x24F00000) is rejected; this is the
probe95 mistake.

**QEMU ADT generation:** `tools/mkadt-a10.py ... --qemu --qemu-cpus N`
emits MPIDRs 0..N-1 for QEMU virt and keeps the 62.5 MHz timebase. The
device path is unchanged.

Still pending: 2-core hardware boot with `work/a10-2core-0168.bin`
(before any 4-core attempt), longer QEMU runs across fresh seeds, the
deferred 4-core hardware retry, and the HSI2C touch driver. No Apple
artifacts, private dumps, serials/MAC/IMEI or stock images are committed.

### >>> UPDATE 2026-11-27: 0168 commpage text alignment (write_pte_fast mixed-page panic) <<<

**QEMU caught a real boot panic on the full-RAM 0166 kernel.** On a short
(4 s) `tools/qemu-a10.py` run the kernel panicked:

```
write_pte_fast: PTE write is unaligned, ptep=0xfffffff0317c7f10, pte=0x420000082fc0ec3 @pmap.c:623
```

Backtrace (resolved against `kernel.development.sweet`):
`panic <- write_pte_fast (inlined in pmap_enter_pte) <- pmap_enter_pte <-
pmap_enter_options_internal+0xb48 <- pmap_enter_options_addr <-
pmap_create_commpages+0x1e4 <- commpage_populate <- vm_commpage_init`.

Root cause. Our build has `__ARM_16K_PG__` **not** defined, so
`ARM_PGSHIFT=12` (4 KiB hardware page tables) while `PAGE_SHIFT=14`
(`memSize > 1 GiB`, `osfmk/arm/arm_init.c`) → **PAGE_RATIO=4 mixed mode**.
A 16 KiB VM page occupies **four** consecutive leaf PTEs. `write_pte_fast()`
requires the 4-PTE group to be 32-byte aligned (`ptep & 0x1f == 0`), i.e. the
leaf index must be a multiple of `PAGE_RATIO`. `pmap_create_commpages()`
(`CONFIG_ARM_PFZ`) slides the commpage *text* page at a **random 4 KiB slot**:
`text_leaf_index = random() % num_ptes; commpage_text_va |= text_leaf_index <<
pt_attr_leaf_shift(pt_attr);`. With probability 3/4 the random index is not a
multiple of 4, `pmap_enter_addr()` maps a VM page at a 4 KiB-aligned-but-not-
16 KiB-aligned VA, and `write_pte_fast()` panics. The earlier 30 s QEMU run
did not panic only because `random()` happened to pick an aligned slot; the
4 s run picked index `0x1e2` (mod 4 = 2).

**0168 (`xnu/patches/0168-a10-commpage-text-align.patch`, `osfmk/arm/pmap/pmap.c`)
fixes three potential panic/critical-failure causes:**

1. **Unaligned commpage text VA panic.** Choose a random *VM-page-aligned*
   leaf slot: `ptes_per_page = PAGE_SIZE >> pt_attr_leaf_shift(pt_attr)`
   (4 in mixed mode, 1 on a 4 KiB kernel); `num_slots = num_ptes /
   ptes_per_page`; `text_leaf_index = slot * ptes_per_page`. Skip the two
   occupied slots (`_COMM_PAGE64_BASE_ADDRESS`, `_COMM_PAGE64_RO_ADDRESS`).
   Then `assert(ptes_per_page > 0 && num_ptes % ptes_per_page == 0 &&
   num_slots > 0)` and `panic()` if no free VM-page-aligned slot or
   `commpage_text_va & (PAGE_SIZE-1)`. `pmap_enter_addr` is called only with
   a 16 KiB-aligned VA, so `write_pte_fast()` can't panic.
2. **Unbounded random retry boot hang.** The original `do { ... } while
   (collide);` can spin forever if `random()` keeps returning a colliding
   index. Replace with a bounded scan of `num_slots` slots starting at a
   random slot; `panic()` if none free.
3. **Unchecked commpage page allocation.** The non-`XNU_MONITOR` path did
   `(void) pmap_pages_alloc_zeroed(...)` and ignored the `kern_return_t`,
   leaving `data_pa`/`ro_data_pa`/`text_pa` = 0 on `KERN_RESOURCE_SHORTAGE`.
   `pmap_enter_addr(..., pa=0, ...)` would map PA 0 (`pa_valid(0)=false`),
   `pmap_update_tt3e()` would read `tte_to_pa(ARM_TTE_EMPTY)=0`, and
   `commpage_populate()` would write via `phystokv(0)` → panic/corruption.
   Now `panic()` if `pmap_pages_alloc_zeroed != KERN_SUCCESS` or the
   returned PA is 0. Also replace `assert(kr == KERN_SUCCESS)` for the
   commpage `pmap_enter_addr` calls with `if (kr != KERN_SUCCESS)
   panic(...)`, so a failed `pmap_expand`/allocation can't be silently
   compiled out and can't reach `pmap_update_tt3e()` with no PTE.

Patch applies after 0167; `git apply --check` verified. No A10 hardware
change, no Apple artifacts, no private data. Hardware test still pending
phone access; QEMU re-validation is the next offline step.

### >>> UPDATE 2026-11-27: audit 0165/0166, 0167 hardening; probe95 was mis-built <<<

**probe95 is not a valid 0166 test, and it could not boot.** The embedded
payload of `dist/boot-a10-probe95.img` (sha `B9C19FA8...`) has
`phys_base 0xC4000000`, `mem_size 0x24F00000` (591 MiB) and no
`sweet_mem4g=1`: it was built with `dist/a10.adt` instead of
`work/a10-fullram-4cpu.adt`. The old window alone would not matter, but 0166
registers the `zones` claim as `ZONE_MAP_VA_SIZE` = 8 GiB regardless of
`memSize`, and the compressor as 16 × `max_mem` (≈9.2 GiB for 591 MiB).
Those two claims alone need ≈17.2 GiB against a ≈0.58 GiB hole, so the
unsigned underflow in `kmem_add_extra_claims()` and an early panic were
inevitable. The user reports the phone did not reach the system after this
flash, which matches. The next image must pass
`-Adt work/a10-fullram-4cpu.adt` and keep `sweet_mem4g=1`;
`tools/build_a10_xnu.ps1` now needs a guard for this.

**0167 hardening (five audit findings).** (1) `kmem_add_extra_claims()` panics
with `KMEMOVER claims=... hole=... short=...` before subtracting
`total_claims` from the largest hole, instead of wrapping to a garbage
`ptr_range_size`. (2) `zone_set_map_sizes()` clamps `zsize` to
`MIN(ZONE_MAP_MAX, ZONE_MAP_VA_SIZE)` even when the `zsize` boot-arg is
present. (3) `vm_map_sizes(NULL, ...)` now tolerates each of its three output
pointers being NULL. (4) a restricted first claim retries
`vm_map_locate_space()` at the restriction instead of calling
`kmem_readjust_ranges(0)` and tripping its assert; a real failure now panics
with the claim name and both addresses. (5) a zero `zone_map_range.min_address`
(overflow in `zone_restricted_va_max() - vm_submap_size`) panics instead of
letting `zone_init()` suballocate at address 0.

**QEMU.** QEMU 11.1.0 is installed; the A10 harness (`tools/qemu-a10.py`) is
being adapted from the a5xelte runner: GICv2, cortex-a53, framebuffer
`0xEC000000` 720x1600 stride 2880, 16K pages, and a `SWHOLES1` hole list in
the boot_args page. `mkadt-a10.py --qemu` still emits the 26 MHz timebase and
must become 62.5 MHz for virt.

Next: build 0167 in CI, run the QEMU harness against 0166/0167, add the
ADT/cmdline guard to the image builder, then flash a 2-core full-RAM probe.

### >>> UPDATE 2026-11-25: probe94 kmem accounting; 0166 zones VA 8G <<<

**probe94 (0165, 4 cores).** The largest-hole anchor works and the whole
`kmem_range_init` log is now readable, but `compressor` fails:
`kmem claim compressor sz=65fa9c000 st=fffffff68ddf4000`, `kr=3`,
`KMEMFAIL compressor ... min=ffffffe000000000 max=fffffffbffffffff`.
Visible claims before the failure: `gIOKitPageableFixed3` `0x6000000` at
`fffffff082000000`, `zones` `0x600000000`, `zone_meta` `0x1ccc000`,
`bufferhdr` `0x128000`, `ipc_kernel_map` `0x4000000`, then `compressor`
`0x65fa9c000`. They sum to `0xC6B890000` (49.68 GiB) against the
`0xb7ddfc000` (45.97 GiB) largest hole, so placement is ~3.7 GiB short.
`n=15` at the `kmem_add_extra_claims` print is 13 registered claims plus the
two `kmem_ptr_range*` claims; the remaining registered claims (the other
`gIOKitPageableFixed0-2`, `io_submap`, `ipc_kernel_copy_map`, `mb`,
`bsd_pageable`) were shuffled behind `compressor` and never printed. The
`free=ffffffffef936400` on that line is not trustworthy: `ptr`, `spray`,
`data` and `meta` reconstruct to a 120 TiB value, so the division input is
already corrupt (stack-slot/varargs issue), while the claim starts and sizes
are internally consistent. Image `dist/boot-a10-probe94.img` SHA256
`D33C996BD4C5C383DD8C428CDC819615E77F2035748E3CB06C088319C9A5CBD3`,
payload `70C326295F2004E4B95FC87AAEDDB9619A09B1BA9A5FBD36163CA044EF2C8CC4`,
zip `C532042D9E74495A0BF4DB3BE1DFF644042DB9512F7C0D442D532113DB4E9005`;
kernel CI `45192307556`, kernel SHA256
`5842FB032FDB1BAD33CF3AA2D7A56E050AA0DBFBE4D2D8C054ED886C21032E4F`.

**0166 (fit the zones claim into the A10 hole).** `ZONE_MAP_VA_SIZE` drops
from 24 GiB to 8 GiB under `SWEET_4K_USERVA` (the `ZONE_MAP_MAX` value is
unchanged, and the zone map's actual `zsize` is only `sane_size/2` =
0.78 GiB). That removes ~16 GiB from the `zones` claim and a proportional
amount from `zone_meta`, leaving roughly 12 GiB of slack for the 25.49 GiB
compressor claim. The diagnostics are also split so each `printf` prints at
most three values, and now include: `vm_map_sizes` total vs largest free,
`gVirtBase`/`virtual_space_start`, all four `pmap_virtual_region` ranges,
every `holes_list` entry, the running placed-claim sum, and the compressor
internals (`c_seg_bufsize`, `c_seg_allocsize`, `c_segments_limit`,
`compressor_pool_size/max_size`, `max_mem`, `c_segments_arr_size`,
`c_buffers_size`, `compressor_size`, `vm_swap_get_max_configured_space()`,
`vm_compression_limit`). Patch `xnu/patches/0166-a10-kmem-zone-va-fit.patch`
(three files); workflow markers updated.

**The live kernel is running 16 KB pages.** `arm_init.c` selects
`PAGE_SHIFT_CONST = PAGE_MAX_SHIFT` (14) whenever `args->memSize > 1 GiB`;
with the 0162 full-RAM ADT (`dram-size 0x68F00000`) that condition is now
true. The probe94 compressor size confirms it exactly: `c_seg_bufsize` 64 KiB,
`c_seg_allocsize` 0x14000, `max_mem` = 0x65F7FC00 (0x68F00000 minus 47.5 MiB
of holes), `compressor_pool_size` = 16x `max_mem` = 0x65F7FC000,
`c_segments_limit` = 334131, and 334131*0x14000 + round16K(8*334131) + 0x10000
= `0x65FA9C000`, the value on screen. The `0x1CCC000` `zone_meta` claim also
matches 16 KB pages (zone map `zsize` is 3/8 of `sane_size` = 599 MiB).
So the "4 KB-page kernel" note from probe84 applies to the pre-0162 images
(`memSize` then was <= 1 GiB); the current probes have 16 KB kernel pages and
4 KB user VA (`SWEET_4K_USERVA`). This matters for every driver that uses
`PAGE_SIZE`. The compressor claim was left as is until probe95 prints the
same internals from the new kernel.

**Next:** commit/push 0166, run kernel CI, build probe95 with
`tools/build_probe_smp.ps1`, force-reboot the phone to TWRP (probe94 is in
`MACH Reboot`), flash with `tools/flash_probe.ps1`, and read the new `kmem`
lines. If placement still fails, use the printed `free0`/`claims`/`placed`
and compressor numbers to trim the compressor claim or adjust
`ZONE_MAP_VA_SIZE` again.

**probe95 built (0166 kernel).** CI run `45636063474` (run 105) succeeded in
~7 minutes with all 0166 markers verified; kernel SHA256
`776CC3DFFE489A601F66701F626C4016F463BE971662A71843AC6C8135618A56`
(16,740,400 bytes). Image `dist/boot-a10-probe95.img` SHA256
`6BA44A84710F16326B40ADEF3AD1E9FB44383D31879CF4B4777B9889FC0F31FC`,
payload `B9C19FA82E83713D811CCD73B78BD3E5C68C01878BD5C5D3D894ED7C9347C9DB`,
zip `92FE7004B97224DBD91970EBFEEEB0B65320DB7F48DBE3DF23398F4FFEE18D3A`.
The cmdline/ADT are identical to probe94 (`cpus=4`, full-RAM ADT). Awaiting a
manual force-reboot into TWRP and the flash.

### >>> UPDATE 2026-11-21: 0163 boots past the fb fault; 0164 kmem diagnostics <<<

**probe91 (0163 kernel, full-RAM ADT, 4 cores, `sweet_mem4g=1`).** The
splash-framebuffer mapping fix works: the screen gets past the early
translation fault and shows a kernel panic from `arm_vm_init` /
`kmem_range_init`, so `sweet_mem4g_init` accepted the 16K-rounded hole layout
and the physmap came up. The persistent log was not updated (the ring still
had probe88's `SWEETLOG total=8930 seq=7`), i.e. probe91 died before the log
writer. Image `dist/boot-a10-probe91.img` SHA256
`D5EB3D792898CF9569CD76E8C8575DC6FD7FB914EEEF824BCA8BC42152A5FD92`;
the embedded payload was verified byte-identical to a deterministic rebuild
from the CI kernel plus `work/a10-fullram-4cpu.adt`.

**probe92 (`debug=0xd` = DB_HALT).** Same image with `debug=0xd` in the
payload cmdline only, so the panic stays on screen:
`panic(cpu 0 caller 0xfffffff007aa4678): kmem_range_unit:
vm_map_locate_space failing for claim kmem_ptr_range_meta @vm_kern.c:3645`.
Root cause: this arm64 build has no KTRR/CTRR, so
`ZSECURITY_CONFIG_KERNEL_PTR_SPLIT` is off and `kmem_ptr_ranges = 1`. The
claims (`data`, `ptr`, `sprayqtn`, `meta`) add up to exactly the largest free
block and are placed sequentially from `kmem_fuzz_start()`, so the small
`kmem_ptr_range_meta` claim is the one that no longer fits. The V=P physmap
at `virtBase = 0xfffffff006000000` splits `kernel_map` into a ~64 GB lower and
a ~46 GB upper block; the allocator picks the largest block and the claims
consume all of it. Image `dist/boot-a10-probe92.img` SHA256
`951C88A84C3078E6442C2EF0C4A69AAE0DA63F1043E12E6EF7C0CEF01895310B`.

**0164 (kmem diagnostics + fallback).** `kmem_range_init` now dumps `free`,
`totalclaims`, `sane`, `ranges`, `claimcount`, `ptr`, `spray`, `data`,
`meta`, `mapmin`, `mapmax`, `fuzzstart` and per-claim `size`/`start`/`end`
through `sweet_early_hex()` (the early console is still alive during
`kmem_range_init`), and retries a failed `vm_map_locate_space` once from
`kernel_map->min_offset` before panicking. The workflow verifies the new
`kmem totalclaims` and `kmem retry at` markers.

### >>> UPDATE 2026-11-20: 0161 SMP step markers, 0162 full RAM with holes <<<

**0161 (SMP step markers).** `sweet_emmc_step(tag)` = `printf("SWEET STEP: %s\n")`
+ immediate eMMC flush, inserted through `processor_startup`, `cpu_start` and
`SweetCPU::startCPU`, so the persistent log shows the exact step where the
secondary CPU bring-up stops (probe87 stopped before `post-cpu-on`, i.e. inside
`cpu_on`, with no SMC return). Kernel CI `44727848443` succeeded; the artifact
`kernel.development.sweet` (SHA256 `a71d7133cfcb779a5d2649fc79df24a4cafc8e2b3cf5ac27beaa85699bdf8cf6`)
contains all markers (`SWEET STEP: %s`, `ps: cpu_start`, `cs: pe_start`,
`startCPU: pre-smc`, `post-smc`).

**0162 (full RAM, holes kept out of the VM).** The shim now hands XNU all of
DRAM from `0x80000000` and leaves the ranges it must not touch in the
boot_args page, 8 KiB in, magic `SWHOLES1`: the live SBOOT tree (from x0),
Samsung's secure logs `0x91200000-0x91700000`, TIMA `0xB8000000+0x200000`,
the bank gap `0xBD800000-0xC0000000` and bank 1's seclog
`0xC0000000+0x80000`. `arm_vm_init.c` drops them from `mem_actual`/`max_mem`/
`sane_size`, `pa_valid()` reports them as I/O, `pmap_steal_memory()` skips
them (`pmap_next_page_hi`) and `pmap_startup()` keeps their `vm_pages[]` slots
marked `vmp_error` and never frees them; the physmap is mapped around them.
`tools/mkadt-a10.py` now emits `dram-base 0x80000000`, `dram-size
0x68F00000`; the panic log stays at `0xE8F00000`, just below wifibt.
Adapted from Open Mapple's `mp_mem4g` (see NOTICE).

**probe88 (0161, 4 mixed cores, `wqchk=1`, TRACE=2).** The step markers work:
`SWEET CPU: processor_start cpu=1 mpidr=0x0 from cpu=0`, `pre-cpu-on`, then
`SWEET STEP: ps: locked` and a panic:
`Console I/O from interrupt-disabled context @serial_console.c:168`. This is
the marker itself, not SMP: `processor_startup` runs with interrupts disabled
and XNU's DEVELOPMENT build panics on `printf` from that context. XNU already
has the tunable `nointr_consio` (`allow_printf_from_interrupts_disabled_context`),
so `nointr_consio=1` fixes it with no kernel rebuild.

**probe89 (0162 + full-RAM ADT, `sweet_mem4g=1 nointr_consio=1`, 4 cores).**
The shim rejected the image before XNU: `LOADER ramdisk overlaps kernel
memory`. Root cause: SBOOT loads the boot image at `0x80000000` (not
`0x9BBF0000`), so the embedded payload sat at `0x8001E020` and ran into the
kernel copy destination, whose first segment is at `0x81004000`. The old
`[phys_base, top)` test was right about the destination, but the payload
source was inside it.

**probe90 (shim fix).** `find_payload` now computes the bytes the payload
actually needs (segment data + ADT, rounded to 8), copies them to scratch DRAM
at `0xE0000000` (below the `0xE8F00000` panic log), and re-points
`p`/`rd_start`/`rd_end` at the copy. The overlap checks are per destination
(each segment, the ADT, the boot_args page) and also verify that this shim's
own code range `[_head, _end)` does not overlap the copy; `_head`/`_end` are
resolved PC-relatively (`adr`), so SBOOT's load base does not matter. The
scratch is checked against the live DTB and against the source. Image
`dist/boot-a10-probe90.img` SHA256
`B9AF8DC42D23F8C15E1561004B377C2F39528C14259BA401915900D9B812CF33`,
flashed (boot partition SHA256 verified).

**probe90 did not boot past the shim.** The pulled "probe90 log" was
byte-identical to probe88's (`SWEETLOG` header `total=8930 seq=7`), i.e. a
stale ring: probe90 never reached the persistent log writer. The screen stayed
on the shim's last line, `XNU jumping (fbcon clears screen)`, and no
`SWEET EARLY` marker appeared, so XNU died before or at the first
`sweet_early_mark()` in `arm_init`.

**0163 (root cause of the full-RAM early hang).** The SWEET splash-framebuffer
mapping in `start.s` wrote its block entries at
`bootstrap_pagetables + 2*PGBYTES`, i.e. the first V=P L2 page, and assumed
the fb at `0xEC000000` lived there. That was true with `phys_base=0xC4000000`
(the V=P mapping starts at L1 index 3, and so does the fb). With
`phys_base=0x80000000` the V=P mapping starts at L1 index 2 and the fb is in
the *second* L2 page (L1 index 3), so the entries were written at
`0xAC000000` and `0xEC000000` stayed unmapped; the first early-console write
took a translation fault. 0163 resolves the L2 table through the V=P L1
entry (`ldr` the descriptor for the fb's L1 index, mask
`ARM_TTE_TABLE_MASK`) instead of a fixed page offset, and adds
`sweet_early_hex()` plus boot_args/hole-magic dumps at `arm_init` entry so the
next probe prints `memSize`, `memActual`, `physBase`, `virtBase`,
`topKernel` and the `SWHOLES1` magic on screen before the log exists.


### >>> UPDATE 2026-11-18 (2): probe85 - Mesa works, backboardd crash was IOSurface wrap; 0046 fix <<<

**probe85 = f2bbdd4 kernel (PAGE_SIZE BO alignment) + the same ramdisk dylib.** iOS boots and
**Mesa runs on the Mali inside backboardd**:
```
SWEETGL: sweetgl: selftest fbo 8cd5 linked 1 err 0 px(32,32) ff0000ff px(224,224) 0000ffff
         context 27.7 ms draw+readback 16.66 ms -> MESA GLES ON THE MALI WORKS
SWEETGL: sweetgl: second frame clear+draw+finish 0.47 ms
SWEETGL: sweetgl: EAGLContext 0x101849f60 API 3 on Mesa (GLI 0x1023bf600)
SWEETGL: sweetgl: job queue on, submits do not wait for the GPU
```
No more `CREATE_BO ... failed`; `SWEET MALI: queue ... 3 fragment, 0 failed ... 0 faults`.

**But backboardd crash-loops** (sig 11, far 0x30, same pc/lr/bt every time, "Too many corpses"):
`CRASH backboardd pc 0x1f5e19e70 lr 0x1c7c9bffc ... bt 0x1ac64f65c ...`. Log right before:
`SWEET SURF: backboardd create id 2 1125x2436 fmt 0x42475241 bpe 4 bpr 4608 planes 0 size 11227136`
then `sel 9`, `sel 27`, `sel 5`, `sel 6`.

**Root cause (from the .ips, not a guess).** `work/bb-00028.ips` (pulled with the new
`tools/hfs_get_live.py`) symbolises the faulting thread `com.apple.coreanimation.display.primary`:
```
_platform_memmove
IOSurfaceClientGetBulkAttachments
CA::Render::iosurface_get_edr_factor(__IOSurface*)
CA::WindowServer::IOSurface::wrap_buffer(...)
CA::OGL::GLESContext::retain_image(...)
```
Selector 6 = `WrapClientImage` (7 = `WrapClientMemory`). Our 0046 `default:` answered
`kIOReturnSuccess` with zeroed outputs, so IOSurface.framework built an IOSurfaceClient with NULL
pointers and `GetBulkAttachments` memmoved from NULL+0x30. Same failure and same fix as a5xelte
patch `0244-iosurface-wrap-refuse-drop-trunc.patch`: refuse those two selectors with
`kIOReturnUnsupported` so CA takes its copying path. Fix committed as `4d82fb3` (0046, +12 lines,
hunk `+1,884`); kernel CI run **44369784317**.

**Next:** download `xnu-kernel-only` from 44369784317, build probe86 (`-Version 86 -Cpus 2 -Kernel
<kernel> -Adt work\a10-a73-first.adt` + the same ExtraArgs as probe85), flash, boot. Success =
no `CRASH backboardd`, `sweetgl: texImageIOSurface ...` copy path, CA flushes and a visibly faster
UI. If it still crashes, the next .ips tells the next NULL.

### >>> UPDATE 2026-11-18: sweetgl loaded into backboardd; 32 MiB BO failed (16K alignment on 4K pages); fix in 0158 <<<

**CI fixed twice.** `sweetgl` host tools need `spirv-llvm-translator` and
`spirv-tools` (Mesa 26.2.4 `mesa_clc` requires `LLVMSPIRVLib`); the workflow
now installs them and defaults to `macos-15-intel` (the arm64 `macos-15` job
`44137863044` sat queued 15 min and was cancelled with `runner_id 0`). Commit
`8acd49b`. A link error (`_sweetgl_draw_ring_dump`) was fixed by recording the
last 32 draws in `eagl.c` and defining `sweetgl_draw_ring_dump()` (commit
`9aa7896`). **Run `44357112446` succeeded**: artifact `a10-sweetgl`,
`sweetgl.dylib` 67,108,864 bytes, SHA256
`E8FDD409E716925D4F31ECC621016287F19F8B8345A617AA7DC6ADA4A26BA215`
(`sweetgl-unpadded.dylib` 20,432,672 bytes, arm64 MH_DYLIB, cputype
`0x0100000c`).

**Install tool fix:** toybox `dd` with `seek` and `conv=fsync` fails
`ftruncate: Invalid argument` on a block device *before writing* (the first
attempt left the ramdisk unchanged; verified by read-back). Use
`conv=notrunc,fsync`. With that, the padded dylib was written at raw offset
9,644,740,608 and the read-back SHA256 matched.

**probe84 booted iOS with the library inside backboardd** (kernel from
`43966120194`, boot args unchanged, `sweetenv=backboardd:...`):
- `A10 ENV: backboardd += DYLD_INSERT_LIBRARIES=/usr/standalone/update/ramdisk/arm64SURamDisk.dmg`
- `SWEET AMFI: dyld policy asked, answering 0x7b`
- `SWEETGL: sweetgl: SweetMali open, GPU product 0x60a0`
- `SWEETGL: sweetgl: EAGL shim installed`
- then, for every context attempt:
  `sweetgl: CREATE_BO 33554432 bytes flags 0x3 failed: 0xe00002bd`
  (`kIOReturnNoMemory`) x2, `sweetgl: panfrost screen creation failed`,
  `sweetgl: EAGLContext API 3: no Mesa context, Apple's EAGL instead`.
  So CA stayed on Apple's EAGL; the UI is exactly as slow as before.

**Root cause (observation + code):** `SweetMali.cpp bo_new()` asked
`IOBufferMemoryDescriptor::inTaskWithOptions(kernel_task, ..., size, 16384)`.
The A10 kernel is a **4 KB-page** kernel (`__ARM_16K_PG__` off), and XNU treats
`alignment > page_size` as `kIOMemoryPhysicallyContiguous`
(`IOBufferMemoryDescriptor.cpp`: `if (alignment > page_size) options |=
kIOMemoryPhysicallyContiguous`), so every BO went through `kmem_alloc_contig`.
A 32 MiB contiguous chunk (the panfrost tiler heap) fails on a 2 GB phone.
Fix (commit `f2bbdd4`, patch `0158`): pass `PAGE_SIZE` instead of `16384`
(4 KB <= page_size -> ordinary kalloc, no contig; `gpu_map` already uses 4 KB
PTEs). Kernel CI run `44361291772` was started 2026-11-18T17:40:36Z.

**Next:** when `44361291772` finishes, download `xnu-kernel-only`, build probe85
with `tools/build_probe_smp.ps1 -Version 85 -Cpus 2 -Kernel <kernel> -Adt
work\a10-a73-first.adt -ExtraArgs "sweetmali=1 a10audio=1 a10audio_diag=1
a10prof=15 a10prof_at=150 wqchk=0
sweetenv=backboardd:DYLD_INSERT_LIBRARIES=/usr/standalone/update/ramdisk/arm64SURamDisk.dmg,SWEETGL_TEST=1"`,
flash it (the dylib is already in the ramdisk) and pull
`dist/logs/probe85`. Success markers: `sweetgl: screen Mali-G71 (Panfrost)
(Mesa)`, `MESA GLES ON THE MALI WORKS`, `EAGLContext API 3 ... on Mesa`, CA
flush rate. Failure signature to watch: another `CREATE_BO ... failed` (then
the size/flags tell which allocation).

### >>> UPDATE 2026-11-17: sweetgl CI, in-place GPU delivery armed, ramdisk backup <<<

**sweetgl (Mesa panfrost GLES for the Mali-G71) is committed** as `bfd25e0`
(`sweetgl: Mesa panfrost GLES for the Mali-G71 (EAGL shim, DRM emulation, CI)`,
pushed to `a10/main`). Tree: `ref/ios-sweet/sweetgl/` (already-adapted sailfish
EAGL/GLES frontend, `sweet_drm_pan.c` DRM emulation over SweetMali, six-patch
idempotent `mesa-fixup.py`, `build.sh`) and
`.github/workflows/sweetgl.yml`. CI run **44137863044** (`a10-sweetgl`) was
created 2026-11-17T17:31:09Z and was still **queued** at 17:43Z. Artifact name
`a10-sweetgl` (`out/sweetgl.dylib`, padded to 64 MiB, and `-unpadded`).

**Delivery target (live TWRP catalog, read 2026-11-17).**
`/iOSRoot/usr/standalone/update/ramdisk/arm64SURamDisk.dmg`: size
**113,246,235** bytes, one extent **start_block 2,354,673 count 27,649** ->
raw userdata offset **9,644,740,608**; first bytes
`30 84 06 c0 00 15 16 04 49 4d 34 50` (DER SEQUENCE, `IM4P` at offset **8**,
not 6). `/dev/block/by-name/userdata` -> `/dev/block/mmcblk0p32`, TWRP `/tmp`
tmpfs 876 MB free.

**Rollback backup made before any write:** `work/a10-ramdisk-orig-64m.bin`,
exactly **67,108,864** bytes, SHA256
**428E0DBB48C73E9F7CAFBB2736D5E8108D0A3FAFEB0AA6B6E8A44C615B1A43AB** (note:
`adb exec-out dd` on TWRP appends the dd stats line to stdout; the file was
truncated to 64 MiB after capture). Restore with
`python tools/a10_install_sweetgl.py --restore work/a10-ramdisk-orig-64m.bin`
(phone in TWRP).

**`tools/a10_install_sweetgl.py`** now supports `--dylib` (install) and
`--restore` (rollback), `--dry-run`, `--flash`. It derives the write offset
from the live HFSX catalog, accepts `IM4P` anywhere in the first 16 bytes,
checks the dylib starts with a Mach-O header, writes with
`dd ... bs=4096 seek=<start> conv=fsync`, and verifies the read-back SHA256.
`--restore ... --dry-run` already succeeds against the phone.

**probe84** is built: `dist/boot-a10-probe84.img`, 16,848,896 bytes, SHA256
`2129A0F50F9A7FBA72D6047042C8DCF3DC4BB839D3F769246FF2CF17EA2CD6E3`; boot args
(555 bytes, under the 1024-byte `CommandLine`) include
`sweetmali=1 a10prof=15 ... sweetenv=backboardd:DYLD_INSERT_LIBRARIES=/usr/standalone/update/ramdisk/arm64SURamDisk.dmg,SWEETGL_TEST=1`
and the probe83 kernel (SHA256 `500EC2CF...`). Do not flash it before the
dylib is written: dyld aborts backboardd if the insert library is missing.

Next: when CI 44137863044 finishes, download `a10-sweetgl`, run
`python tools/a10_install_sweetgl.py --dylib <dir>/sweetgl.dylib --dry-run`,
then without `--dry-run`, flash probe84, boot iOS and pull
`dist/logs/probe84` for `A10 ENV: ... DYLD_INSERT_LIBRARIES`,
`sweetgl: screen Mali-G71 (Panfrost)`, `MESA GLES ON THE MALI WORKS`,
`EAGLContext ... on Mesa` and the CA flush rate.

### >>> UPDATE 2026-11-16: probe79 GPU shapes all 0x58, slot sticks; probe80 resets per shape; CPU/fb timing <<<

**probe79 (0149/0150, kernel CI `43890132893`, SHA256 A4CB95F5...).** iOS boots and
runs; the user still sees ~1-2 fps and could not reach the home screen. GPU:
`GPU_ID=60a00002`, identity WRITE_VALUE job ran, then **all four table shapes
(legacy 0x2c5, 48-bit, 48-bit uncached, 35-bit) reported the identical
`slot=0x58 job_status=0x00010258`, `fault_ptr=0x100000`, `mmu_irq=0`, `as_fault=0`.**
A faulted Bifrost slot stays at 0x58 until the GPU is reset, so only the first
shape really ran; the rest wrote into a dead slot. That is the probe80 premise.

**probe80 (0151).** `a10_gpu_reset()` now also issues `GPU_CMD_CLEAN_INV_CACHES`
(8) and waits for `IRQ_CLEAN_CACHES_DONE` (1<<17); `a10_gpu_as0_mem()` does
`AS_COMMAND_FLUSH_MEM` (5) before the new TRANSTAB and writes MEMATTR_HI=0;
`a10_gpu_write_value()` bzeroes the whole job page; new
`a10_gpu_ensure_cores()`/`a10_gpu_recover()` (reset + core power-on),
`a10_gpu_control()` (reset + identity job) and `a10_gpu_try_shape()`. Four shapes,
each after a reset and followed by an identity control:
A kbase AArch64 (TRANSTAB=top, TRANSCFG=6|(2<<24), MEMATTR=0x8d888f88,
tables 0x403, leaf 0x743); B legacy herolte (TRANSTAB|7, TRANSCFG 0,
MEMATTR 0x008d8888, tables 3, leaf 0x2c1); C legacy Panfrost (same, leaf 0x2c5);
D A21s 3-level (TRANSTAB=top, TRANSCFG 0x420001c6, MEMATTR 0x88888888, leaf 0x743).

**CPU clocks (probe79, boot thread on the A53 boot core).**
`cpucl0 A73 pll_con0=a09c0310 m=156 p=3 s=0 -> 1352 MHz, switch div=00000001`;
`cpucl1/cpucl2 A53 pll_con0=a0750310 m=117 p=3 s=0 -> 1014 MHz, switch div=0`.
The CMU_TOP switch divider is only in the PLL-change path; the running CPU clock
is `MUX_CLK_CPUCLx_PLL` (CPUCLx+0x1000) -> `DIV_CLK_CPUCLx_CPU` (CPUCLx+0x1810),
and Samsung's DIVRATIO field holds divisor-1. Patch 0152 (with 0153-0155 in
the same push) prints both plus the switch mux (CPUCL0+0x120, CPUCL1/2+0x100)
and the resulting MHz, to settle whether the A73 really runs at 1352 or at
676 MHz.

**probe81 (0153-0155).** 0153 writes the six table shapes into AS0..AS3
(stock kbase AArch64, kbase + PTW_SH_OS, Panfrost A64, Mali LPAE attr0/attr1,
A21s 3-level), resets and runs an identity control after each, and before the
first reset dumps what the loader left in AS0..AS3 and JS0..JS2: if slot 1
was left pointing at an identity AS, that alone explains probe79's identical
0x58 faults at the untranslated 0x100000. 0154 publishes an empty
`IOAcceleratorES` (stops QuartzCore's 300x100 ms poll in every process), drops
the IOKit daemon registry hold (`sweetiokitdhold=1` restores it) and caps the
AKS console log at 48 lines (`sweetakslog=1` logs all). 0155 adds
`osfmk/arm64/a10_prof.c`: `a10prof=SECONDS` samples all CPUs at 1 kHz from
`a10prof_at=SECONDS` and prints per-process ticks and backboardd PCs.

**Frame timing (0150, probe79).** `SWEET FB: 10597 ms: 9 swaps (0/s), 9 presents,
copy avg 4356 us max 6660 us`; later 10.5 s windows show 0-2 swaps. The panel
copy is ~4 ms for 1125x2436, i.e. not the bottleneck: CoreAnimation itself
produces ~1 frame/s through its software renderer. CPU is at stock OPPs, so the
1-2 fps is the missing GPU (CA::OGL::SWContext), not the copy path.


### >>> UPDATE 2026-11-15: probe73 в работе, кодек жив, ABOX требует прошивку до probe <<<

**probe73 снят (TWRP):** `dist/logs/probe73/a10-sweetlog.txt` (541 846 Б,
seq=3804). `2/2 CPUs` (A53 `0x100` + A73 `0x0`), SGI1 verified, паники нет.
`A10 AUDIO`: qch `003f0002`→`003f0003`, gate `00200000`→`00300000`;
SPEEDY `ctrl=00000001 fifo_ctrl=00001111 cmd=00088300 int_en=0007030e
int_status=00000010`; `fifo_status=00000040 pkt_gap=0000000f timeout=0000ffff
ctrl_status=00000202`; batcher `con=00000000 state=00100008 int_en=00000000
fifo=00000000 int_status=00000000`.

**Кодек COD3035X жив.** В TWRP через `/sys/class/codec_speedy/codec_sysfs`
(ACPM, адрес `0x07`) снят полный дамп 256 регистров; ключевые: `0x3D=D7`,
`0x44=FF`, `0x84=BE`, `0x8D..0x8F=C0`, `0x9A=01`, `0xA6=42`, `0xB0=A0`,
`0xBE=60`. Кодек уже инициализирован и питается (LDO36, always-on),
поэтому для XNU достаточно доступа к SPEEDY: для чтения регистров
инициализация кодекa не нужна.

**ABOX:** firmware `calliope_sram.bin`/`calliope_dram.bin` из vendor.img
положены в `/vendor/firmware` в TWRP, но драйвер уже сделал запрос при
probe (1.9 с) и не повторяет его. Попытка `unbind`/`bind` драйвера
`samsung-abox` привела к панике ядра (pstore `dmesg-ramoops-0`, reboot);
`/vendor` в TWRP — tmpfs, после перезагрузки firmware снова нет.
Вывод: в TWRP ABOX не перепроверить; firmware надо грузить в XNU
самостоятельно (recovery трогать нельзя).

**Touch firmware:** в TWRP `sec_ts` загружает `tsp_sec/s6d7at0b01_a10.fw`
(120 144 Б) на 2.26 с, до запуска init; в ramdisk и на разделах system/vendor
файла нет (system/vendor на телефоне пустые, только `lost+found`). Вероятно,
прошивка встроена в ядро TWRP (`CONFIG_EXTRA_FIRMWARE`). Для XNU она не
критична: тач уже работает с прошивкой, залитой загрузчиком/stock.

**probe74 (патч 0140):** в `a10_audio.c` добавлен IP-batcher:
`SEMA_REL=1`, сброс `CON` bit31, `FSM_UNEXPEN=0x37000E` (timeout-биты,
RX/TX-ошибки; `0x7030E` — это `INT_ENABLE`, его в `UNEXPEN` писать нельзя),
`FSM_TXEN=0x11`, `FSM_RXFIFO=0x40`, `FSM_CON=1`; на каждое чтение — опкоды
`0x0C100400`/`0xFFFF3808`, payload
`0x30051`/`0x80000101`/`0xFFFFFFFF`/`0x7030E`/`(addr<<7|1<<19)`/`0x77`/`0`,
START, poll `STATE` bit0, результат в payload slot 5 (`0x1014`). Читаются
все 256 регистров COD3035X (dev `0x03`) и печатаются рядами по 16 для
сравнения с ACPM-дампом. В DT (`speedy@11CE0000`) нет
`samsung,always-interrupt-high`, поэтому `INT_EN=0x7030E` без
TX-almost-empty; узел кодека — `cod3035x@03`, `reg=3`, `vdd-supply`
phandle `0x125` (LDO36).

**probe74 проверен на телефоне (2026-11-15).** CI `43702518840` (4472ef7),
ядро `DCB279A1…`, образ `dist/boot-a10-probe74.img` SHA256
`07073C79…`, прошит в `boot`, iOS загрузилась и работала. Все 256
регистров COD3035X прочитаны через batcher и **побайтово совпали** с
дампом TWRP через ACPM (`dist/logs/probe74/twrp-codec-dump.txt` против
`xnu-codec-dump.txt`): `0x3D=D7`, `0x44=FF`, `0x84=BE`, `0x8D..0x8F=C0`,
`0x9A=01`, `0xA6=42`, `0xB0=A0`, `0xBE=60`. Значит XNU может управлять
кодеком напрямую, ACPM для этого не нужен.

**Баг лога:** заголовок `SWEETLOG` остался на `total=9158, seq=7`, но
сами блоки кольца содержали весь лог сессии (дамп кодека, launchd,
SpringBoard). То есть запись данных в eMMC шла, а обновление заголовка
после 7-го флеша перестало проходить; поток лога при этом не умирал.
При разборе такого лога нельзя доверять `total` из заголовка — читать
блоки кольца целиком. Причина (R1 на первом секторе области лога)
пока не исправлена; на probe74 не влияет.

**SMA1301, не TFA98xx (проверено по live DT и dmesg TWRP).** В реальном
DT A10 (`live_fdt.txt`) спикерный усилитель — `sma1301@1e`
(`siliconmitus,sma1301`) на i2c9 (`0x13860000`), узла `tfa98xx` нет;
TWRP грузит `sma1301 9-001e`, `sma1301-amplifier <-> UAIF3 mapping ok`.
Усилителю не нужен firmware-файл: это обычный I2C+I2S amp. Прежняя
запись про TFA98xx относилась к общему DT a7y18lte/jackpot2lte, не к A10.

**probe75 (патч 0141):** read-only инвентарь ABOX за `a10audio_diag=1`:
PMU CA7 `0x2520/24/28`, `pd-dispaud` `0x4020..3C`, CMU_DISPAUD
`PLL_AUD 0x160`, делители `0x1800/181C..1828`, гейты
`0x200C/2014/2018/201C/2024/2070`, QCH `0x3034/3090/30B0`, ABOX SFR
`0x14A50000` (`id/ver/remap/timer0/ca7pc`), SRAM `0x14B00000`
(IPC/mailbox/bootargs), sysmmu_abox `0x14A30000`, ABOX GIC
`0x14AF1000/2000`. После дампа кодека `SPEEDY_INT_ENABLE` гасится
(`0x7030E` -> 0), чтобы не оставлять pending level.

**probe75 на телефоне (2026-11-15).** Первые две попытки паниковали на
чекпоинте 0138 `sweet_wq_check("post-cpu-on")`:
`Console I/O from interrupt-disabled context @serial_console.c:168`.
Причина — не ADT, а сам чекпоинт: probe73/74 собирались с `wqchk=0`
(патч 0139), а `build_probe_smp.ps1` его по умолчанию не добавляет.
Кроме того, первый образ был собран с дефолтным `a10-8cpu-smp.adt`
(2×A53 `0x100`+`0x101`); правильный ADT — `work/a10-a73-first.adt`
(`0x100` + `0x0`). С `wqchk=0` и A73: **`SWEET CPU: 2/2 CPUs
initialized, SGI1 verified`**, iOS-путь пошёл дальше, дамп кодека
повторился, затем ABOX-дамп:

* `A10 ABOX: pmu ca7 cfg=00000001 sts=10010000 opt=00000000
  magic=00003100` — домен/локальное питание CA7 включены, CA7 в
  STANDBYWFI, но CPU выключен (`opt` bit15 = 0), magic не
  `0xAB0CAB0C`; firmware не загружена.
* Следующее чтение `pd-dispaud` (`0x11c84020 + 0x0c`) дало
  **Kernel data abort**, ESR `0x96000210` (synchronous external abort,
  read), FAR `0xfffffff8aa94402c`. Прямой доступ к `0x11c84020` на A10
  невозможен, хотя syscon в DT заявлен как `0x11c80000`/`0x10000`;
  доменом управляет ACPM/SMC (`cal_id 0xB1380000`,
  `need_smc = 0x148F0000`). Поэтому в **0142** блок `pd-dispaud`
  убран, остальные блоки дампа остаются.

**probe75 v4 (0142, CI `43716346328`, kernel SHA256 `9149D8E5…`).**
Образ `dist/boot-a10-probe75.img` SHA256 `BFF5182A…`, прошит, iOS не
загрузилась. Лог: PMU CA7 тот же (`cfg=1 sts=10010000 opt=0
magic=3100`), CMU_DISPAUD:
`pll_aud=a02d0110/0000f300 audif_div=00000000
uaif_div=00000000/00000000/00000000/00000001`, гейты
`aclk/uaif0/uaif2/uaif3/ca7/mclk = 00200000`. Следующий блок — QCH
`0x12063034` — дал **Kernel data abort**, ESR `0x96000210`, FAR
`0xfffffff077b3a034` (= qch + `0x3034`). В отличие от SPEEDY QCH
`0x304c`, QCH ABOX живёт в выключенном домене ABOX. Поэтому в **0143**
блок QCH убран; SFR/SRAM/sysmmu/GIC остаются и читаются после него.

**probe75 v5 (0143, CI `43718350660`, kernel SHA256 `FCF49083…`).**
Образ `dist/boot-a10-probe75v5.img` SHA256 `64A3548A…`, прошит, iOS не
загрузилась. Лог `dist/logs/probe75v5/`: ABOX SFR читается
(`id=41424f58 ver=01210000 remap=14a00000 ca7pc=b9fef734`), SRAM тоже
(`tx=08031c08 rx=0000000b mailbox=00000221 first=14000001/10073fe0`),
затем **panic на `sysmmu + 0x30` (CAPA)**, FAR `0xfffffff0020d2030`,
ESR `0x96000210`. Значит CAPA/CAPA1 у этого SYSMMU не отображены; в
**0144** они убраны, а чтения ABOX GIC спрятаны за `a10audio_diag=2`.

**probe76 (0144, CI `43728716011`, kernel SHA256 `6957A526…`).**
Образ `dist/boot-a10-probe76.img` SHA256 `1A7A9F6C…`, прошит, iOS не
загрузилась: **panic в `a10_audio_init+0x6f0`**, ESR `0x96000210`,
FAR `0xfffffff2cbb2c080` — это `sysmmu + 0x80`, регистр AW-fault.
ABOX-дамп при этом полностью отработал (CAPA больше не читается):
`sfr id=41424f58 ver=01210000 remap=14a00000 ca7pc=b9ff773c`,
`sram tx=08031c08 rx=0000000b mailbox=00000221 first=14000001/10073fe0`,
`smmu ctrl=00000004 cfg=00020000 status=00000000 pt=00000000
ver=7040000f int=00000000`. Версия `7040000f` — это **SYSMMU v7**
(major = `(ver >> 17) >> 11` = 7): у v7 одна пара fault-регистров
`0x070/0x078` (`REG_FAULT_ADDR`/`REG_FAULT_TRANS_INFO`), а пары
`0x080/0x088` из v5 нет — её чтение и дало abort. В **0145** fault-дамп
сделан версия-зависимым и спрятан за `a10audio_diag=2`; GPU-проба в
probe76 не успела запуститься (поток ждёт 3 с, а panic случился в
rootdev-хуке раньше).

**Наблюдения TWRP:** `pd-dispaud - on` уже на старте; ABOX SFR/SRAM
читаются до включения клоков ABOX; `ABOX_TIMER0_CTRL1 == 0`, поэтому
Linux идёт по пути загрузки firmware и падает на `calliope_sram.bin`
(в TWRP нет `/vendor/firmware`). CA7 при этом остаётся выключенным
(`abox_cpu_enable(0)`/`abox_cpu_power(0)`). CMU_DISPAUD в TWRP:
`audif clock: 24576000`.

**Следующее (GPU):** CI 0145, probe77
(`-Adt work\a10-a73-first.adt -ExtraArgs 'a10gpu=1 a10audio=1
a10audio_diag=1 wqchk=0'`); ждём `A10 GPU: GPU_ID=60a0…`,
`soft reset completed`, `cores powered`, `WRITE_VALUE job … the Mali ran it`.
После этого — HeroGPU ioctl ABI поверх `SweetSurface`, Mesa 25.0.7
Panfrost + EAGL/OSMesa и GL-бэкенд CoreAnimation (как в herolte).

**Следующее (audio):** после GPU — ABOX firmware/CA7, UAIF3 + SMA1301;
`calliope_sram.bin`/`calliope_dram.bin` без SMC пока не проверялись.
Параллельно проверить `sweetlog=0`.


**GPU/Mali — питание и часы (проверено по vendor-исходникам).**
`pd-g3d` **не имеет** `need_smc` в live DT (в отличие от `pd-dispaud`),
поэтому домен включается локально: PMU `0x11C840A0 = 0xF`, ожидание
`(0x11C840A4 & 0xF) == 0xF` (это ровно `g3d_on[]` из
`pmucal_local_exynos7885.h`). Рельса `vdd_g3d` — S2MPU08 BUCK5
(`regulator-always-on`), PMIC не нужен. Гейты: MANUAL `1<<20` = 1,
CG_VAL `1<<21` = **1** пропускает клок (vendor `ra.c`); QCH ENABLE
`1<<0` = 1 обходит request-логику. CMU_TOP CORE_G3D gate `0x2024`,
CMU_G3D PLL `0x0120`, гейты `0x2004..0x2038`, QCH `0x3000..0x3018`.


**GPU/Mali (инвентарь 2026-11-15).** В TWRP kbase загружен
(`mali_kbase` r26p0-01eac0, UK 11.27); `gpuinfo` =
`Mali-G71 2 cores r0p0 0x60A0`, `gpu_status` без fault'ов,
`core_mask 0x3`, DVFS 676/545/450/343 МГц (`dvfs_table`), ASV voltages
681/650/612/600 мВ. IRQ: DT JOB/MMU/GPU 158/159/160 -> GIC 190/191/192;
`/proc/interrupts` показывает 1 прерывание на GIC 190. `mali_trace`:
RPM resume -> CORE_GPU_SOFT_RESET -> LSI_GPU_IRQ_E 0x100 -> LSI_GPU_OFF,
т.е. kbase сам инициализирует GPU.

Адреса: `pd-g3d@11c840a0` (cal_id `0xB1380004`, PMU status offset
`0x40a4`, local power mask `0xf`), CMU_G3D `0x11400000` (PLL_G3D
`0x0120`, locktime `0x0000`, mux `0x1004`, switch user `0x0100/0x0108`,
gate GPU `0x2030`, bus `0x2028`, LHS_AXI_D `0x2020`, LHM_AXI `0x2018`,
AXI2APB `0x2014`, CMU PCLK `0x2004`, SYSREG `0x2034`, XIU `0x2038`,
RSTNSYNC `0x202c`, div `0x1800`; QCH AGPU `0x3000`, CMU_G3D `0x3004`,
LHM_AXI_G3DSFR `0x3008`, LHM_AXI_P_G3D `0x300c`, LHS_AXI_D_G3D `0x3010`,
LHS_AXI_G3DSFR `0x3014`, SYSREG `0x3018`). CORE CMU `0x12000000`:
CORE_G3D gate `0x2024`, G3D_SWITCH `0x2058`, LHS_AXI_P_G3D `0x20d4`,
PPCFW_G3D `0x2108/0x210c`, RSTNSYNC_CORE_G3D `0x213c/0x2140`,
LHM_AXI_D_G3D `0x208c`, PLL users `0x0140/0x0148`; QCH LHM_AXI_D_G3D
`0x3050`, LHS_AXI_P_G3D `0x3098`, PPCFW_G3D `0x30cc`. `sysmmu_g3d` в
live DT отсутствует.

`/dev/mem` в TWRP заблокирован (`ENXIO` даже после `mknod`), поэтому
GPU_ID читается только через kbase `gpuinfo`. Прямой доступ XNU к
`pd-g3d`/CMU_G3D **возможен**: `pd-g3d` не имеет `need_smc`, домен
включается локально через PMU `0x40a0/0x40a4` (см. выше); ACPM для
G3D не нужен.

**Metal напрямую на Panfrost — нет; GLES через Panfrost — да.**
Panfrost не реализует Metal и не исполняет AGX-команды, поэтому
SpringBoard не может использовать его как Metal-драйвер. Но в портах
HakiOS (herolte, A21s) доказано, что Panfrost + Mesa GLES + GL-бэкенд
CoreAnimation (`CA::OGL::GLContext`) работает на XNU: herolte получает
`GL_RENDERER = Mali-T880 (Panfrost)`, GL 2.1, а A32 — 21–31 fps против
10–14 на software. Для A10 реалистичный путь: kernel-сервис HeroGPU
(ioctl) → Mesa 25.0.7 Panfrost + libdrm-шим → EAGL/OSMesa → GL-бэкенд CA.
Metal остаётся отдельной задачей (frontend уровня viva-gpu).


### >>> UPDATE 2026-11-14 (вечер, A73): загрузочное ядро — A53, ровно 2×A73 невозможны <<<

**Проверено по логу probe65:** рабочие 2 ядра — это A53 `0x100`/`0x101`
(кластер 1), а не A73. A73 — `0x0`/`0x1` (кластер 0). Загрузчик Samsung
всегда стартует ядро на `0x100` (stock dmesg: `Booting Linux on physical CPU
0x100`); это же ядро XNU считает логическим CPU 0. Перенести загрузочное
ядро на A73 нельзя: CPU0 не выключается, а выбор boot-ядра — за
загрузчиком, не за XNU.

**Следствие:** ровно 2×A73 на этом устройстве невозможны. Допустимые
варианты (правило «только чётное число ядер»):
* 2 ядра: A53 `0x100` + A73 `0x0` — probe69, один A73;
* 4 ядра: A53 `0x100` + A73 `0x0`/`0x1` + A53 `0x101` — probe70, **оба A73
  работают**, 2×A73+2×A53;
* 3 ядра (A53 + 2×A73) запрещены пользователем.

**ADT без пересборки ядра:** `tools/mkadt-a10.py` поддерживает
`A10_CPU_ORDER`; порядок `0x000,0x001,0x101,0x102,0x103,0x200,0x201`,
`A10_CLUSTER_TYPE=smp`, native canvas 1125×2436@3 → `work/a10-a73-first.adt`
(12980 Б): cpu0=`0x100` (boot), cpu1=`0x0` (A73), cpu2=`0x1` (A73),
cpu3=`0x101` (A53), далее A53. `cpus=2` берёт первые два узла,
`cpus=4` — первые четыре.

**Образы (2026-11-14):**
* probe68 — ядро 0138 (CI `43606220014`, SHA256 `99c430af058204e23d4a7ee87c9f1e2af49a842091273d6d7e7fd299560ea3a9`),
  4×A53, диагностика waitq; `dist/boot-a10-probe68.img` SHA256
  `0FB33450AADA00E1CA1159B5F2D2AE60C999AAC9A36DCE7CB4DE267C7C4F118A`.
* probe69 — ядро 0136 (SHA256 `917248dc1cbf142afd48143888a1e614b7a27961b0fa5e7ba7347caed3cbce18`),
  2 ядра A53+A73, keepon; `dist/boot-a10-probe69.img` SHA256
  `AA22278CAA001EC6908FF4016CB2684B05A4B6B53FC2D2FD65B1D43B97F0D5CD`.
  **Результат: работает** — пользователь подтвердил экран блокировки,
  домашний экран и действия. Лог `dist/logs/probe69/a10-sweetlog.txt`
  (384 781 Б): `cpu0=0x100`, `cpu1=0x0` (A73), `cpu=1 PSCI CPU_ON rc=0`,
  `cpu=1 mpidr=0x0 came alive; SGI1 OK`, `2/2 CPUs initialized, SGI1 verified`.
  Это новая рабочая 2-ядерная база: A53 + A73.
* probe70 — то же ядро 0136, 4 ядра 2×A73+2×A53, keepon + `a10audio=1`;
  `dist/boot-a10-probe70.img` SHA256
  `88CBC4A1C4E3920697E02B58C83040B16BAFCCB21543BCEBEB8B077C9837AD34`.
  **Результат: нестабилен.** 1-я загрузка — 4/4 CPUs initialized, userland,
  затем паника; 2-я — паника сразу + диагональные полосы; 3-я — паника и
  подсветка погасла. Лог 3-й загрузки `dist/logs/probe70/a10-sweetlog.txt`
  (9462 Б): `cpu1=0x0` и `cpu2=0x1` came alive, `cpu3=0x101 CPU_ON rc=0`,
  затем `Trying to clear_wait on a turnstile proxy that hasn't been donated
  one (waitq: 0xfffffffb1e20c938) @waitq.c:1442`, panic cpu 0; CPU3 не успел
  `came alive`. Это turnstile-waitq из `kmem_sprayqtn_range`, а не глобальная
  таблица — та же порча памяти, другой объект. Вывод: 4 ядра в любой
  комбинации A53/A73 пока нестабильны; рабочая база — 2 ядра A53+A73.
* probe71 = probe69 + `a10audio=1` (2 ядра A53+A73, аудио-проба); образ
  SHA256 `A2EFD0ACD6F56E808C4F953CC360E3136C2DAC87157942FF19EE254FD165B2A7`.
  **Результат: паника в аудио-пробе, не SMP.** Лог
  `dist/logs/probe71/a10-sweetlog.txt` (12 413 Б): `Kernel data abort`,
  `pc 0xfffffff007482a70`, `far 0xfffffff28a1394e4` = `a10_peri + 0x34E4`,
  ESR `0x96000210` (synchronous external abort, read); строк `A10 AUDIO:`
  нет. Причина: проба взяла DT-индекс часов `0x133` за смещение регистра
  и читала `CMU_PERI 0x10010000 + 0x3018 + 4*0x133 = 0x100134E4`, которого
  в блоке PERI нет. SPEEDY висит на APM, а не на CMU_PERI:
  APM `0x11c00000` (размер `0x8000`), gate `0x2064` (bit 20 MANUAL,
  bit 21 CG_VAL), QCH `0x304c` (bit 0 ENABLE, bit 1 REQ).
  Исправлено в 0130; probe72 = probe69 + исправленный `a10audio=1`.
* probe72 — ядро 0130 с исправленной аудио-пробой (APM `0x11c00000`,
  gate `0x2064`, QCH `0x304c`), CI `43616203988` (kernel SHA256
  `b8cef71f7ba7e6254ddfeba4fb5d6d31ec5c70f39fa8f60c9fc1f011624c4243`),
  `dist/boot-a10-probe72.img` SHA256
  `648B2B0CFACA7388234856138B356B94CF64B14F5CE5A7DFB165076C4E9F4FEF`.
  Прошит 2026-11-14: **паника не в аудио, а в диагностике 0138** —
  `Console I/O from interrupt-disabled context @serial_console.c:168`
  (`handshake structure not initialized`), лог
  `dist/logs/probe72/a10-sweetlog.txt`. Причина: `sweet_wq_check("post-cpu-on")`
  печатает после PSCI CPU_ON, когда прерывания уже выключены. Вдобавок
  сборка взяла `work/a10-8cpu-smp.adt`, и `cpus=2` выбрал 2×A53
  (0x100+0x101), а не A53+A73. Для probe73: `work/a10-a73-first.adt`
  + `wqchk=0` (новый патч 0139 глушит WQCHK по boot-arg).
* probe73 — ядро 0139 (CI `43618840975`, SHA256
  `93d19475142daed5759675848d46eb32431211e8638fe4a28adcd69f581e8385`),
  ADT `work/a10-a73-first.adt` (cpu0=`0x100`, cpu1=`0x0`), `cpus=2`,
  `a10audio=1 wqchk=0`; `dist/boot-a10-probe73.img` SHA256
  `268CD1AE8AFCA4075AC076E60F8126DB15890AF539F4DE90E1D690E35BC6E84D`.
  Прошит 2026-11-14: **iOS загрузилась и работает**, звука нет (проба
  только читает регистры APM/SPEEDY, кодек не инициализируется); система
  очень медленная на 2 ядрах. Лог `A10 AUDIO:` ещё не снят — нужен TWRP.

**AP-прошивка разобрана без полной распаковки** (полная распаковка не помещается):
`work/ap_extract_vendor.py` потоково достаёт `vendor.img.lz4` из AP tar
(3,79 ГБ tar, deflate), `work/ap_decompress_vendor.py` → `vendor.img`
(Android sparse), `work/ap_unsparse.py` → `vendor.raw` (394 МБ ext4),
`work/ext4tool.py` читает ext4 без mount. Из vendor извлечены:
аудио (`/firmware/calliope_dram.bin`, `calliope_sram.bin`,
`AP_AUDIO_SLSI.bin`, `APBargeIn_AUDIO_SLSI.bin`, `/etc/mixer_paths.xml`,
`mixer_gains.xml`, `audio_board_info.xml`, `abox_debug.xml`,
`/lib/hw/audio.primary.exynos7884B.so`), Wi-Fi/BT (`/etc/wifi/mx140.bin`,
`mx140_t.bin`, `mx140_*.hcf`, `/etc/bluetooth/bt_did.conf`, init rc,
`macloader`), GNSS (`/etc/gnss/*`, `gpsd`), сенсоры
(`sensors.universal7884B.so`), камера (`/firmware/fimc_is_*`,
`setfile_*.bin`), `/etc/secnvm/k250a_00000200.img`. Всё в
`work/ap-extract/vendor-files/`.
**Важно:** Wi-Fi/BT firmware лежит в `/vendor/etc/wifi`, а не в
`/vendor/firmware`; в system.img за ним идти не нужно.
Touch firmware (`tsp_sec/s6d7at0b01_a10.fw`) — только в system.img;
для него нужен выборочный доступ к `system.img.lz4` (2,05 ГБ).
Полная распаковка system.img не помещается, поэтому system.img не
распаковывался: временная копия `.lz4` удалена. Если touch firmware
понадобится, её можно достать потоковым многопроходным чтением zip
без больших временных файлов.

### >>> UPDATE 2026-11-14 (вечер): probe67 разобран, патч 0138 (чекпоинты таблицы waitq) <<<

**probe67 (`cpus=4`, 0137, keepon) — паника с полной диагностикой.** Лог
`dist/logs/probe67/a10-sweetlog.txt` (10023 байта). Строка паники:
`SWEET WQ: bad lock site=1 wq=0xfffffff2b350ff10 ... type=0 valid=0 ...
align=0 off=12048 base=0xfffffff2b350d000 num=512 orig=0xfffffff2b350e938
otype=0 oalign=8 ... thr=0xfffffffab2c5fc10 'idle #0' tid=102 ... dthr=...
dtid=147 scan=504/512 first=6 ftype=0 fflags=00000000
ra=0xfffffff00730c490/0xfffffff0072d1ccc @waitq.c:853`.
`ra0` = `_waitq_pull_thread_locked+0x1a0` (site 1, `waitq_lock_reserve`
inlined), `ra1` = `_thread_timer_expire+0x7c`. Таблица: 512 элементов по
24 байта, в `kmem_ptr_range`; `orig` = элемент 269, `wq` = элемент 502.

**Что установлено.** Валидны только 8/512 элементов; первый плохой — 6
(элементы 0..5, 144 байта, целы). Порча не страничная: `4096/24 =
170.67`, обнуление страниц оставило бы 0, 171 или 342 валидных элемента,
а не 8. Значит запись побайтовая (или «выжившие» — не то, чем кажутся).
`sizeof(struct waitq)=24`: флаги(4)+interlock(4)+queue(8)+links(8);
`waitq_init` обнуляет структуру и пишет `lck_type=0x44`, `lck_valid=1`.
Таблица аллоцируется 12288 байтами (`KMA_NOFAIL|KMA_KOBJECT|KMA_NOPAGEWAIT|
KMA_PERMANENT`, без `KMA_SPRAYQTN`), `round_page` доказывает `PAGE_SIZE=4096`.
`vm_page_bootstrap: 139401` одинаков в probe65/67.

**Гипотеза.** `dtid=147` — вероятно `sweet_emmc_log_thread` (10 мс
`tsleep(&sweet_emmc_log_chan)`), то есть таблица испортилась не более чем
за ~10 мс до паники, внутри окна CPU2 CPU_ON. Проверяется чекпоинтами.

**Патч 0138** (`xnu/patches/0138-a10-waitq-table-checkpoints.patch`, 11.1 КБ):
* `sweet_wq_bad_count()` / `sweet_wq_check(tag)` в `waitq.c`: скан таблицы,
  число плохих, первый плохой + смещение, 512-битная карта валидных
  элементов (8 слов), сырые слова элементов 0/5/6, физический адрес таблицы
  через `mmu_kvtop()`;
* `waitq_bootstrap()` печатает `pa=` таблицы;
* чекпоинты: после early eMMC init (`early-emmc`), до/после каждого
  `processor_start` (`pre-cpu-on`/`post-cpu-on`), при изменении счётчика в
  цикле handshake (`loop-change`), в начале `SweetCPU::initCPU` на вторичке
  (`init-cpu`); в периодический отчёт добавлен `wqbad=`;
* поток персистентного лога проверяет счётчик каждые 10 мс и печатает
  `SWEET WQCHK: log-tick` при изменении;
* `cpu_stack_alloc()` печатает физические страницы irq/exception-стеков
  (`SWEET STACK:`) — проверка теории алиасинга с таблицей.
Генератор `tools/make_patch_0138.py`: `a/` — снапшот post-0137
(`work/patchgen-0138/a`), проверен reverse rc=0 / forward apply ok.
Маркеры 0138 добавлены в `.github/workflows/xnu.yml`.

**Следующий шаг:** закоммитить 0138 + NOTES, запушить, дождаться CI,
собрать probe68 (`-Cpus 4 -ExtraArgs 'sweetfb_keepon=1 ...'`), прошить,
загрузиться через TWRP → Reboot → System, снять лог и найти первый
чекпоинт, где таблица уже плохая. Если починка не быстрая — вернуть
probe65 (2 ядра) и заниматься периферией.

### >>> UPDATE 2026-11-14 (позже): probe66 (4 ядра) → паника ticket lock, патч 0137 <<<

**probe66 (`cpus=4`, 0136, keepon) — паника при bring-up CPU3.** Лог
`dist/logs/probe66/a10-sweetlog.txt` (9.6 КБ) кончается сразу после
`SWEET CPU: cpu=3 PSCI CPU_ON rc=0` и `SWEET FB: vsync 1`:
`Invalid HW ticket lock 0xfffffff8bc5926ac <0xcd33848e> lr=0xfffffff0072bc264
mpidr=0x80000100 tpidr=0x0 outer=b28ade40/0a040196/cd33848e/08090230
@lock_ticket.c:138`. Паника на CPU0; CPU1 и CPU2 отметились `came alive`,
CPU3 — нет. Это отдельная SMP-регрессия; 2-ядерная база probe65 работает.

**Анализ адреса.** `wq.wq_q = 0xfffffff8bc5926a8`, `lck = +4`; адрес не
выровнен на 16 (`&15 = 8`), а любой настоящий `struct waitq` выровнен на 16.
Значит это не элемент `global_waitqs` и не живой объект — указатель дикий.
`waitq_irq_safe()` истинно только для `WQT_QUEUE`/`WQT_TURNSTILE`, иначе
`waitq_get_safeq()` возвращает выровненный элемент таблицы или
`&ts->ts_waitq`; следовательно мисальность указывает на прямое запирание
`link->wql_wq` в сайтах 2/3/4 либо на мусорный `waitq_ts` порта в сайте 1.
Байт типа в панике `0x8e` вместо `LCK_TYPE_TICKET=0x44`; слово флагов по
дикому адресу `0x0a040196` читается как type=6 (`WQT_SELECT_SET`),
preposted=1, eventmask `0x50200C`.

**Патч 0137** (`xnu/patches/0137-a10-waitq-bad-lock-diag.patch`, 8.2 КБ):
* в `waitq_lock_reserve()` добавлен предварительный чек, зеркалящий
  `hw_lck_ticket_verify()`; при невалидном lock паника печатает waitq, lock,
  тип/valid/flags, выравнивание, смещение от таблицы, её базу и размер;
* каждый из четырёх call site'ов (`waitq_pull_thread_locked`,
  `waitq_set_unlink_all_locked`, `waitq_set_first_prepost`,
  `wqt_preposts_gc_locked`) кладёт в глобалы site/wq/orig/set/link/thread;
* helper снимает снимок глобалов, сканирует `global_waitqs` на другие
  повреждённые элементы и **включает результат в строку паники**
  (`scan=bad/num first=... ftype=... fflags=...`), чтобы не звать printf
  перед panic и не потерять строки;
* в панику добавлены `otype`/`oalign` исходного waitq, `twq`/`tev` текущего
  треда, `dthr`/`dtid` из call site и `ra=%p/%p`;
* `waitq_bootstrap()` печатает `SWEET WQ: table=... .. ... num= elem= size=
  thread_max=`;
* в `__hw_lck_ticket_invalid_panic` добавлены RA1/RA2.
Генератор `tools/make_patch_0137.py` собирает `a/` из ванильного
`ci/xnu-8796-base` (`waitq.c` серия не трогает; `lock_ticket.c` — только
0133) и проверяет reverse/forward apply. Патч проверен: reverse rc=0,
apply ok. Маркеры 0137 добавлены в `.github/workflows/xnu.yml`.

**Локальная проверка всей серии** упирается в HFS staging (0031/0041) —
старая локальная проблема, не связанная с 0137; в CI патчи применяются к
чистому дереву.

**Следующий шаг:** закоммитить 0137 + NOTES, запушить `gui2` → `a10/main`,
дождаться CI, скачать `xnu-kernel`, собрать probe67 (`-Cpus 4 -ExtraArgs
'sweetfb_keepon=1'`), прошить boot, загрузиться через TWRP → Reboot →
System, снять лог и разобрать `SWEET WQ:`/панику. Если 4 ядра не чинятся
быстро — вернуть probe65 и заниматься периферией на 2 ядрах.

### >>> UPDATE 2026-11-14: migration audit, probe64 (0136), HakiOS reference <<<

**Аудит миграции (живой том, TWRP).** Все состояния согласованы на 20H392:
`com.apple.migration.plist` = `previousBuildVersion/buildVersion/LastSystemVersion
20H392`; `RoleUserMigration.plist` и `MigrationInfo.plist` = 20H392;
`mcm_user_migration_status.plist` = 20H392; `root/Library/MobileContainerManager/
mcm_migration_status.plist` = все пять миграций (Bundle/ACL/DaemonContainer/
GroupId/CodeSigning) 20H392; `LastBuildInfo.plist` = 20H392. Сентинела
`/private/var/datamigrator/migrate` в каталоге нет. Старый watchdog-стек
`stacks+com.apple.datamigrator-1969-12-31-161548.0004.ips` — от прошлой
загрузки с `prev build 20H391` и плагином `com.apple.locationd.migrator`;
новых стеков с 20H392 нет. В старом `launchd.log` видно, что datamigrator
(pid 100) штатно завершился `exit(0)` через 22 с, а зависание было позже,
в `migrationpluginwrapper`/locationd. Вывод: текущая миграция не должна
запускать плагины; datamigrator всё ещё exec'ится (3 раза в probe63), но
это проверка необходимости, а не миграция. Проверять exit-коды будет probe64.

**probe64 = 0136** (`xnu/patches/0136-a10-probe64-diagnostics.patch`):
* `sweetfb_keepon=1` — `SweetFramebuffer` игнорирует `RequestPowerChange(0)`
  от backboardd, поэтому экран не гаснет и видно, дойдёт ли SpringBoard до UI;
* сэмплер: первый сэмпл через 30 с, далее каждые 60 с, 40 сэмплов; в каждом
  сэмпле печатается `SMP P name[pid] ppid N` для всех процессов — цепочка
  зависимостей видна по журналу;
* `exec name[pid] ppid N` и `exit name[pid] ppid N status N` — видно, кто
  кого запускает и с каким кодом завершается datamigrator/migrationpluginwrapper;
* cmdline probe64 добавляет `sweetfb_keepon=1` и
  `sweetsample=SpringBoard,backboardd,datamigrator,locationd,iconservicesagent,MobileGestaltHelper`.

**HakiOS (oosexgang/hakios-xnu-kernel, XNU-8796.121.2, iOS 16.5 userland).**
Важный внешний ориентир: они запускают **немодифицированный Darwin userland**
(launchd → backboardd → SpringBoard) на Android-железе и в `userland/mkjobs.py`
явно **DENY**-ят `datamigrator`, `locationd`, `keybagd`, `backupd`,
`ReportCrash`, `osanalytics`, `watchdog`, `thermalmonitord` и др., а остальные
задания запускают on-demand. Это подтверждает, что отключение миграции и
лишних демонов на уровне launchd — рабочий путь, а не костыль. Их описание
старта: SpringBoard готов примерно за 10 с на 4 ядрах; на одном ядре дольше,
но доходит. Их Metal-драйвер — Adreno-специфичный (`hakios-metal`), поэтому
для Mali-G71 напрямую не подходит; Panfrost (Mali-G71/Bifrost) — отдельный
долгий путь, не блокер текущей стабильности.

**probe64 собран и прошит (2026-11-14 10:21Z).** Ядро из CI `43583954480`
(коммит `0f3b9ed`; шаг проверки маркеров упал только из-за regex-скобок
`[%d]`, само ядро собрано с 0136: в логе `Applying patch:
0136-a10-probe64-diagnostics.patch`). SHA256 ядра
`917248dc1cbf142afd48143888a1e614b7a27961b0fa5e7ba7347caed3cbce18`;
образ `dist/boot-a10-probe64.img` SHA256
`2324a8fba4870e53d98f8a2fc309aaf68c302a27a0a3f0f6a8b48d1510804846`.
Cmdline проверен в образе: `cpus=1 sweetfb_keepon=1
sweetsample=SpringBoard,backboardd,datamigrator,locationd,iconservicesagent,MobileGestaltHelper`.
Маркеры в CI исправлены на bracket-free (`SMP P %s`, `ppid %d`, `exit %s`),
новый прогон `43584804916` (коммит `5c968e5`).

**РЕЗУЛЬТАТ probe64 (2026-11-14 ~10:23Z): ЭКРАН БЛОКИРОВКИ ПОЯВИЛСЯ.**
Пользователь подтвердил: загрузка дошла до lock screen, экран не погас
(`sweetfb_keepon=1` работает). Пройти дальше не удалось — производительности
одного ядра не хватает на разблокировку. Вывод: в probe63 чёрный экран был
именно засыпанием дисплея по `RequestPowerChange(0)` от backboardd, а не
зависанием ядра/SpringBoard. Однопоточная база считается рабочей до lock
screen. Пользователь попросил **не проверять 3 ядра** (не доверяет нечётным
конфигурациям; 1 ядро — исключение): следующий шаг 2 ядра, затем 4.

**Лог probe64 снят (`dist/logs/probe64/a10-sweetlog.txt`, 282 КБ, 8 сэмплов).**
Наблюдения:
* `SWEET FB: backboardd display off ignored (keepon)` — keepon сработал;
  позже backboardd сам запросил `display on`, экран оставался живым.
* `exec com.apple.datamigrator[97] ppid 1` → `exit com.apple.datamigrator[97]
  ppid 1 status 0` — первая проверка миграции завершилась штатно.
* Второй `exec com.apple.datamigrator[121]` в сэмплах 2–7 **не завершился**
  (жив на 7.5-й минуте). Имя в `proc_name` обрезано до `com.apple.datami`,
  поэтому сэмплер не снял его стек (в `sweetsample` указан полный
  `datamigrator`). Это кандидат на зависание migration-проверки.
* Touch работает: при свайпе пользователя драйвер записал 215 событий
  (`A10 TOUCH: ev ...`), heartbeat `events=0` — это отсутствие касаний.
* Главный поток SpringBoard в сэмплах 6–7 — в
  `-[PTSettings initWithDefaultValues]` → `_createChildren` →
  `setValue:forKey:` → `_NSResolvedSelectorForName` → dyld
  `_dyld_get_objc_selector`/`__platform_strcmp`. То есть UI не мёртв,
  а медленно инициализирует PrototypeTools-настройки на одном ядре.
* backboardd t1 стоит в `dispatch_group_wait_slow` — возможно, ждёт
  migration/display-группу; t0 в mach_msg (нормальный runloop).

**probe65 (`cpus=2`) — РАЗБЛОКИРОВКА РАБОТАЕТ (2026-11-14 ~10:40Z).**
Пользователь подтвердил: экран блокировки появился, свайп разблокировал
телефон, рабочий стол открывается, действия выполняются. Всё ещё медленно,
но функционально. Образ `dist/boot-a10-probe65.img` SHA256
`15fb4a1c780e4cbd41fe77a404f14c01efd54c265ad7768f909b13d2d80d0a04`.
Это первая реально рабочая конфигурация: 2 ядра + 0136 + keepon.

**Лог probe65 снят (`dist/logs/probe65/`, 330 КБ, 7 сэмплов).**
* `SWEET CPU: cpu=1 CPU_ON ... rc=0`, `cpu=1 mpidr=0x101 came alive; SGI1
  OK`, `2/2 CPUs initialized, SGI1 verified` — второе ядро реально работает.
* datamigrator теперь завершается штатно на всех запусках: `[99] exit 0`,
  `[159] exit 0` (в сэмпле 1 он ещё жил, в сэмпле 3 уже вышел), `[226] exit
  0`, `[283] exit 0`; в конце лога новый `[368]`. То есть «зависший»
  datamigrator[121] на одном ядре был голоданием по CPU, а не блокировкой.
* Стек datamigrator[159] снят (сэмплы 1–2): t0 в mach_msg/CFRunLoop, t1 в
  dispatch — обычное ожидание, не тупик.

**probe66 (`cpus=4`) собран и прошит (2026-11-14 ~10:50Z).** Образ
`dist/boot-a10-probe66.img` SHA256
`63dcc3ebd422fcf012d6bf13489a632335d15b2b0c74920fa67454b802e73e1a`.
Тот же 0136; cmdline `cpus=4 sweetfb_keepon=1 sweetsample=SpringBoard,
backboardd,com.apple.datami,locationd,iconservicesagent,MobileGestaltHelper`.
Результат: паника ticket lock при bring-up CPU3 — разбор в верхнем блоке
«probe66 (4 ядра) → паника ticket lock, патч 0137».

### >>> UPDATE 2026-11-13 (ночь): 0132 early eMMC log, probe51-55, все 8 ядер <<<

**Состояние SMP.** probe51 (старое ядро + 8-CPU ADT + `cpus=6`) — Kernel
Panic; probe52 (`cpus=8`) собран, не прошивался. probe53 (0131 + 8-CPU ADT +
`cpus=6`) — полосы, лог не обновился (смерть до eMMC). probe54 (0126 +
`cpus=4`) — чёрный экран без подсветки. probe55 (0127 + 8-CPU ADT + `cpus=4`)
— **полосы**: значит, AMP-кластеры 0126 не единственная причина, сериализованный
bring-up падает и на 4 ядрах. Все падения происходят до старта log-треда,
поэтому причина не видна.

**`cpus=N` — это не «лимит поверх ADT», а выбор первых N узлов топологии.**
XNU 8796 присваивает `cpu->cpu_id = topology_info.num_cpus++` в порядке DT
(`osfmk/arm64/machine_routines.c:1017`); свойства `logical-cpu-id`/`cpu-id` из
ADT он не читает. В `work/a10-8cpu-smp.adt` уже 8 узлов, boot 0x100 первым,
`cpu-id` 0..7, `cpus=8` регистрирует все восемь. Поэтому «все 8» = `cpus=8`
(probe50/52/53), а `cpus=4` был диагностическим шагом.

**Патч 0132** (`f2ca068`, CI `43429363678`, файл
`xnu/patches/0132-a10-smp-early-emmc-log.patch`):
* `sweet_emmc_log_flush()`: `block_base = pos - skip`, `pos = block_base +
  n*512`; `copy` — абсолютная позиция, `dst` — смещение в bounce-буфере при
  отставании от окна ring. Старый код терял старшие биты ring при wrap.
* `sweet_emmc_bringup()` вынесен из `sweet_emmc_init()`; новый
  `sweet_emmc_early_init()` поднимает карту/карточку/раздел и запускает
  log-тред до первого CPU_ON; `sweet_emmc_init()` переиспользует bring-up.
* `sweet_emmc_log_flush_now(tag)` — синхронный чекпойнт; `SweetCPU::startAll`
  вызывает его после `sweet_emmc_early_init()` и вокруг каждого
  `processor_start`.
* CI: отдельный артефакт `xnu-kernel-only` (16 МБ), чтобы не качать 142 МБ
  `xnu-kernel`.

**Диск:** удалены старые `ci/xnu-kernel-430*`, buildtree, probe34-50 и
`*.link`.

**Лог probe55 снят в TWRP** (`dist/logs/probe55/`): заголовок не изменился —
`total=222974`, `seq=1567`, то есть ядро 0127 при `cpus=4` умирает до
`sweet_emmc_init()`/log-треда, как и 0126/0131. Это ещё раз подтверждает, что
причина — сериализованный bring-up (или direct branch в start.s), а не число
ядер и не AMP-кластеры.

**Дальше:** дождаться CI 43429363678, собрать probe56 = 0132 + 8-CPU ADT +
`cpus=8` (все ядра), прошить и снять лог. Если снова паника — по
`SWEET SMP: cpu=N mark=...` и `pre/post-cpu-on` будет видно, на каком CPU и
на каком этапе. Fallback — 4 ядра (2×A73 + 2×A53), для него нужен ADT с
порядком `0x100,0x000,0x001,0x101,...`.

### >>> UPDATE 2026-11-13 (вечер): приложения перенесены в /Applications, boot probe40d <<<

**Решение по приложениям изменено: миграцию не запускаем.** Прошлый запуск
`datamigrator` (plist 20H391) удалил staged-бандлы и завис на
`com.apple.locationd.migrator`; повтор дал бы то же самое. Вместо этого 32
папки приложений перенесены в каталоге HFS+ из
`/private/var/staged_system_apps` в `/Applications` — это ровно тот результат,
который должен был дать SystemAppMigrator, но без запуска миграции и без
копирования данных:

* 32 записи папок: ключ `(311432, name)` → `(27, name)`;
* 32 thread-записи: `parentID` 311432 → 27;
* valence: staged root 32 → 0, `/Applications` 143 → 175;
* B-дерево пересобрано заново (`work/reparent_staged_apps.py`), выход
  `work/a10-catalog-apps.bin` (134 217 728 Б, SHA256
  `46c3e2cf5c29913ab355a6efc26b036b7f1fecbd7cab4d34cca885feadd9c911`),
  depth 3, root 11138, leaves 11082, used 11139, free 5245, records 663 762.
* Записано в `mmcblk0p32` по блоку 183714 (32768 блоков, `conv=notrunc,fsync`),
  чтение обратно совпало по SHA256. Перед записью каталог на устройстве
  совпадал с `work/a10-catalog-new.bin` (SHA256 `126d6a1a...`).

Данные бандлов уже были восстановлены и помечены занятыми в битмапе; выборочная
проверка с устройства: `Calculator`, `Weather`, `Music`, `Books` — валидные
Mach-O arm64 (`cf fa ed fe`, cputype `0x100000c`), `Info.plist` парсятся
(`com.apple.calculator`, `com.apple.weather`, `com.apple.Music`,
`com.apple.iBooks`). Миграция остаётся выключенной (`LastSystemVersion=20H392`),
поэтому ничего не удалит.

**Прошит `dist/boot-a10-probe40d.img`** (4 CPU, ядро 0131 из CI
`43403485047`, ADT probe40) и устройство перезагружено. Ждём отчёт пользователя:
появились ли на домашнем экране Calculator, Weather, Music, Notes, Books и
остальные 27. `IconState.plist` — минимальный шаблон на 2720 Б; SpringBoard
должен сам дописать новые иконки, если нет — следующий шаг разбор icon state.
Если приложения видны: прошить probe49 (6 CPU), затем probe50 (8 CPU).

### >>> UPDATE 2026-11-13: 8 ядер (0128/0129), разбор probe47/48, приложения, яркость <<<

**Что показали probe47/probe48 (пользователь; логов на руках нет):**
* probe47 = ядро 0127 (CI `43302031409`) + ADT probe40 (8 CPU, `cluster-type 0`) + `cpus=8` → 1-й запуск «полосы», 2-й/3-й «чёрный экран без подсветки + фонарик».
* probe48 = старое рабочее ядро (CI `43251466118`) + `work/a10-mixed-native.adt` (`cluster-type 'E'/'P'`) + `cpus=4` → `SWEET EARLY PANIC: machine_routines.c:1055 Assertion failed: phys_cluster_id <= MAX_CPU_CLUSTER_PHY_ID`.

**Причина assert (проверена по коду, `osfmk/arm64/machine_routines.c`).** При `MAX_CPU_CLUSTERS=1` (`HAS_CLUSTER=0`) ветка `#else` даёт `phys_cluster_id = (cpu->cluster_type == CLUSTER_TYPE_P)`, то есть 1 для узлов с `cluster-type 'P'`, тогда как `MAX_CPU_CLUSTER_PHY_ID = MAX_CPU_CLUSTERS-1 = 0` → assert. Именно такие узлы (два A73) были в `dist/a10.adt`. Рабочие конфигурации (probe40, probe46) использовали `cluster-type 0` у всех узлов. Это же объясняет, почему probe47 (он шёл с ADT probe40, `cluster-type 0`) не падал с assert — его полосы/чёрный экран имеют другую причину.

**Что ещё вскрыто (важно для 8 ядер):**
* На Exynos 7884B три физических кластера: A73×2 (MPIDR `0x0`/`0x1`, кластер 0), A53×4 (`0x100`–`0x103`, кластер 1), A53×2 (`0x200`/`0x201`, кластер 2). Живой DT (`dist/A10/fdt.dtb`) это подтверждает, все восемь узлов `enable-method='psci'`.
* GIC — **GIC-400 (GICv2)**: в живом DT `arm,cortex-a15-gic`, четыре MMIO-окна — GICD `0x12301000`, GICC `0x12302000`, `0x12304000` (0x2000), `0x12306000` (0x2000). То есть у чипа **три CPU-интерфейса** (по одному на кластер), а порт маппит только один (`0x12302000`). Это главный подозреваемый на «8 ядер»: вторичное ядро из другого кластера программирует чужой интерфейс, поэтому прерывания (PPIs, SGI) могут не прийти вовсе.
* Никогда не проверялось: **кластер 2** (`0x200`/`0x201`). Работали только `0x100`–`0x103` (кластер 1, probe40) и `0x0`/`0x1` (кластер 0 — A73, probe46: `came alive; SGI1 OK`, 4/4 CPUs initialized).
* Boot CPU — MPIDR `0x100` (первый A53 кластера 1); в ADT он помечен `state='running'`, и XNU по этому признаку считает его логическим CPU 0.
* `probe40`-подобная конфигурация (4×A53) работает и сегодня: `SWEET CPU: requested=4 selected=4`, `4/4 CPUs initialized, SGI1 verified`.

**Патч 0128** (`xnu/patches/0128-a10-smp-logflush-diagnostics.patch`, три изменения):
1. `bsd/dev/sweet_emmc.c` — **фикс флаша персистентного лога**: в bounce-буфер копируется весь блок кольца, а не только новый хвост. Раньше каждый флаш затирал уже записанную часть того же 4-КиБ блока и обнулял последующие блоки — отсюда «лоскутный» лог и пропадающие строки (в том числе текст паники SMP).
2. `osfmk/arm64/machine_routines.c` — на SWEET всегда **один логический SMP-кластер**: `cluster-type` из ADT игнорируется, `phys_cluster_id = 0`. Любой ADT теперь проходит топологию без assert (и AMP-pset не строится).
3. `iokit/Kernel/arm/SweetCPU.cpp` — при таймауте bring-up печатается строка `SWEET SMP: cpu=N mpidr=0x… mark=…` для **каждого** CPU (маркер: 0 — не вошёл в reset-stub, 3 — нашёл свой cpu_data, 7 — дошёл до точки входа на C). По таблице видно, до какой стадии дошёл каждый вторичный CPU.

**Патч 0129** (`xnu/patches/0129-a10-backlight-level.patch`): уровень подсветки LM3632 (регистр `0x05`) задаётся boot-аргументом `a10bl_level=0..255` (по умолчанию `0xff`). Раньше был только `a10bl=0/1/2` (выкл / полная инициализация / только enable-регистры) и всегда `0xff`.

**ADT для 8 ядер** (`tools/mkadt-a10.py`): добавлен `A10_CLUSTER_TYPE=smp` (у всех узлов `cluster-type 0`, `cluster-id 0`) и изменён порядок узлов на `[0x100, 0x101, 0x102, 0x103, 0x0, 0x1, 0x200, 0x201]` — сначала проверенный кластер 1, потом кластер 0 (A73, проверен в probe46) и только потом кластер 2 (не проверен). `cpus=6` ⇒ 4×A53 + 2×A73 (риск минимален), `cpus=8` добавляет кластер 2. Файл: `work/a10-8cpu-smp.adt` (12 980 байт).

**probe49 = ядро 0128/0129 + `work/a10-8cpu-smp.adt` + `cpus=6`**, **probe50 = то же + `cpus=8`** — между ними ровно одна переменная.

**Порядок проверки:** прошить probe49 → если GUI поднялся и в логе `6/6 CPUs initialized` — прошить probe50 → если probe50 падает, снять лог (`python tools\a10_log_pull.py --out dist\logs\probe50`) и смотреть строку `SWEET SMP: cpu=… mark=…`: если у ядер кластера 2 (`0x200`/`0x201`) маркер 0 — значит кластер 2 не поднят (не подано питание/не включён), и 6 ядер — это максимум без отдельной работы по питанию кластеров.

**Приложения (уточнение задачи: «Заметки, Музыка и другие»).** Разбор тома дал неожиданный результат:
* `/Applications` содержит 140 бандлов, и это в основном **служебные** приложения (ViewService/UI-service, AppStore, Preferences, MobileSlideShow = Photos, MobileSafari, MobilePhone, MobileSMS, Camera, Siri, Setup, Family). **Notes.app, Music.app, Weather.app, Calendar.app, Reminders.app, Podcasts, Books, TV, Wallet, Health, Fitness, Voice Memos, Files, Freeform, Journal, Tips, Translate, Magnifier, Home, News, Stocks в томе отсутствуют** (проверено по каталогу: 140 bundle id собраны и вычитаны из `Info.plist`, `work/bundle_ids.json`).
* `/private/var/staged_system_apps` — **пуст (0 записей)**. До миграционного эксперимента там было 5 576 папок / 3 840 файлов: там и лежали пользовательские приложения, их удалил `datamigrator` во время миграции 20H391 → 20H392 (миграцию потом откатили, но файлы уже пропали). Разбор: `work/analyze_staged_restore.py`.
* `DefaultIconState*.plist` в `SpringBoard.app` — **data fork пуст (0 байт)**, то есть ресурс потерялся ещё при создании тома. Поэтому SpringBoard при каждой загрузке строит минимальный `IconState.plist`: 6 виджетов Today + Photos/App Store/Settings + док Phone/Safari/SMS (2720 байт) — это и есть «скудный» домашний экран. Переименование `IconState.plist` → `XconState.plist` (чтобы SpringBoard пересоздал файл) сработало — новый файл он действительно создал, но по пустому шаблону.
* Том: 5 242 880 блоков по 4096 Б, свободно 2 258 963 блока (8.6 ГБ). **Битмап выделения устарел**: ядро при записи файлов его не обновляет (блок 3473838 с `IconState.plist` помечен свободным, хотя занят) — значит «свободные» блоки реально пригодны для записи.
* Формат записи каталога в томе (нестандартный, пишет порт): `logicalSize` @+88, `totalBlocks` @+100, экстенты @+104 (8 слотов по 8 байт), лист-узел 8 КиБ, каталог начинается с блока 183714. Правка записи возможна (так уже делалось переименованием).
* **Что нужно для полного решения:** (1) вернуть системные приложения в том — это перенос тысяч объектов из исходного образа iOS (`%TEMP%\opencode\ios-root.zip`, 6 ГБ, `ios-root.img.gz.part*`) с **созданием** каталогов и файлов в HFS+ (порт умеет только перезаписывать существующие файлы; вставки в B-дерево каталога нет) и (2) восстановить `DefaultIconState` (rsrc-форк) — либо синтезировать шаблон. Это отдельная большая задача, а не патч.
* Без риска для тома можно сделать только одно: переписать `IconState.plist` (файл в `/private/var/mobile/Library/SpringBoard/`, вне подписи бандла) — но SpringBoard может перезаписать его сам при следующей загрузке, и починить шаблон в подписанном `SpringBoard.app` нельзя без риска для подписи кода.

**Яркость.** Класс `AppleCLCD` в порту — это `IOMobileFramebuffer`, а **не `IODisplay`**: iOS не имеет ни ползунка яркости, ни сервиса, который ею управляет. Регулировка возможна только через boot-аргумент. Сделано: `a10bl_level=0..255` (патч 0129) — уровень пишется в регистр LM3632 `0x05` при инициализации и при каждом включении подсветки. Полноценный ползунок = реализация `IODisplay::setBrightness` (отдельная задача).

**Wi-Fi / Bluetooth / Cellular — трезвая оценка (в этом цикле не начинаю).**
* Wi-Fi/BT: чип Broadcom; в DT есть только reserved-окно `wifibt_if` (0xe9000000, 4 МБ) — это память сопроцессора, не драйвер. Нужны firmware-шейд, собственный драйвер и iOS-стек (IO80211Family/CoreBluetooth) поверх него. Для iOS-userland это новая подсистема, а не патч.
* Cellular: модем Exynos (SHANNON) в чипе есть, но init-прошивка и AT-порт в порту не заведены; iOS-userland ждёт `com.apple.CommCenter`/CoreTelephony. Реалистично — только после появления рабочего Wi-Fi/BT.
* Практический вывод: без Wi-Fi/BT не заработает и модемный стек, а без них — половина системных сервисов. Это правильно оформить как отдельные milestones, а не как «недоделку».


### >>> UPDATE 2026-11-12: eight-core SMP (0126), migration diagnosis, IconState reset <<<

**probe40 on the phone** (CI `43251466118`, kernel 16,633,048 bytes): native
`1125x2436@3`, `cpus=4`, 4/4 CPUs online, GUI runs.  Persistent log in
`work/sweetlog-probe40b/`.  `dist/boot-a10-probe40.img` is the fallback image.

**0126 (eight cores)** is committed as `ac68e14` on `gui2` and pushed to the
`a10` `main`; CI run `43287480172` was still in progress at the time of this
note.  The patch (7,612 bytes) passes the generator's reverse check and the
0125+0126 chain apply on `work/patchgen-0125/b`.  What it does:
* `SweetCPU::startAll` brings up one secondary at a time (the Samsung secure
  monitor drops concurrent `CPU_ON`), 10 s deadline, re-issues `CPU_ON` only
  while `mark[0]==0`, clean+invalidates the marker row before polling;
* `start.s` invalidates the marker cache line before polling and, on SWEET,
  branches straight to `EXT(start_cpu)` instead of trusting the generic
  `cpu_reset_handler` paddr/VA comparison (that spin produced the probe40
  `cpu=3 timeout ... mark=1/2/3/0/0/0` panic);
* `MAX_CPU_CLUSTERS=2`; `tools/mkadt-a10.py` now emits `cluster-type` `'E'`
  for the A53 nodes and `'P'` for the two A73 nodes, `cluster-id`/`l2-cache-id`
  0 for E and 1 for P, all eight `cpu-id`s 0-7, boot core 0x100 first.
  `dist/a10.adt` was regenerated with `A10_CANVAS_W=1125 A10_CANVAS_H=2436
  A10_DISPLAY_SCALE=3 A10_ARTWORK_SCALE=3` (12,980 bytes).
* probe43 = CI kernel + this ADT, `cpus=8`, native canvas.  Expected failure
  mode to watch for: an E/P topology assertion in `ml_parse_cpu_topology` /
  `pset_create`; the boot log prints each CPU as it registers.

**probe43-45: the 0126 kernel is broken at any core count.**  probe43 (E/P
ADT, `cpus=8`), probe44 (probe40 ADT, `cpus=8`) and probe45 (0126 kernel +
the *exact* probe40 ADT and cmdline, `cpus=4`) all show the same full-screen
fine vertical stripes.  probe43's persistent ring was unchanged from probe40
(`total=286586`, md5 `48a94d6c…`); probe45's ring pulled from TWRP is
byte-identical (286,586 bytes, same md5), so the kernel dies before UFS init
and the SWEET LOG thread never starts.  Cause in the source: with
`MAX_CPU_CLUSTERS=2` the build sets `__ARM_AMP__`, but on an SMP ADT
`ml_processor_register()` maps every CPU to `PSET_AMP_P`, so only a P pset
exists and `ecore_set == NULL`; `pcores_recommended()` calls
`pset_is_recommended(ecore_set)` and `sched_amp_choose_processor()` asserts
`nset != NULL` on the first E-recommended kernel thread.  The asserts in
`sched_amp_cpu_init_completed()` never run because it early-returns when the
`cpus=` boot-arg is present.  probe43 (E/P ADT) has both psets, so its failure
is a separate eight-core bring-up issue, still unresolved.

**0127 (fix, committed `f5f37c1` on `gui2`/`gui3`, pushed to `a10` main,
CI `43302031409`)** reverts `MAX_CPU_CLUSTERS` to 1 (AMP compiled out) and
keeps 0126's serialized secondary bring-up.  Patch:
`xnu/patches/0127-a10-smp-single-cluster.patch`, verified to apply on top of
0126 in `work/patchtest`.

**probe46** = old proven kernel (CI `43251466118`) + `work/a10-mixed-smp.adt`
= 2×A73 (`0x0`,`0x1`) + 2×A53 (`0x100`,`0x101`), all `cluster-type` 0,
`cluster-id` 0, `cpus=4`, probe40 cmdline.  Tests whether the A73/PSCI start
path works at all, independently of 0126; image `dist/boot-a10-probe46.img`
(ADT md5 `cbdf431b2fbe211d0d6fe8a8a3522bef`).

**probe46 result (ring `work/logs-probe46`, 1,439,281 bytes, seq=19570):**
the A73 start path works — `cpu=2 mpidr=0x0` and `cpu=3 mpidr=0x1` both
`came alive; SGI1 OK`, `4/4 CPUs initialized`.  Userland runs too
(backboardd, SpringBoard, touch events), but the screen stays black: every
presented frame is empty (`SWEET FB: stats ... nz 0/56028 sum 0`, pixels
`00000000`), while probe40's first frame is the white logo (`nz 56028/56028`).
backboardd retries `AppleM2ScalerCSCDriver` 255 times in this log vs once in
probe40.  No panic/assert in the ring.  Control experiment now booting:
probe40 image on the current userdata (the migration experiment and the
`IconState.plist` rename happened after the last probe40 boot) to separate a
userdata regression from a CPU-topology effect.

The black frames are explained by the ADT, not the CPUs: `work/a10-mixed-smp.adt`
had been generated with the generator defaults, so it carried `display-scale`
2 and a 720×1560 disp0 canvas while probe40's ADT has `display-scale` 3 and
1125×2436.  `work/a10-mixed-native.adt` is the same 2×A73+2×A53 tree
regenerated with `A10_CANVAS_W=1125 A10_CANVAS_H=2436 A10_DISPLAY_SCALE=3
A10_ARTWORK_SCALE=3`; apart from CPU nodes it differs from probe40's ADT only
in phandle numbering and the random seed.  **probe48** = old proven kernel
(CI `43251466118`) + `a10-mixed-native.adt`, `cpus=4`,
`dist/boot-a10-probe48.img` — the corrected mixed-cluster fallback test.
**probe47** = 0127 kernel (CI `43302031409`) + `work/boot-a10-probe40-adt.adt`
(8 CPUs, native canvas) + `cpus=8`, `dist/boot-a10-probe47.img`.

**Migration experiment (patched `com.apple.migration.plist` 20H392 -> 20H391)
ran but hung.**  The volume is writable at runtime: the first boot with the
patched plist spawned `datamigrator` and the serial
`com.apple.migrationpluginwrapper` jobs, and it **deleted the stale staged
apps**: `/private/var/staged_system_apps` went from 5,576 folders / 3,840
files to 1 / 0 (catalog diff of `work/a10-catalog-before-migration.bin` vs
`work/a10-catalog-after.bin`).  The hang is not ours: the spindump
`stacks+com.apple.datamigrator-1969-12-31-161548.0004.ips` says
`PRECAUTIONARY stackshot - migration might be hung or deadlocked. Plugin:
com.apple.locationd.migrator (CoreLocationMigrator.migrator) (10 minutes)
(upgrade) (prev build 20H391)`.  `locationd` (pid 62) is running but its WiFi
and CommCenter XPC lookups fail; the CoreLocation migrator never returns.
The migration block was restored to the original bytes (md5
`0b4c192f3a67edf71063817f9a559cd7`, `work/migration-block.bin`) so the phone
boots again; re-patch only after skipping CoreLocation.

**Correction (probe40c): that block was inert.**  `/private/var/db/com.apple.migration.plist`
no longer exists in the HFS catalog, so patching its stale data block (LBA
3244033) changed nothing.  The live iOS 16 state is
`/private/var/mobile/Library/Preferences/com.apple.migration.plist` (179-byte
bplist, one 4096-byte block at LBA 3409055).  It still had
`LastSystemVersion` = `previousBuildVersion` = `20H391` against `buildVersion`
20H392, so DataMigration judged migration necessary on every boot.  probe40c
symbolication confirms the chain: backboardd blocked in
`-[DMConnection migrateCheckingNecessity:lastRelevantPlugin:testMigrationInfrastructureOnly:]`
-> `-[DMXPCConnection sendMessageSync:]` -> `dispatch_mach_send_and_wait_for_reply`,
and SpringBoard blocked in `-[BKSSystemShellService _checkIn]` waiting for
backboardd.  **Fix:** `work/fix_user_migration.py --apply` replaces the one
shared bplist string `20H391` with `20H392` (both `LastSystemVersion` and
`previousBuildVersion`; same length, no catalog change).  Note: TWRP's toybox
`dd` truncates its output by default and fails on a block device with
`ftruncate: Invalid argument`, so block writes need `conv=notrunc,fsync`.
probe40 was reflashed on the fixed state as the control.

**Icons:** `/Applications` holds all 141 app bundles, the csstore has 140
`/Applications/*.app` paths, and `lsd`, `installd`, `installcoordinationd`,
`containermanagerd` are all running.  The sparse home screen comes from the
976-byte `IconState.plist` (Photos/App Store/Preferences + Photos widget; dock
Phone/Safari/SMS).  `DefaultIconState*.plist` in SpringBoard.app has logical
size 0 (HFS `decmpfs` is `#undef HFS_COMPRESSION` in the port), so a rebuild is
the only way to get the full default layout.  In TWRP the catalog file record
`/private/var/mobile/Library/SpringBoard/IconState.plist` was renamed in place
to `XconState.plist` (same-length UTF-16BE key, node 12648 at userdata byte
856,104,960; `work/rename_catalog_entry.py`, readback verified).  SpringBoard
should now create a fresh IconState on boot; reverse with
`--path .../XconState.plist --to IconState.plist --write` if it regresses.
`applicationState.db` pulls still look malformed (WAL/WAL-index not replayed),
so do not trust its tables from a raw dump.

**Next step:** probe46 is flashed and booting (2×A73+2×A53 on the proven
kernel).  If the GUI appears, the performance fallback is achieved; if it
stripes, the A73 `CPU_ON` path is the problem and 8 cores need different
work.  When CI `43302031409` (0127) is green, download `xnu-kernel`, build
probe47 = 0127 kernel + `work/boot-a10-probe40-adt.adt` (8 CPU, SMP) +
`cpus=8`, flash and test; if that fails, try `cpus=6` (A53s only:
`0x100-0x103`, `0x200`, `0x201`).  Then confirm the IconState rebuild, the
status bar and continue with `ignition_level=2`/preboot, the service chain
and Wi-Fi/BT/audio.

### >>> UPDATE 2026-11-11: probe35 census, patch 0120 (native 720x1560, /product, IOCoreSurfaceRoot) <<<

**probe35** (patch 0119, CI `43060901124` green, image
`dist/boot-a10-probe35.img`) ran with `sweetfb_stats=12 sweetfb_bar=1
a10bl=2 a10keys_hold_ms=0`; log in `work/sweetlog-probe35/`.
* The census is unambiguous: `SWEET FB: fit 1 stats 12 bar 1`, presented as
  `1170x2532`, then `SWEET FB: stats 3 1170x2532 nz 0/60816 sum 0 max
  00000000 clock 00000000 ... fc 1 fr 1` up to `fc 11`.  Fit copies run, the
  whole surface is zero: the compositor draws no pixels at all (this is not a
  three-point sampling artifact and not a copy/fit failure).
* `SWEET FB: swap 21 layer 0 surface 3 1170x2532 fmt 0x42475241 bpr 4864
  a 0,0 1170x2532 b 0,0 1170x2532` shows the b-rect is the full layer, and
  `SWEET SURF: backboardd trap 3` confirms IOSurfaceRoot is opened.
* `IOK backboardd: path IODeviceTree:/product -> none` repeats; the ADT had no
  `/product` at all.  Whether the green bar from `sweetfb_bar=1` was visible on
  the panel is still unanswered.

**0120** (branch `gui2`) implements the requested fixes:
* `SweetFramebuffer`: the logical size now defaults to the native panel
  (720x1560, 360x780 points @2x); `SWEET_FB_LOGICAL_W/H` and
  `sweetfb_native` are gone, `sweetfb_w/sweetfb_h` remain as overrides and
  `sweetfb_fit` still scales a full-screen layer.
* `SweetSurface`: `IOCoreSurfaceRoot::start()` calls
  `setName("IOCoreSurfaceRoot")` before `registerService()`; backboardd uses
  `IOServiceNameMatching()`, which compares the entry name, not the class.
* `tools/mkadt-a10.py`: `CANVAS_W/H = 720x1560`, `DISPLAY_SCALE = 2`; the
  rebuilt `dist/a10.adt` contains `disp0` canvas 720x1560 and display-scale 2.
* Real D22AP `/product`: `Firmware/all_flash/DeviceTree.d22ap.im4p` was pulled
  from the iPhone10,3 16.7.16 IPSW via `remotezip.py`, its payload is LZFSE
  (`bvx2`) and was unpacked with the Python `lzfse` module to
  `tools/research/d22ap.adt` (186,084 bytes).  `d22ap_product()` copies the 63
  real properties (product-name `iPhone X`, graphics-featureset-class
  `APPLE4`, artwork-scale-factor 3) and drops the `syscfg/*` placeholders.
  `dist/a10.adt` is now 12,980 bytes and has `/product`.
* `tools/make_patch_0120.py` generates
  `xnu/patches/0120-a10-native-canvas-surface-name.patch`; both the reverse
  check against the tree and a forward apply to a reconstructed post-0119
  tree pass.
* `tools/build_probe28.ps1` default cmdline no longer passes
  `sweetfb_w/h=1170x2532` or `sweetfb_fit`, and uses `a10bl=2`.
* CI run `43071522465` (gui2, commit `d338e11`) is **green**; 0120 applied and
  the A10 marker check passed.  Probe36 image
  `dist/boot-a10-probe36.img` (16,758,784 bytes, SHA256
  `FC670DB3...3ADB298`) was built with `sweetfb_stats=12 sweetfb_bar=1
  a10bl=2 a10keys_hold_ms=0` and flashed to `boot` from TWRP.
* Next: watch probe36 on the device (green bar, clock, wallpaper), then boot
  to TWRP, pull the log, and check the startup `presented as`, `nz`,
  `/product` lookups and `display-scale`.  If `nz` is still 0, investigate the
  CoreAnimation renderer selection (`IOAcceleratorES`, `CA_*` preferences);
  sweet renders without a GPU through `CA::OGL::SWContext`, so the missing
  accelerator is a symptom, not proof.  Adding `/product` may also require
  clearing the MobileGestalt disk cache (keyed by build + UUID).

**2026-11-11, probe27 flashed - waiting for the on-device result.** Branch
`gui2` (commit `859a2c2`, from `gui`/`07107c0`) adds patch `0113`, which was
missing from every earlier boot: `a10_touch.c` now power-cycles `tsp_ldo_en`
(GPG2-1, 30 ms off / 150 ms on), sets GPC2 pull-ups, validates the `53 45 7A
70 00` ID, retries after SW_RESET and reports normalised 0..65535 coordinates
through `sweet_hid_touch_abs()` (so the driver no longer depends on the
logical display size). `a10_battery.c` is rewritten: it opens the PERI QCH
gates and PCLK gates for I2C0/1/4, muxes gpp1/gpp4, reproduces the Linux
`s3c24xx_i2c` byte sequence (IRQEN|ACKEN, pending held across a repeated
START, 20 ms timeouts), probes the divider by address ACK (LM3632 may be
write-only), keeps the charger path alive when the gauge is missing and
initialises LM3632. `SweetFramebuffer` calls `a10_backlight_set()` on
`RequestPowerChange`, so display off should cut the LCD backlight.

* CI run `43014681779` (gui2) is **green**; the workflow now has 0113 markers
  and printed all of them `ok`. Kernel artifact
  `ci/xnu-kernel-43014681779/kernel.development.sweet`, SHA256
  `E5DFD92B...6311C1B`. Probe27 boot image
  `dist/boot-a10-probe27.img` (16,738,304 bytes), SHA256
  `0125846B...0A0B627`; flashed to `boot` from TWRP and rebooted.
* probe27 cmdline: `debug=0xc serial=3 cpus=2 keepsyms=1 -noprogress
  wdt=-1 rd=emmcroot0 emmcroot=userdata emmcw=1 rootrw=0
  wdt_test=no_user_checkin launchd_unsecure_cache=1
  unentitled_ios_sim_launch=1 a10battery=1 ignition_level=1 sweetlog=1
  sweetfb_noconsole=1 sweetfb_hz=30 sweetfb_w=1170 sweetfb_h=2532
  sweetfb_fit=1 a10touch_debug=1`.
* What probe27 must answer: touch across the whole panel, black (not red)
  status-bar clock, wallpaper, keys including the iOS power menu, charging
  indicator, and display off cutting the backlight. Boot back into TWRP
  afterwards and pull the persistent log: grep `A10 TOUCH:` (LDO/ID/status,
  heartbeat) and `A10 BATTERY:` (qch/gate, divider, acked/did not respond,
  LM3632).
* Note: `work/sweetlog-probe27` currently holds a byte-identical copy of the
  probe26 log, not a real probe27 run.
* **probe27 on-device result (2026-11-11):** the kernel boots (the persistent
  log shows backboardd/SpringBoard, touch events and the I2C/LM3632 init),
  but the panel is black from power-on; it goes dark later and Power does not
  wake it.  The log has no `SWEET FB: display off` and no
  `A10 BATTERY: backlight off`, so backboardd never requested display off.
  Frames are presented (`frame 4/7`, 2500 swaps), so the framebuffer path is
  alive; the LM3632 init sequence is the prime suspect (the stock resume table
  is written while the bootloader-initialised panel is already on).
* **probe28** (branch `gui2` commit `0b4bf43`, patch `0114`, CI run
  `43026346488`) adds `a10bl=0` (leave the LM3632 completely untouched) and
  `sweetfb_test=1` (fill the panel white once and ignore userland frames).
  This separates "panel/backlight hardware off" from "compositor presents
  black pixels".  `a10bl=2` writes only 0x04/0x05 for a later minimal test.
* **probe28/29 result (2026-11-11):** both `a10bl=0` and `a10bl=2` show the
  white test pattern.  The stock LM3632 table blackens a working panel; the
  enable/brightness registers 0x04=0x07 and 0x05=0xFF alone are safe.
  `a10bl=2` therefore is the mode to keep.
* **probe30** (CI `43031717617`, `sweetfb_test=1 sweetfb_blink=4
  a10keys_hold_ms=0`) blinks white/dark every 4 s on the device: 0x05 really
  controls the panel backlight.  Kernel-side blink is the reliable way to
  test the LM3632 without iOS.
* **probe31/32/33 result:** the normal GUI is still black although the
  backlight is on.  probe32 (`a10bl=0`) and probe33 (native 720x1560) show the
  same, so neither the LM3632 writes nor the 1170x2532 fit path is the cause.
  Boot is slow: the backlight only comes on after several minutes
  (`SWEET FB: display on` at log offset 166719 in probe31's second run).
  After that SpringBoard presents a full-screen 1170x2532 layer
  (`swap 27/33 layer 0 surface 3 ... bpr 4864`), but only a few frames and
  no `SWEET FB: 2500 swaps` heartbeat: the compositor goes idle with a black
  surface, or the surface itself is black.
* **probe34/34b result (patch 0118, CI `43040175080` green, image
  `dist/boot-a10-probe34.img`):** the pixels are read from the surface and the
  three sampled points are zero: `SWEET FB: pix id 3/5 1170x2532 bpr 4864
  off 0 len 12316672 px 00000000 00000000 00000000`.  probe34b (the same boot
  after ~30 minutes, `work/sweetlog-probe34b/`) reaches sampler sample 22,
  has only ~46 swaps, `SWEET FB: display on` once and no `display off` and no
  `backlight off`.  backboardd keeps matching `IOAcceleratorES` /
  `IOAcceleratorESLegacy` -> none and `IODeviceTree:/product` -> none;
  SpringBoard logs only harmless CATransformLayer warnings.  So the panel copy
  path is not the problem: the surface that SpringBoard/backboardd present
  really contains no pixels (the compositor's renderer is producing nothing).
* **0119** adds `sweetfb_stats=N` (nonzero-pixel census over the whole
  presented surface, plus the layer b-rect, fit state and fit copy/reject
  counters) and `sweetfb_bar=1` (paint 24 green rows at the top of the panel
  after every copy).  A green bar with a black UI proves the copy works while
  the surface is black; a visible census tells whether any of the UI was
  rendered.
* **probe31 first run** had `A10 BATTERY: backlight mode 2` and no
  `backlight off`, yet the panel was dark until `display on`; the backlight
  was switched off implicitly by the bootloader/panel state before XNU's
  `a10_backlight_set(1)` at display-on.
* **0117** changes the default of `a10keys_hold_ms` to 0: a long Power press
  now reaches iOS (standard "slide to power off" sheet).  The forced SoC
  shutdown remains available with `a10keys_hold_ms=3000`.

The A10 bring-up lives in `<local ios-a10 work tree>`; its consolidated handoff is
**`<local ios-a10 work tree>\STATUS.md`** (read it first). This repo is the build
source + CI for it (`a10` branch, pushed to `https://github.com/Salomin297/ios-a10`).

**State (2026-11-09, root image verified, waiting for the microSD): the eMMC
root path works.** Probe15 selected `emmcroot0` / GPT `userdata` (`bdev=1,0`)
with no `pmap_ttne` panic, then failed where expected:
`hfs_validateHFSPlusVolumeHeader: unknown volume signature: 20` and
`hfs_mountfs returned error=22` — `userdata` is not HFS+ yet. Photo:
`<local ios-a10 work tree>\dist\probe15_emmcroot.jpg`. The new 20 GiB HFSX image
with data-volume tweaks is built, downloaded and SHA256-verified; writing it
into `userdata` needs the microSD and explicit user confirmation.

* probe15 kernel CI run `42490085753` (commit `0a5cef1`); ZIP
  `a10_probe15.zip` sha256 `B61967E6...F41E6`, rollback
  `a10_restore_boot.zip` sha256 `21B5DD5A...13556` (extended to probe17).
* Patch `0095` reserves 32 MiB of low-globals VA under
  `ARM64_BOARD_CONFIG_SWEET` for the early framebuffer alias; this fixed the
  probe14 `pmap_ttne` collision.
* Root image: `tools/mkiosroot-staged.sh` is now macOS-native (`hdiutil`,
  `newfs_hfs -s -J`, `rsync -aH --numeric-ids`), copies the APFS volume roots
  directly, hardlinks the dyld cache/cryptex fallbacks, adds logd markers and
  the keybag. `root.yml` builds a **20 GiB** image on `macos-15-arm64`, verifies
  ownership as root, gzips it and splits it into 2 GiB parts for the FAT32
  microSD.
* Root build run `42495934001` (commit `01eb781`), artifact `ios-root` id
  `13624355897` (6,021,319,162 bytes) was downloaded and verified, but it has
  **no data-volume tweaks** and is superseded; the local copy was deleted.
* **New root build `42630593621` (commit `cab3fd6`) is green** (build, verify,
  compress/split, upload). Artifact `ios-root` id `13682161790`:
  zip 6,021,622,129 bytes, sha256 `9CA19060...4FDA4` (matches the GitHub
  digest); downloaded to `%TEMP%\opencode\ios-root.zip`.
  Parts verified against `SHA256SUMS`:
  `part000` 2,147,483,648 `ca05e1ea...a632555a`,
  `part001` 2,147,483,648 `abde9a98...0ac61c42`,
  `part002` 1,726,653,778 `2a91e188...a39ffd31`; gzip total 6,021,621,074,
  `SHA256SUMS` 431 bytes.
  Build log: the OS volume already has `/private/var/mobile` (501:501) and
  `Library/Preferences`; `/etc/master.passwd` has `root` and `mobile`;
  `db/dslocal` was absent and the tweak created the empty
  `nodes/Default/{users,groups,config}` skeleton. Tweaks: launchd.plist
  7 `_PanicOnCrash` renamed + 2 CommCenter jobs removed; migration/springboard/
  backboardd/.GlobalPreferences/purplebuddy prefs written; `mobile` and
  `Library/Preferences` are 501:501 0755. No `mobileactivationd` container in
  the image, so the data ark was skipped (activation relies on the ADT
  Hactivation branch; a container can be added later).
* Probe16 (`dist/a10_probe16.zip`, 6,050,466 bytes) adds
  `emmcw=1 rootrw=1 ignition_level=1 ...` so the root mounts read-write and
  launchd starts after the write. Boot SHA256 `110846EB...245B946`. This is the
  baseline kernel (no 0096/0097).
* Patches `0096` (GPIO keys: GPA1.7/5/6 polled at 20 ms -> `sweet_hid_key`) and
  `0097` (`a10_battery.c`: read-only S2MU005 RVBAT/RSOC/RCUR over I2C3 plus
  charger STATUS0 over I2C4, enabled by `a10battery=1`). Final commit `f8c64f0`;
  **CI run `42508747184` succeeded** and printed all six A10 markers OK
  (0090/0093/0096/0097). Kernel artifact
  `ci/xnu-kernel-42508747184/kernel.development.sweet`, SHA256
  `28912DEC...916DB1`.
* **Probe17 built** from that kernel with the probe16 cmdline plus
  `a10battery=1`: `dist/a10_probe17.zip` (6,052,610 bytes) SHA256
  `B3EFEEB8...FA8D8DA`, boot image `78A0FB87...31689F`, payload
  `7377D1DA...C33C2`. Keys are on by default (`a10keys=0` disables).
* Root image tweaks now run inside `tools/mkiosroot-staged.sh`: new
  `sweet-root-tweaks.py` `data_volume()` creates the data-volume skeleton
  (mobile home/preferences, containers roots, tmp/run/keybags) before the
  mounted image is detached; it also sets `SBDisableAutoDim` /
  `SBDontDimOrLockOnAC` / `SBDisableIdleSleep` and the CoreAnimation
  `CAEnable*Compression=false` prefs, matching UniXNU's Data seed. The CI image
  from `42495934001` did **not** contain any of these tweaks.
* `docs/A10_FORECAST.ru.md` records the first-boot forecast: HFSX mount 95 %,
  launchd 80 %, SpringBoard start 50 %, first GUI 35 %, touch 0 %; GPU via Mali
  is impossible and not needed for the CPU-composited GUI.
* Open display issue: mkadt-a10 sets `/chosen/display-scale=2`, while
  SweetFramebuffer presents 1125x2436 and center-crops the real 720x1600 panel
  (36 % of the width lost; logical size becomes 562x1218 pt instead of
  iPhone-X 375x812). After SpringBoard starts, either test
  `sweetfb_native=1` (720x1600 @2x, possible compatibility bar) or add a
  downscale 1125x2436 -> 720x1559 (fit width, ~20 px bars top/bottom).
* `dist/a10_write_root.zip` (1959 bytes, sha256 `55C38214...1DECE897`) runs in
  TWRP, checks part names and that part000/part001 are exactly 2 GiB and the
  last part is non-empty (part002 size is not hardcoded), `gzip -t`, refuses
  parts on internal storage, streams
  `cat parts | gzip -dc > /dev/block/by-name/userdata`, then checks the HFSX
  signature `HX` at offset 1024. **Writing the image into `userdata` is
  destructive and still needs explicit user confirmation.**

**Next action:** insert the microSD (FAT32) and report its drive letter.
`tools/stage_root_to_sd.py --zip
%TEMP%\opencode\ios-root.zip --dest <card> --copy
dist\a10_write_root.zip dist\a10_probe16.zip dist\a10_probe17.zip
dist\a10_restore_boot.zip` extracts the parts straight to `<card>\ios-root`
(part list/sizes from `SHA256SUMS`) and verifies SHA256 on the card. Then, with
explicit user confirmation, flash `a10_write_root.zip` in TWRP (erases
`userdata`, streams 20 GiB, checks `HX`), then `a10_probe16.zip` (baseline) and
photograph the screen. Afterwards flash `a10_probe17.zip` to exercise
keys/battery.

**Brief history:** probe11 fixed the ARMv8.1 LSE `ldadd` panic (0 LSE in the
kernel) but stopped in `kperf_init_early()` because `SweetCPU` did not match
the A10 `arm,cortex-a53` node; probe12 added that personality and then hit the
GICv2 self-SGI filter bug; probe13 fixed it (`GICD_SGIR_FILTER_SELF` = `2<<24`)
and closed M2 through `bsd_init`/`kminit`; probe14 reached the eMMC root and
panicked in `pmap_ttne` (VA collision); probe15 closed that with `0095`.

## Agent handoff / active work (2026-10-15, latest)

### >>> UPDATE 2026-10-18 (read first, then the 10-17 handoff below) <<<

**STATE at end of 2026-10-18 (evening):**
- On the phone: userdata = **image v15** (`/run/media/dipa/android/ios-sweet-ipsw/ios16-root-20H392-v15.img/.simg`; = v14 + `/private/var/preferences/SystemConfiguration/preferences.plist` with one network service "USB Ethernet": Interface DeviceName ue0 Type Ethernet, IPv4 Manual 192.168.7.2/24 router 192.168.7.1, DNS 1.1.1.1 8.8.8.8, set "Automatic" as CurrentSet). Fallback image v14 (v12/v13 deleted).
- Kernels: **0078** = all 8 cores (`cpus=8`, cpu6/7 = A76, homogeneous SMP; mkadt now emits 8 CPU nodes; ADT `shim/out/sweet-0078hi.adt`); **0079** = display off/on via IOMFB selector 12 kern_RequestPowerChange(state) (fade over 6 vsyncs, then black; verified: power button gives "SWEET FB: display off/on"); **0080** = `SWEET NET: <proc> route add/delete/change ...` and `... add/delete address ...` trace (built, `shim/out/shim-boot-0080s.img`, NOT booted yet).
- **Internet over USB: not working yet.** Host side is ready (temporary iptables: FORWARD accept for 192.168.7.0/24 + MASQUERADE, comment "ios-sweet"; lost on host reboot). With v15 the phone sent no DNS and no outbound traffic (only mDNS/ARP) -> configd probably did not apply the service (or did, without default route/DNS). Next: boot 0080s on v15, watch `SWEET NET` lines (does configd add 192.168.7.2 / default route on ue0?). If configd ignores ue0 (not an IOKit IONetworkInterface; configd 1241.140.6 source in `research/configd-1241`, SCNetworkInterface createInterface needs IONetworkInterface -> controller (IOMACAddress, SelfNamed) -> bus), add IOKit stand-ins and/or rename the ifnet to en*.
- Live log listener (`nc -ukl 5140`) may still be running, writing `logs/live-0078s.txt`.

**LIVE LOG over USB (0077, boot 0077s): no more recovery round-trips.** Boot an image with `sweetusb=2`, run `tools/sweet-usbnet.sh logs/live-NAME.txt` on the PC: it waits for the phone's CDC-ECM interface, sets 192.168.7.1/24 (sudo) and prints/saves the kernel console the phone streams every 100 ms as UDP to 192.168.7.1:5140 (starts with the last 64 KiB). `ping 192.168.7.2` checks the link. Current image: `shim/out/shim-boot-0077s.img` (kernel 0077, ADT sweet-0069hi, cpus=6, sweetfb_noconsole=1, sweetfb_hz=30, sweetusb=2). The recovery pull (`tools/sweet-log-pull.sh`) is still the way after a panic/hang before USB comes up.

**🎉 USB networking works (boot 0076s, 18:24 local): `ping 192.168.7.2` from the PC answers in ~1 ms, 0 % loss (200-packet burst, 1500-byte frames, 512/1024-byte frames).** 0075: CDC-ECM function (bulk 0x81/0x01, interrupt 0x82 NETWORK_CONNECTION; host MAC 02:00:5e:77:ee:01) + kernel ethernet ifnet `ue0` (legacy output, header strip like if_fake) with 192.168.7.2/24 set from the kernel (proto_plumb + SIOCAIFADDR on an in-kernel socket). 0076: received frames into one cluster mbuf (mbuf_allocpacket gave a first mbuf of length 0 -> panic "Failed mbuf validity check: len -14"). Host side (Linux cdc_ether, interface `enp0s20f0u3u1`): `nmcli dev set IF managed no; sudo ip addr add 192.168.7.1/24 dev IF; sudo ip link set IF up`. Boot image `shim/out/shim-boot-0076s.img` (`sweetusb=2`). iOS itself does not see ue0 yet (configd needs an IONetworkInterface in IOKit).

**USB device mode works (boot 0074s, 17:45 local): the host enumerates the phone at high speed as `1209:0001 ios-sweet "Sweet iOS (USB bring-up)"`.** 0072 read-only probe: ABL leaves the USB30_PRIM GDSC and all 7 USB clocks on, DWC3 v3.20a (GSNPSID 0x5533320a) in device mode (GCTL 0x00112000), halted (DCTL RUN_STOP 0, DSTS 0x00d3de04), event buffer still at ABL's 0xfdfc8000, QUSB2 PHY alive. 0073 (`sweetusb=2`): DCTL soft reset, own event buffer (polled, interrupt masked), ep0 DEPSTARTCFG/SETEPCONFIG/SETTRANSFRESOURCE, setup TRB, RUN_STOP; control-transfer state machine as Linux ep0.c; descriptors: vendor class, no data endpoints. It ran but no event came: **0074** forces the VBUS session in the Qualcomm wrapper (QSCRATCH 0xa6f8800: HS_PHY_CTRL |= UTMI_OTG_VBUS_VALID(20)|SW_SESSVLD_SEL(28), SS_PHY_CTRL |= LANE0_PWR_PRESENT(24), as Linux dwc3_qcom_vbus_override_enable) -> connect + enumeration. Image `shim/out/shim-boot-0074s.img`. Black Phone app: main thread waits in -[VMVoicemailManager fetchAccounts] (sync XPC; voicemail needs the modem).

**Navigation works (boot 0071s on v14, log `logs/boot-0071s.txt`):** swipe up from the bottom edge returns to the home screen; app switcher works. Two fixes: **0070** pid_hibernate (syscall 435 was nosys on the macOS config -> SIGSYS killed SpringBoard in -[SBToAppsWorkspaceTransaction _didComplete] when an app left the foreground; the only CONFIG_EMBEDDED-only entry in syscalls.master); **0071** touches starting within 48 px of an edge carry kIOHIDDigitizerEventFromEdgeTip (UIKit `_UIEventHIDTouchEdgeTypeForHIDEvent` reads the digitizer EventMask 0xb0007 bits 0x800/0x1000/0x2000/0x40000). Diagnosed, not fixed: Settings (Preferences) SIGTRAP in PodcastsUI func_1cdc47c58: force-unwrap of `URL.volumeTotalCapacity` (nil on our HFS+ root). Phone/Photos/Messages show black (MobilePhone launches, no crash) - next: stack samples via boot-arg `sweetsample=MobilePhone,MobileSlideShow,MobileSMS,SpringBoard` (image `shim/out/shim-boot-0071s.img`).

**🎉🎉 MILESTONE 2026-10-18 ~15:30 local: iOS 16.7 SPRINGBOARD HOME SCREEN ON THE PHONE** (boot `shim/out/shim-boot-0069s.img` = kernel 0069 + ADT `shim/out/sweet-0069hi.adt`, image **v14**; log `logs/boot-0069s-v14-HOMESCREEN.txt`). Home screen with a few apps, Settings opens, Control Center / lock screen / notification center work, touch + buttons work, 6 A55 cores (`cpus=6`), `sweetfb_noconsole=1 sweetfb_hz=30`. Known issue: cannot leave Settings (home gesture / AssistiveTouch home do nothing) - to investigate.
What it took today (in order): 0058 HID services (Apple IOHIDFamily-1915 user client), 0059 iPhone X identity (hw.product etc.), 0060 SPMI keys + GENI touch, 0061 1125x2436 presented display, 0062 RPMh L11C touch power + IOPMPowerSource battery, 0063 GENI FIFO packing (Goodix GT9896), 0064 PRIV_WORK_INTERVAL grant (SpringBoard "Failed to create work interval"), 0065 SMP via PSCI (6 A55), 0066 crash map regions, 0067 console mute without cons_ops write, 0068 IOSurface lookup of an already-mapped surface returns base -1 (backboardd snapshot crash), 0069 UFS log flush 10 s. Image v13: CommCenter removed from launchd.plist, BKNoWatchdogs. **Image v14** = v13 + Setup skipped (`/var/mobile/Library/Preferences/com.apple.purplebuddy.plist` SetupDone/SetupFinishedAllSteps true, SetupVersion 11, daemonizeNeedsToRun false; purplebuddy.notbackedup mini-buddy flags false; managedconfiguration.notbackedup LockdownActivationIndicatesCloudConfigurationAvailable false; springboard MCForceShowCloudConfigurationUI false) + mobileactivationd data ark seeded (`/private/var/containers/Data/System/D90C94C4-F94E-4FCF-8A28-A93BE3846D8E/Library/internal/data_ark.plist`, -ActivationState Activated etc.) + MediaToolbox D22/D221/Default SubServerConfiguration StartRecorderServer=false (mediaserverd crash loop: portrait-filter prewarm called NULL GL). **Activation:** ADT /chosen certificate-production-status 0, effective-production-status-ap 0, certificate-security-mode 1, effective-security-mode-sep 1 -> mobileactivationd's native Hactivation branch (Codex `codex/activation/report.md`; alternative 4-byte daemon patch documented there). Fallback image v13; v12 deleted.

**🎉 TOUCH WORKS (boot 0063u on image v13, 2026-10-18 ~13:15 local):** tapping (i) on Setup's Hello opens the device-info sheet; swipe-up is recognised (spinner, then back to Hello - under investigation). Chain: RPMh L11C vote (0062, `bsd/dev/sweet_rpmh.c`) -> GT9896 @0x5d on GENI SE7 (0063 fixed FIFO packing: register address went out byte-swapped) -> sweet_hid_touch -> SweetHIDTouch -> backboardd. Battery icon OK (0062 SweetBattery IOPMPowerSource, static 100 %). **Image v13** (= v12 + CommCenter jobs removed from launchd.plist + `BKNoWatchdogs`=true and `FBLaunchWatchdogExceptions{com.apple.purplebuddy:100}` in /var/mobile/Library/Preferences/com.apple.springboard.plist): Setup no longer killed by the scene-create watchdog (it blocked in CoreTelephony getSubscriptionInfo -> CommCenter, Codex `codex/setup/report.md`; that report also lists how to skip Setup: SetupDone/SetupFinishedAllSteps/SetupVersion=11 in com.apple.purplebuddy.plist + activation check). v9 deleted, fallback = v12. Input latency ~1 min with 1 CPU -> Codex task 11 = SMP via PSCI (`codex/smp/`).

**INPUT WORKS (boot 0060u on a freshly flashed v12, log `logs/boot-0060u.txt`):** power, volume up, volume down reach iOS (PMIC -> sweet_keys.c -> SweetHIDButtons -> backboardd). Power locks/unlocks (screen "off" shows the kernel console because the panel never really turns off). **Device identity fixed: iPhone X** (home indicator, Face-ID-style Setup). Earlier test (0059u, `sweethidtest=15` fake Home presses) advanced Setup from Hello to the language list.
- **0058** HID: `iokit/Kernel/arm/hid/`: IOHIDEventServiceUserClient + IOHIDEventServiceQueue + IOHIDEvent compiled UNCHANGED from Apple IOHIDFamily-1915.140.3 (= exact version of the iOS 16.7 IOHIDLib, clone in `research/iohid-1915`) over our minimal IOHIDEventService (SweetHID.cpp: SweetHIDButtons consumer page 0x0C power 0x30 / vol 0xE9/0xEA / menu 0x40; SweetHIDTouch digitizer collections). C hooks `sweet_hid_key(key, down)` (0 power, 1 vol+, 2 vol-, 3 home) and `sweet_hid_touch(finger, down, x, y)`. HID logs go to IOLog. Boot-arg `sweethidtest=N` = fake Home press every N s.
- **0059** identity: hw.machine/hw.model/hw.target/hw.product from the ADT (macOS-config kernel used to answer "iPad8,6"/"Redmi Note 10 Pro"). mkadt: root compatible `D22AP|iPhone10,3|xiaomi,sweet|...`, model iPhone10,3, target-type D22, `/product` copied from the real D22AP device tree (`research/ipsw-x/d22ap.adt`, extracted from the IPSW, NOT in git), `/buttons home-button-type 2`. Codex report `codex/mg/report.md`: MG ProductType = sysctl **hw.product** (unrecognized -> iPod), HWModelStr = hw.target, HomeButtonType = `/buttons/home-button-type`; disk cache `/private/var/containers/Shared/SystemGroup/systemgroup.com.apple.mobilegestaltcache/Library/Caches/com.apple.MobileGestalt.plist` (keyed by build + UUID only -> stale iPod answers survived; reflashed clean v12 to clear it).
- **0060** drivers by Codex (`codex/input/hw-report.md`): `bsd/dev/sweet_keys.c` (SPMI arbiter v5 observer reads, PON 0x810 bits KPDPWR/RESIN SID0, PM6150L GPIO2 SID4 0xc110; works), `bsd/dev/sweet_touch.c` (GENI SE7 I2C @0xa84000, starts 45 s after boot). Touch result: SE7 fw ok (proto 3) but **0x5d and 0x38 both time out -> touch IC unpowered** (L11C LDO needs an RPMh vote). Codex task 8 = RPMh client (`codex/rpmh/`), task 7 = battery (`codex/battery/`).
- **0061** (CI 39117078444): red status bar "rdar:45025538" = UIKit "No status bar visual provider for screen" (360x800 pt is no real iPhone). AppleCLCD now presents **1125x2436** (iPhone X) and shows the centered 1080x2400; touch mapped the same; ADT canvas 1125x2436. `sweetfb_native=1` reverts.
- Images: `shim/out/shim-boot-0060b.img` (0060 + /buttons ADT `sweet-0060hi.adt`). Next: 0061 image with ADT from current mkadt.

### >>> HANDOFF 2026-10-17 late (read this first) <<<

**STATE: iOS 16.7 Setup.app "Hello" screen is ON THE PHONE** (boot `shim/out/shim-boot-0057u.img` on image v12). Photo `/run/media/dipa/android/ios-sweet-work/MILESTONE-setup-hello-2026-10-17.jpg`. SpringBoard + backboardd + Setup run; nothing crashes in the GUI path. Remaining crash/relaunch loops: installcoordinationd (should be fixed by 0057, unverified), mediaserverd (VirtualAudio removed in v12, unverified), mobileactivationd (~100/boot, not analysed), bluetoothd + fairplayd.H2 relaunch constantly (no hardware).

**What is on the phone now:** userdata = image **v12** (`/run/media/dipa/android/ios-sweet-ipsw/ios16-root-20H392-v12.img` + `.simg` + `.sha256`; v9 kept as fallback, v8/v10/v11 deleted or superseded). Kernel **0057** (`xnu/out-0057`, CI `39067532732`). ADT **`shim/out/sweet-0057hi.adt`** (QEMU twin `research/q0057-hi.adt`). Boot image **`shim/out/shim-boot-0057u.img`**. Boot args: `debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam -noprogress rd=ufsroot0 unentitled_ios_sim_launch=1 ignition_level=1 wdt_test=no_user_checkin ufsrw=1 rootrw=1 launchd_unsecure_cache=1 wdt=-1`.

**Build a phone image** (kernel K, ADT A): `python3 tools/mkpayload.py $K $A shim/out/payload-X.bin --cmdline "$B" && (cd shim && ./build.sh ../shim/out/payload-X.bin && cp out/shim-boot.img out/shim-boot-X.img)` then check `python3 tools/unpack_bootv2.py shim/out/shim-boot-X.img shim/out/check-X && cmp shim/out/check-X/ramdisk shim/out/payload-X.bin`. QEMU smoke test: `python3 tools/mkpayload.py $K research/q0057-hi.adt $S/csq/payloadX.bin --ramdisk $S/csq/root-fork.img --cmdline "debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam -noprogress rd=md0"` + `PATH=~/swift/usr/bin:$PATH python3 tools/qemu-sweet.py ... --secs 40 --kernel $K --fail-on-panic` (S = scratchpad; root-fork.img lives in the session scratchpad csq/ dir and may be gone in a new session).

**Kernel workflow:** edit `research/bt28/xnu/...` (keep the pre-edit copy in `research/preNNNN/`), syntax check `python3 tools/xnu-cc.py research/run28.log research/bt28 <file>`, make `xnu/patches/NNNN-*.patch` with `diff -u pre bt28 | sed` path rewrite, add new/changed files to `research/check-patch-order.py` list, run it (must say applied + MATCH), commit + push -> GitHub Actions `xnu` builds (~8 min) -> `gh run download <id> -R dipa-studio/ios-sweet -n xnu-kernel -D xnu/out-NNNN`. **Repo is PUBLIC since 2026-10-17** (private macOS runner minutes ran out: "recent account payments have failed"); public = free runners. Commit trailer: only `Co-Authored-By: dipa-studio <183933817+dipa-studio@users.noreply.github.com>`.

**Phone workflow (user does buttons, Claude runs commands):**
- Boot test kernel: phone in fastboot -> `fastboot boot shim/out/shim-boot-X.img`. NEVER `fastboot getvar`.
- **Read logs WITHOUT filming:** after a test the user holds Power+VolDown -> fastboot -> `fastboot boot recovery/recovery.img` (OrangeFox, temp) -> wait for `adb shell true` -> `tools/sweet-log-pull.sh /run/media/dipa/android/ios-sweet-work/logs/<name>.txt` (reads the 4 MiB console ring the kernel keeps in the last 1025 blocks of userdata; patch 0047). Then `adb reboot bootloader` brings the phone back to fastboot without the user.
- **Flash a root image:** `fastboot flash -S 512M userdata <img>.simg` (7 min, 25 chunks). After a big flash the Xiaomi ABL fastboot hangs: next `fastboot boot` stalls at "Sending" -> the USER must re-enter fastboot by hand (Power+VolDown). Do not retry commands against the hung ABL. A flash right after `adb reboot bootloader` once failed on chunk 1 (USB protocol error): just retry. User must NOT unplug during flash (once interrupted at 25/25 -> reflash).
- **Edit the phone root without reflashing (same-length only):** find the file's raw offset in the local image (it is one extent; search the image for its first 4 KiB), compare with `adb exec-out dd if=/dev/block/sda34 ...`, then `adb push` changed 4 KiB blocks and `dd of=/dev/block/sda34 seek=... conv=notrunc,fsync`, read back. Recovery kernel has no hfsplus.
- **Pull the whole phone root** (12 min): `adb exec-out "dd if=/dev/block/sda34 bs=1048576 count=16384" > img`; mount ro with udisksctl or `sudo mount -t hfsplus -o loop,ro`. To write into a pulled image: `sudo fsck.hfsplus -fy` first (volume is never cleanly unmounted -> Linux mounts ro even with -o force), then `sudo mount -t hfsplus -o loop,force`.
- Making images: copy latest img with `cp --sparse=always`, mount rw with force, change, `sync; umount`, `sha256sum`, `img2simg`. Keep only the latest image + one fallback on the SSD (/home is ~98% full; big work files live in `/run/media/dipa/android/ios-sweet-work/`, old kernels/images archived in `.../ios-sweet-work/archive/`).

**Diagnostics built into the kernel (all SWEET-only):** persistent console log (0047, boot-arg sweetlog=0 off; flush every ~1 s); `|name| text` copies of /dev/null writes for processes in `sweetnull` (default backboardd,SpringBoard; 0048); `IOK name:` IOKit lookup/open trace for `sweetiolog` (default backboardd,SpringBoard; 0049/0054, 400 lines max); `SWEET Sandbox: proc op N` (0050); `STR ...` heap text dump on SIGABRT/SIGTRAP for `sweetscan` (default backboardd,SpringBoard; 0051/0053) - this is how NSException/BSAssert reasons were found; `SMP name tN pc .. bt ..` user stack sampler for `sweetsample` (default SpringBoard,backboardd; first at 90 s then every 120 s, 40 samples, 16 frames; 0054/0055); `SWEET FB: N swaps` every 1000 swaps; `CRASH name ...` crash reports (0043/0044). Symbolicate cache addresses with `ipsw dyld a2s research/dsc/dyld_shared_cache_arm64 <addr - slide>`; main-binary addresses: addr - mh + 0x100000000.

**Patches added today (0046-0057, all CI-built):** 0046 IOSurface (IOCoreSurfaceRoot) + IOMobileFramebuffer (AppleCLCD on /arm-io/disp0) + arm-io nubs; 0047 persistent log; 0048 /dev/null tee; 0049 IOKit trace; 0050 permissive "Sandbox" MAC policy; 0051/0053 heap text on crash; 0052 RENAME_SWAP via exchangedata on HFS; 0054/0055 sampler, swap counter, AKS selectors 35 (extended device state = 17) and 101; 0056 panel copy from the vsync timer at 10 Hz (sweetfb_hz) instead of every swap; 0057 no config_ext_resolver (ACL group entries resolve without memberd). ADT (tools/mkadt.py): /arm-io/disp0, /chosen/display-scale 3, /chosen/unique-chip-id (synthetic 0x5357454554000001) + chip-id 0x8015 -> IOPlatformUUID A9683613-3704-53F2-95D0-98A8FB574E78. Image v9-v12: /private/var/containers/{Bundle,Data/System,Shared/SystemGroup,Temp}; launchd.plist StandardOut/ErrorPath renamed to ...PatX (pointing jobs at /dev/console stops them launching: EACCES); v12: LastSystemVersion=20H392 in plain /var/mobile/Library/Preferences/com.apple.migration.plist (stops the 1-hour data migration that ran every boot), VirtualAudio.plugin moved to /Library/Audio/Plug-Ins/HAL.disabled/.

**Codex helper** (`codex exec --skip-git-repo-check -m gpt-6.1-sol -c model_reasoning_effort=high -s workspace-write -C /run/media/dipa/android/ios-sweet-work/codex -o OUT "$(cat task.md)" < /dev/null`, run detached with setsid nohup; config already defaults to gpt-6.1-sol high). Reports in `/run/media/dipa/android/ios-sweet-work/codex/`: mediaserverd-report.md, installcoordinationd-report.md (-> 0057), ufs-performance.md (ranked UFS speed plan), **ufs/0058-sweet-ufs-faster.patch** (READY, not yet applied: ufslogsecs default 10 s log flush batching, optional ufscache=1 directional cache ops, optional ufswait=1 spin-then-sleep; syntax-checked, host-stub verified; see ufs/README.md). Apply it as patch 0058 after review.

**Claude safety-classifier note:** several messages about QuartzCore renderer selection / writing an HFS reader tool were cut off by an automatic classifier (false positives, user agrees). Keep those topics short or let them be; they are not blockers now (rendering already works).

**NEXT STEPS (in order):**
1. **Input** (Setup stuck on Hello): touch + power + volume as IOHIDEventService/IOHIDDevice services backboardd matches (log shows backboardd matching IOHIDDevice with DeviceUsagePairs and IOService with HIDServiceSupport=true). Phone hardware: Goodix/Focaltech touch over I2C/SPI (check live DT `dtb/`), buttons via PMIC (pon) and GPIO keys. Start with a fake HID service (e.g. power button via a timer or boot-arg) to learn the ABI, then real drivers.
2. **Device identity**: MobileGestalt reports iPod + Home button. Add /product node / product-type (iPhone10,3, D22AP), device class iPhone, home-button-less (Face ID) properties in mkadt; find exact MG keys (MGIOMFBSupport.c, `IODeviceTree:/product` lookups seen in backboardd trace).
3. **Battery**: AppleSmartBattery/IOPMPowerSource style service (status bar shows empty red battery).
4. Apply Codex 0058 (UFS speed), consider cpus>1, check whether installcoordinationd/mediaserverd loops are gone, analyse mobileactivationd.
5. Hide kernel console over the GUI when not debugging: boot-arg sweetfb_noconsole=1 (but then panics are not on screen).

- **🎉 MILESTONE: iOS GUI ON THE PHONE - Setup.app "Hello" screen (2026-10-17 ~21:30 UTC, boot 0057u on image v12).** Photo: `/run/media/dipa/android/ios-sweet-work/MILESTONE-setup-hello-2026-10-17.jpg` (animated "dobar d(an)" hello lettering, status bar "iPod" + battery icon, bottom "Pritisnite Home za otvaranje" = "Press Home to open" (locale hr), (i) button). Rendered by iOS 16.7 SpringBoard/Setup through CoreAnimation -> backboardd -> kernel IOSurface (IOCoreSurfaceRoot) -> kernel AppleCLCD swaps -> ABL panel memory. What made it: data migration finally skipped (v12: `LastSystemVersion` 20H392 in the plain `/var/mobile/Library/Preferences/com.apple.migration.plist`; ADT `/chosen/unique-chip-id` + `chip-id` for IOPlatformUUID), 0057 (no ext resolver -> ACL containers work), plus everything before (0046 display/IOSurface, 0050 Sandbox policy, display-scale 3, containers dirs, RENAME_SWAP, AKS 35/101, 10 Hz present).
  **Missing (next work, in rough order):**
  - **Input: no touch, no power button, no volume buttons** (no HID drivers; backboardd looks for IOHIDDevice / HIDServiceSupport services). Setup is stuck on "Hello".
  - **Device identity: it thinks it is an iPod with a Home button** (status bar "iPod", "Press Home to open"): MobileGestalt has no product/model identity (no /product node, product-type, etc.) - give it iPhone10,3 / home-button-less (Face ID class) identity.
  - **No battery detection** (no battery/charger/PMIC service; status bar battery shows empty/red).
  - Locale came up Croatian (hr) - harmless.
  - Performance: cpus=1, polled UFS (Codex UFS patch in progress: `codex/ufs/`), backboardd presents at 60 Hz.
- **README refreshed (2026-10-17):** read the full notes and updated the public overview through patch 0045, v7 hardware observations and prepared v8 diagnostics. Documents real Apple userspace, the missing display/IOSurface GUI work, limited security services, highmem, persistent userdata root, current tooling and build examples. Documentation only; no kernel build, tests, flashing or phone boot performed.

- **v11 still migrated (boot 0056u, 20:32 UTC, `logs/boot-0056u-v11.txt`).** On iOS kCFPreferencesCurrentHost lands in the plain plist: all DMEnvironment setters (setLastBuildVersionPref, setUserDataDispositionPref, ...) use CurrentHost and the phone's `/var/mobile/Library/Preferences/com.apple.migration.plist` holds DMUserDataDisposition; datamigrator's XPC service runs with `_RoleAccount: mobile`. **Image v12** = v11 + `LastSystemVersion` = 20H392 added to that plain `com.apple.migration.plist` (keeps DMUserDataDisposition, 501:501 0600) + `/Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin` moved to `/Library/Audio/Plug-Ins/HAL.disabled/` (Codex: stops the mediaserverd SIGSEGV loop; untested). **installcoordinationd loop explained (Codex `codex/installcoordinationd-report.md`):** os_crash "Failed to create data directory" EACCES for `/private/var/containers/Shared/SystemGroup/systemgroup.com.apple.installcoordinationd/Library/InstallCoordination`: `Library`/`Library/Caches` in the container are ACL-only (uid/gid 0xfffffffe, mode 0000, ACE for group GUID ...012B = gid 299 systemusers); with `config_ext_resolver` the kernel asks an identity resolver (memberd/opendirectoryd) that iOS does not run -> EWOULDBLOCK -> ACE skipped -> EACCES. **Patch 0057**: drop config_ext_resolver from FILESYS_BASE (compatibility UID/GID<->GUID mapping is used instead), likely fixes other ACL-protected containers too. Codex task 3: UFS driver performance design (`codex/ufs-performance.md`).
- **mediaserverd SIGSEGV loop explained (Codex report `/run/media/dipa/android/ios-sweet-work/codex/mediaserverd-report.md`):** the fault (FAR 0x390) is in the HAL plug-in `/Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin/VirtualAudio` (ApplyBeamFormerPreference <- VirtualAudio_PlugIn::SetPropertyData <- HALS_AHPPlugIn::ObjectSetPropertyData <- AudioObjectSetPropertyData <- MediaExperience vaemVADSerializationListener): the default virtual audio device ('vdef', VirtualAudioDevice_Default) does not exist (no audio hardware/driver, no /product/audio). Proposed workaround for GUI bring-up: move VirtualAudio.plugin out of /Library/Audio/Plug-Ins/HAL/ in the next root image (untested). v11 reflashed OK after an interrupted flash (USB unplugged at chunk 25/25). Codex task 2: installcoordinationd crash loop.
- **ROOT CAUSE of the endless migration: no IOPlatformUUID (2026-10-17).** datamigrator's `-[DMMigrator isMigrationNeededWithBuildVersion:lastBuildVersion:clientPID:]` gets lastBuildVersion from `-[DMEnvironment lastBuildVersionPref]` = `CFPreferencesCopyValue("LastSystemVersion", "com.apple.migration", kCFPreferencesCurrentUser, kCFPreferencesCurrentHost)` -> a ByHost file. The phone had `/var/mobile/Library/Preferences/com.apple.migration.plist` (only DMUserDataDisposition) and NO `Preferences/ByHost` directory at all. On arm XNU publishes IOPlatformUUID (gethostuuid) only from `/chosen/unique-chip-id` (8 bytes) + `/chosen/chip-id` (4 bytes) (IOPlatformExpertDevice::generatePlatformUUID, called from IOPlatformExpert::start); the SWEET ADT had neither, so every CurrentHost preference write failed. Fix: mkadt adds `unique-chip-id` = 0x5357454554000001 (synthetic) and `chip-id` = 0x8015 -> UUID `A9683613-3704-53F2-95D0-98A8FB574E78` (same SHA1 namespace computation as the kernel). ADT `shim/out/sweet-0057hi.adt`, boot image `shim/out/shim-boot-0056u.img` (0056 kernel + 0057hi ADT, QEMU OK). **Image v11** = v10 + `Preferences/ByHost/com.apple.migration.<UUID upper and lower>.plist` {LastSystemVersion: 20H392} (501:501, dir 0755 files 0600). Flashing v11 2026-10-17 ~20:10 UTC. Codex (gpt-6.1-sol high) analysing the mediaserverd SIGSEGV loop in `/run/media/dipa/android/ios-sweet-work/codex/` (report `mediaserverd-report.md`).
- **v10 did NOT stop the migration (boot 0056n on v10, 19:18 UTC, `logs/boot-0056n-v10.txt`):** datamigrator + migrationpluginwrapper ran again, backboardd drew the progress UI (13000+ swaps in ~5 min). So `com.apple.DataMigration.plist`/LastSystemVersion is not the deciding input. What is known about the decision (datamigrator XPC service `DataMigration.framework/XPCServices/com.apple.datamigrator.xpc/com.apple.datamigrator`, strings): `Migration sentinel present. Migration necessary.` (sentinel `/private/var/datamigrator/migrate`, created and removed by datamigrator itself; absent in v10), `System build version changed from %@ to %@. Migration necessary.` / `...unchanged... not necessary`, `Disposition dictionary with build version %@ is out of date relative to current build version %@`, `SyntheticDidUpgrade`, DMUserDataDispositionManager; previous build source not found yet (not in the binary's plain strings; likely in DataMigration.framework's DMUserDataDispositionManager / preferences domain `com.apple.migration`). backboardd calls `DMPerformMigrationIfNeeded` and holds SpringBoard in `checkInAndWaitForDataMigration` until it returns. NEXT: find where the previous build version / disposition dictionary is stored (disassemble DataMigration.framework DMUserDataDispositionManager + datamigrator's isMigrationNeeded path), write it into the image; or get datamigrator's os_log out (OS_ACTIVITY_DT_MODE needs a launchd env change).
- **Data migration never records completion -> skip it (image v10, 2026-10-17).** Boot 0056n (18:16 UTC, `logs/boot-0056n.txt`, 30 min): 10 Hz panel copies, backboardd still presents at ~60 Hz (107k swaps), SpringBoard still in `BKSSystemShellService _checkIn` at sample 14. Every migration run takes 1+ hour on cpus=1 and repeats each boot. DataMigration decides from `/var/mobile/Library/Preferences/com.apple.DataMigration.plist` key `LastSystemVersion` (vs ProductBuildVersion 20H392); the pulled phone root (21:01 local) had NO such file. **v10** = that pulled phone state + fsck.hfsplus -fy (volume was marked not cleanly unmounted -> Linux mounts it read-only even with -o force; fsck found only hard-link counts + minor volume header, repaired) + `com.apple.DataMigration.plist` {LastSystemVersion: 20H392} (501:501 0600). `/run/media/dipa/android/ios-sweet-ipsw/ios16-root-20H392-v10.img` (+ .sha256, .simg); v8 files deleted, v9 kept as fallback.
- **Repo made PUBLIC (2026-10-17, user request) so GitHub-hosted macOS runners are free:** the 0056 CI run was refused ("recent account payments have failed or your spending limit needs to be increased"). Checked before: no device dumps, serials, IMEI or Apple binaries in the history (.gitignore keeps backup/, dtb/, recovery/, research/ out); commit author emails are public now. 0056 rerun `39056660104` passed -> `xnu/out-0056`, QEMU OK, image `shim/out/shim-boot-0056n.img` booted 18:16 UTC.
- **Boot 0055n (17:16 UTC, ~65 min, `logs/boot-0055n.txt`): migration bar reached 99% in ~30 min (was ~60), then crawled.** Root cause of the slowness: backboardd presents the progress UI at ~58 Hz (**167,000 swaps in ~48 min**) and AppleCLCD copied the full 10 MB frame into the panel on every swap -> ~600 MB/s memcpy on the single CPU (cpus=1), starving everything (polled UFS I/O too). Sampler (16 frames): **SpringBoard waits in `-[BKSSystemShellService _checkIn]`** (synchronous BSXPC call to backboardd, from FBSystemShellInitialize <- SBSystemAppMain) - backboardd holds the system shell check-in until the data migration ends, so the migration is the gate to SpringBoard UI. **Patch 0056**: swap only records the latest swap record; the vsync timer copies it to the panel every 60/sweetfb_hz ticks (default 10 Hz); `SWEET FB: N swaps` every 1000.
- **Boot 0054n (16:53 UTC, ~12 min, `logs/boot-0054n.txt`, patch 0054 sampler):** the data migration runs AGAIN on every boot (it completed once in the 0053s run) - completion is not being recorded. backboardd keeps swapping the progress UI (3700+ swaps in ~10 min, `SWEET FB: N swaps`). Sample during migration: SpringBoard main thread blocked in a synchronous XPC call (`mach_msg2_trap <- dispatch_mach_send_and_wait_for_reply <- xpc_connection_send_message_with_reply_sync <- -[BSXPCServiceConnectionMessage _sendSynchronously:] <- BSXPCServiceConnectionProxy ...`). Unsupported AKS selectors seen: 101 `aks_assert_consume`, 93 `aks_get_internal_info`, 34 `_aks_stash_load` (datamigrator), **35 `aks_get_extended_device_state`** (SpringBoard, chronod, remindd, searchd, symptomsd...). **Patch 0055**: AKS 35 answered like 17 (same DER device state), 101 succeeds; sampler backtraces 16 frames, 40 samples (~80 min).
- **MILESTONE: FIRST iOS PIXELS ON THE PANEL (boot 0053s long run, 15:33 UTC, ~60 min; photos IMG_20261017_183029/183222/183419; log `/run/media/dipa/android/ios-sweet-work/logs/boot-0053s-long.txt`, 407 KB, 1428 flushes).** The iOS data-migration boot screen (Apple logo + progress bar) was shown and the bar advanced to full in ~60 minutes. It is drawn by **backboardd through our kernel display path**: `SWEET SURF: backboardd create id 2/3 1080x2400 fmt 0x42475241 (BGRA) bpe 4 bpr 4352 size 10452992 keys 11`, IOSurface sels 9, 27, 5, 34 and traps 2/3 (lock/unlock), IOMFB SwapBegin (4) / SwapEnd (5, 1132-byte struct) / GetLayerDefaultSurface (3) / 68 / 55, then `SWEET FB: swap N layer 0 surface 2|3 1080x2400 ... a 0,0 1080x2400 b 0,0 1080x2400` alternating (double buffering; only the first 16 swaps are logged). Triggered by `com.apple.datamigrator` (AKS sels 101/93/34 return unsupported) and `com.apple.migrationpluginwrapper`. Probably ProgressUI-style CoreGraphics drawing into IOSurfaces (no GPU used). After the migration: SpringBoard and backboardd stay up (exec once each, no crash), nothing new drawn; crash loops only for mediaserverd, installcoordinationd, mobileactivationd (~108 each in the hour); bluetoothd and fairplayd.H2 relaunch constantly (no hardware). Kernel console text overlays the image (sweetfb_noconsole=1 would hide it).
- **MILESTONE: SpringBoard and backboardd both stay up (boot 0053s on v9, 15:29 UTC, `logs/boot-0053s.txt`).** With /chosen/display-scale = 3: `exec SpringBoard` once, `exec backboardd` once, no CRASH for either; MobileGestaltHelper reads IOMFB size/dot pitch; backboardd opens AppleCLCD (sels 57,15,22,29,33,79,74 as before). No IOSurface creates and no swaps: backboardd keeps polling `IOProviderClass IOAcceleratorES` (-> 0 found) and AGXAccelerator/IOAcceleratorESLegacy - no GPU, so no CoreAnimation renderer yet. Log goes quiet after ~47 s (only 47 flushes): the system idles. NEXT WALL: CoreAnimation rendering without a GPU (CPU path) so the window server produces frames.
- **SpringBoard's invalid mode = scale 0 (boot 0053n, 15:19 UTC, `logs/boot-0053n.txt`, heap scan):** `FBSDisplayMode cannot be configured as requested : <FBSDisplayMode: ...; infxinf@0x (1080x2400/0) 60Hz sRGB SDR>` - pixel size and 60 Hz are fine, scale is 0. libMobileGestalt (MGIOMFBSupport.c, sub_19c560a54) reads `display-scale` (u32, default 0) and `display-rotation` from **IODeviceTree:/chosen**, pixel size via IOMobileFramebufferGetDisplaySize (MobileGestaltHelper sel 8/28 in the log). mkadt now adds `/chosen/display-scale` = 3 (1080x2400 @3x = 360x800 pt). ADT `shim/out/sweet-0054hi.adt` (QEMU `research/q0054-hi.adt`), image `shim/out/shim-boot-0053s.img` = 0053 kernel + 0054hi ADT. Possible catch: MobileGestalt may have cached scale 0 in `/private/var/containers/Shared/SystemGroup/systemgroup.com.apple.mobilegestaltcache/...`.
- **MILESTONE: backboardd survives and opens the display (boot 0052n on v9, 15:07 UTC, `logs/boot-0052n.txt`).** No `CRASH backboardd`. It walks `IODeviceTree:/arm-io` children, matches IOMobileFramebuffer, `open AppleCLCD type 0 -> 0x0`, calls IOMFB selectors 57, 15, 22, 29, 33, 79 (GetBlock, out 1580/40), 74 (SupportedFrameInfo), 12, 6, 27, 17, 84, 50; opens IOCoreSurfaceRoot (sel 13); looks for AGXAccelerator / IOAcceleratorES / IOAcceleratorESLegacy (none, repeatedly), `IODeviceTree:/product` (none, repeatedly), `/buttons`, aop-smart-cover, IOPMrootDomain. No swaps yet. **SpringBoard now gets past display discovery** and dies (sig 5) in `-[FBSDisplayMode _initWithWidth:height:preferredScale:scaleOverride:refreshRate:gamut:hdr:rotation:virtual:validityCheck:]+580` <- `_initWithCADisplayMode:scale:rotation:` <- `FBSDisplayConfiguration _initWithImmutableDisplay:` <- `FBSDisplaySource initWithDisplay:` <- `FBSDisplayMonitor` (slide 0x14504000): "FBSDisplayMode cannot be configured as requested". Checks: width/height >= 2, preferredScale > 0, scaleOverride >= 0, refreshRate non-zero, valid gamut/HDR/rotation. Suspects: refresh rate 0 (IOMFB timing blocks answered with zeros) and/or scale 0 (MobileGestalt main-screen-scale; no /product node in the ADT). **Patch 0053**: heap text scan also on SIGTRAP and for SpringBoard (default sweetscan list backboardd,SpringBoard) to read the exact mode description.
- **Image v9 (2026-10-17) = v8 + `/private/var/containers/{Bundle,Data/System,Shared/SystemGroup,Temp}` (root:wheel 0755; on iOS these live on the data volume, absent from the rootfs) + launchd.plist with StandardOutPath/StandardErrorPath renamed to ...PatX (the in-place phone fix; daemons' stdout reaches the log via the 0048 /dev/null tee).** `/run/media/dipa/android/ios-sweet-ipsw/ios16-root-20H392-v9.img` SHA256 aa9f9139...6e67, `.simg` 12,145,303,864 bytes; written through `sudo mount -t hfsplus -o loop,force`. **Patch 0052** (`xnu/patches/0052-sweet-hfs-rename-swap.patch`, CI `39042761826` -> `xnu/out-0052`, QEMU OK, image `shim/out/shim-boot-0052n.img`): vn_rename falls back to VNOP_EXCHANGE when VNOP_RENAMEX(RENAME_SWAP) returns ENOTSUP for two regular files on one volume (HFS exchange swaps data and cnode descriptors = swap semantics). Flashing v9 started 2026-10-17 ~15:00 UTC.
- **backboardd EXCEPTION FOUND (boot 0051n, 14:41 UTC, `logs/boot-0051n.txt`, patch 0051 heap scan):** `*** Terminating app due to uncaught exception 'NSInvalidArgumentException', reason: '*** -[NSURL initFileURLWithPath:]: nil string parameter'`. First-throw stack (slide 0x337f0000): `+[NSURL fileURLWithPath:]` <- `-[BSSystemContainerForCurrentProcessPathProvider libraryPath]` <- `cachesPath` <- backboardd main+0x1d858 (StartWindowServer, shader cache path). BaseBoard: libraryPath = `BSSystemSharedResourcesDirectoryForIdentifier` = `BSSystemSharedDirectoryForIdentifier(id)` + "/Library"; that calls `container_system_path_for_identifier` (libsystem_containermanager -> `_container_legacy_lookup` -> containermanagerd XPC), which returned NULL (BaseBoard logs "Error getting shared system container ..."). With 0050 the sandbox denials are gone. containermanagerd.log.0 in the pulled (pre-0050) image: "Did not receive any persona attributes", "Expected to find at least one persona", notify_register_dispatch failed 9; `/private/var/containers` does NOT exist in the root image (on iOS it lives on the data volume). usermanagerd does create kernel personas 99/199/1000, but fails to save `/private/var/keybags/usersession.kb` and `persona.kb`: "Failed to atomically swap writing file: Operation not supported (45)" (HFS has no RENAME_SWAP). NEXT: create `/private/var/containers` (and check what containermanagerd needs for system group containers), fix or emulate RENAME_SWAP on HFS, then re-check backboardd.
- **Disk housekeeping (2026-10-17):** /home was at 4 GiB free. Moved (not deleted) `xnu/out-0010..0044` and old `shim/out/*.img`/`payload-*.bin` (everything before 0046) to `/run/media/dipa/android/ios-sweet-work/archive/{xnu,shim-out}` (6.3 GiB); /home now 8.7 GiB free. Large work files (phone-root.img 16 GiB, logs, tracev3 dumps) live in `/run/media/dipa/android/ios-sweet-work/`. **Patch 0051** (`xnu/patches/0051-sweet-crash-heap-strings.patch`, CI `39041440935`): on SIGABRT of a process in boot-arg `sweetscan` (default backboardd) the crash log prints heap text runs as `STR ...` (to find the NSException reason). Boot 0051n 14:41 UTC.
- **Boot 0049n (14:11 UTC, `logs/boot-0049n.txt`, patch 0049 trace): backboardd's IOKit lookups before it dies** (each run): `IODeviceTree:/arm-io/pearl-sep` -> none, matching ApplePearlSEPDriver -> none, `IOService:/IOResources/AppleKeyStore` open OK, matching IOHIDDevice (DeviceUsagePairs) / `HIDServiceSupport` notifications, `usb-drd,t8027` notification; **never any IOMobileFramebuffer / display lookup** - the exception happens before display detection. launchd (tracev3) shows backboardd's mach lookups denied with `error = 159: Sandbox restriction`: com.apple.mobilegestalt.xpc, com.apple.iohideventsystem, com.apple.system.notification_center, com.apple.logd, containermanagerd, ACCHWComponentAuthService, oscard. libsystem_sandbox uses `__mac_syscall("Sandbox", op, arg)` (ops: 1 init, 2 check, 3 note, 4 container path, 5/6/7/8 extensions, 0x15 check_bulk, ...); with no policy named "Sandbox" every call gets ENOPOLICY. **Patch 0050** (`xnu/patches/0050-sweet-sandbox-policy.patch`): built-in permissive MAC policy "Sandbox" in sweet_amfi.c (mpo_policy_syscall returns 0, container/extension ops ENOENT; logs first use of each op as `SWEET Sandbox: proc op N`).
- **Phone root pulled (16 GiB, 12 min, `adb exec-out dd if=/dev/block/sda34`) to `/run/media/dipa/android/ios-sweet-work/phone-root.img` (loop-mounted ro at /run/media/dipa/iOSRoot).** No .ips crash reports. logd tracev3 (Persist, LZ4 `bv41` blocks, decompressed strings in `ios-sweet-work/tracev3/all.txt`): /private/var/db/uuidtext is EMPTY so only launchd's own messages are readable. Findings: v8 launch failure = `Service could not initialize: posix_spawn(/usr/libexec/backboardd), error 0xd - Permission denied` (xpcproxy exit 78) - /dev/console not openable for the mobile user; backboardd[98] spawned `com.apple.MTLCompilerService` before SIGABRT; **launchd denies many mach lookups with `error = 159: Sandbox restriction`** (mediaserverd -> com.apple.backboard.display.services, remoted, mobiletimerd -> sleepd, identityservicesd -> apsd) and **tccd exits OS_REASON_SANDBOX "profile not found"** - no Sandbox kext/profiles on SWEET; likely cause of many daemon crash loops (next wall after the display). CF's uncaught-exception text never reaches stderr for daemons (no CF handler; libc++abi prints only the type). **Patch 0049** (`xnu/patches/0049-sweet-iokit-trace.patch`): `IOK name: ...` console lines for registry path lookups, child iterators, matching (with result count/class), matching notifications and IOServiceOpen of the processes in boot-arg `sweetiolog` (default backboardd), max 400 lines.
- **CONFIRMED: launchd StandardOut/ErrorPath=/dev/console stops backboardd from launching.** After the in-place rename (boot 0047n-b, log `logs/boot-0047n-b.txt`) backboardd launches again and dies as on v7: sig 6, `___pthread_kill <- abort <- demangling_terminate_handler <- _objc_terminate <- std::terminate <- _dispatch_client_callout <- _dispatch_once_callout <- main+0x9334` (window-server dispatch_once). It never opened AppleCLCD or IOCoreSurfaceRoot (no `SWEET FB/SURF: backboardd` lines) -> throws before/at display detection. **Patch 0048** (`xnu/patches/0048-sweet-devnull-tee.patch`, CI `39037749668` -> `xnu/out-0048`, image `shim/out/shim-boot-0048n.img`): writes to /dev/null by processes named in boot-arg `sweetnull` (default `backboardd,SpringBoard`) are printed as `|name| text`. Boot 0048n (13:48 UTC, log `logs/boot-0048n.txt`): only `|backboardd| libc++abi: terminating due to uncaught exception of type NSException` (CF's reason line goes to os_log, not stderr, despite CFLOG_FORCE_STDERR/OS_ACTIVITY_DT_MODE). Next: pull the whole 16 GiB root from recovery (`adb exec-out dd if=/dev/block/sda34`) to `/run/media/dipa/android/ios-sweet-work/phone-root.img` and read ReportCrash .ips files / logd tracev3 for the exception reason.
- **Persistent log WORKS (boot 0047n on v8, 13:31 UTC; pulled from OrangeFox: 70 KB, 111 flushes, `/run/media/dipa/android/ios-sweet-work/logs/boot-0047n.txt`).** In 3 min **backboardd was never exec'd** (v7 ran it), ~70 bare `exec xpcproxy`, SpringBoard loops on FBSDisplayMonitor (no display), mediaserverd sig 11 loop, locationd, lockdownd sig 5. Suspect the v8 plist (StandardOut/ErrorPath=/dev/console on backboardd). **In-place plist edit from recovery (no reflash):** launchd.plist is one extent at image/partition byte offset 0x1e025f000 (195 blocks; verified bytes identical on phone vs local v8 mount); renamed StandardOutPath->StandardOutPatX and StandardErrorPath->StandardErrorPatX (same length, both jobs) in blocks 68 and 105 via `adb push` + `dd of=/dev/block/sda34 seek=... conv=notrunc,fsync`, read back VERIFIED. Phone now differs from local v8 image in those 2 blocks (files in `/run/media/dipa/android/ios-sweet-work/`). Test boot 0047n 13:38:42 UTC. Recovery kernel has no hfsplus (raw block edits only).
- **Patch 0047: persistent console log (CI `39036478663` -> `xnu/out-0047`, QEMU no panic; phone image `shim/out/shim-boot-0047n.img` = 0047 + sweet-0046hi.adt + 0045n cmdline).** `_cnputs` (all console output: kernel printf + daemons' /dev/console) also appends to a 4 MiB ring in sweet_ufs.c; after the UFS partition is ready and writable (ufsrw=1) a thread writes new ring blocks + header to the LAST 1025 blocks (4 KiB) of userdata every ~1 s and SYNCHRONIZE CACHE (prints `SWEET LOG: console log to the last 4100 KiB ...`). Read: phone to fastboot -> `fastboot boot recovery/recovery.img` (OrangeFox) -> `tools/sweet-log-pull.sh OUT.txt` (adb dd of that area + `tools/sweet-log.py`). Not yet verified on the phone. Panics after the last flush are not in it (screen still shows them). 2x font attempt reverted: XNU's v_scale only scales the progress icon.
- **Boot 0046n on v8 (13:05 UTC, VID_20261017_150522_HSR_120):** phone prints `SWEET SURF: IOCoreSurfaceRoot registered` and `SWEET FB: AppleCLCD 1080x2400 stride 4320 at 0x9c000000, default surface 1` (nubs + match work on hardware). Visible userspace: early boot tasks, launchd_cache_loader, `exec SpringBoard`; no `exec backboardd` / `SWEET FB: backboardd` line seen in the readable frames (video blurry). Frame 00:47: lower half of the screen shows OLDER console text (16:01:12) below newer lines -> unconfirmed hint that a swap copied an old snapshot of the panel (CA reads the default/displayed surface = panel memory). SpringBoard still dies in `-[FBSDisplayMonitor _initWithBookendObserver:transformer:]+1160` (sig 5, slide 0x30960000). **Shim: 2x console font** (`shim/loader.c` Video.v_depth scale field = 1) so phone videos are readable; image `shim/out/shim-boot-0046b.img` = 0046n + 2x font.
- **Patch 0046: built-in IOSurface + IOMobileFramebuffer (2026-10-17, offline, NOT phone-tested).** `xnu/patches/0046-sweet-iosurface-iomfb.patch`: new `iokit/Kernel/arm/SweetSurface.{h,cpp}` (IOCoreSurfaceRoot + IOSurfaceRootUserClient: sel 13/0/4/34/35, traps 0-5, wired buffers mapped into the caller, per-client refs) and `SweetFramebuffer.cpp` (AppleCLCD : IOMobileFramebuffer on /arm-io/disp0: sizes, swap = CPU copy of enabled layers into the ABL panel memory, 60 Hz vsync via sendAsyncResult64WithOptions(CanDrop), panel memory published as the default IOSurface, kernel text console paused on the first swap only with `sweetfb_noconsole=1` (default keeps the console: pausing switches it to serial and would hide panics)); SweetPlatformExpert creates nubs for /arm-io children (not gic) attached to the platform expert (IOPlatformDevice::compareName casts its provider to IOPlatformExpert, so nubs under the arm-io nub never matched - first CI build showed that in QEMU). mkadt: /arm-io/disp0 {device_type display-subsystem, compatible sweet,display, canvas-width 1080, canvas-height 2400}. CI `39021572169` -> `xnu/out-0046`. **QEMU** (`research/q0046-hi.adt`, RAM disk init, msgbuf): `SWEET SURF: IOCoreSurfaceRoot registered`, `SWEET FB: AppleCLCD 1080x2400 stride 4320 at 0x9c000000, default surface 1`, init alive, no panic. Phone image **`shim/out/shim-boot-0046n.img`** (SHA256 9c4d2fe9..., CI `39024108588` with the review fixes: swap bounds check, zeroed 64-bit async ref, port release, 1.5 GiB wired budget, ref leak/race fixes; QEMU re-checked) = 0046 kernel + `shim/out/sweet-0046hi.adt` + the 0045n cmdline; boot it on image v8 (backboardd/SpringBoard log to console) and film. Expected new console lines: `SWEET SURF: <proc> create id ...`, `SWEET FB: backboardd sel N ...`, `SWEET FB: swap ...`. Open question for the next wall: QuartzCore's IOMFB server builds its renderer from Metal first (`CAMetalContextCreate`), GLES only when enabled; how the CPU renderer gets selected on a device without a GPU is not yet established.
- **IOSurface values ABI (offline RE, `/run/media/dipa/android/ios-sweet-work/iosurface-values.md`) - TODO in SweetSurface (0046 only accepts and drops values, so IOSurfaceCopyValue always returns NULL):** sel 9 SetValue in = {u32 id, u32 pad, IOCFSerialize([value, key]) or ([dict] = merge)}, sel 0xb RemoveValue in = {u32 id, u32 pad, key\0} (empty key = remove all); both out 4 bytes = new generation, client accepts only (gen+2)|1. Kernel after each change: gen = (gen+2)|1 (odd, never 0) -> state+0x20, serialized size (>=1) -> state+0x28. sel 0xa in {u32 id, u32 0, u8 0}, out {u32 ?, u32 gen, serialized non-bulk dict}; too small -> 0xe00002db + needed size (client retries x16). sel 0x1b in 0x88: bulk struct 0x70 @0, u64 valid size @0x70, u64 changed mask @0x78, u32 id @0x80 -> copy masked fields into state+0x30 (bit0 32B @0, bit1 16B @0x20, bit2 8B @0x30, bits3-10 1B @0x38..0x3f, bits11-14 24B @0x40/4B @0x58/8B @0x5c/1B @0x64).
- **IOMFB display matching confirmed (offline RE, `/run/media/dipa/android/ios-sweet-work/iomfb-match.md`):** the framework never matches on "AppleCLCD"; any registered IOMobileFramebuffer subclass works. `iomfb_match_callback` reads only `dfr`/`AppleTV`/`external` (CFBoolean, service itself, no parents); internal main display = all absent/false (type 0, name "primary"). Display count = /arm-io children whose device_type starts with "display-subsystem" (count 0 -> CreateDisplayList returns NULL; more nodes than services -> 30 s wait). IOMobileFramebufferOpen fails only on IOServiceOpen failure; canvas-width/height read as 4-byte CFData from the IOService-plane parent (optional). CopyProperty = IORegistryEntrySearchCFProperty on the service only. Patch 0046 (disp0 node, `external`=false, AppleCLCD : IOMobileFramebuffer) fits all of this.
- **IOMobileFramebuffer swap + notification ABI (2026-10-17, offline).** Swap record = fb+0x18, **0x46c bytes**, zeroed by SwapBegin and sent whole by `kern_SwapEnd` = IOConnectCallStructMethod(sel 5, rec, 0x46c, no output). **SwapBegin** = sel 4, no input, 1 scalar out = swap id (stored at rec+0x50). `kern_SwapSetLayer(fb, layer<4, IOSurfaceRef, CGRect a, CGRect b, flags)`: rec+0x54+4*layer = **IOSurface id**; rec+0x104 bit layer = layer enabled (rec+0x108 bit cleared); rect a (int x,y,w,h, scaled) at rec+0x64+16*layer, rect b at rec+0xc4+16*layer; rec+0x114+4*layer = transform from flags&0xf; flag bits 5/31/6/7/8/9 set bytes rec+0x2ca/0x2cc/0x2e3/0x2e5/0x2e6/0x467+layer. A NULL surface only sets the enable bit with zero id. SwapWait = sel 6 scalars [swap id, timeout, 0].
  - **Notifications**: `IOMobileFramebufferScheduleWithDispatchQueue`/`GetRunLoopSource` create an IONotificationPort and `IOConnectSetNotificationPort(conn, type, port, 0)` (kernel `registerNotificationPort`). `kern_EnableNotifications(fb, type, cb, ctx)` = **sel 72 scalars [NotifyCallbackFuncs[type], fb, type, 0]** -> the kernel keeps an async reference {port, func, refcon=fb} per type and fires it with `sendAsyncResult64`. Types: 0 HotPlug, 1 Power, 3 FrameInfo (args[0] = mask of 31-bit keys, args[1] u32, then values), 4 CRC, **5 Vsync**: 6 args, each a 32-bit half in a u64 slot: (ts lo, ts hi), (t2 lo, hi) passed through the time-ingest helper, (t3 lo, hi); the framework then calls the client's vsync callback(fb, ts, t2', t3, ctx). Vsync callbacks are dropped while the notification port has queued messages.

- **IOSurface.framework user-client ABI reversed (2026-10-17, offline, step 2 of the GUI plan).** `ipsw dyld disass research/dsc/dyld_shared_cache_arm64 --image IOSurface` (selector scan script: scratchpad `selscan.py`).
  - Connect (`_iosConnectInitalize`, pthread_once): `IOServiceGetMatchingService(IOServiceNameMatching("IOCoreSurfaceRoot"))`, retried with sleep(1) up to 241 times (a missing service stalls every client ~4 min, no crash); `IOServiceOpen(type 0)`; then **sel 13** (no inputs, struct out 0x18 bytes = `_ioSurfaceLimits`) and requires u16 at out+0x16 == 1 (ABI version); out+0 = offset/plane-base alignment mask, out+4 = bytes-per-row alignment mask (used as (x+m)&~m), +0..+0x14 also copied into IOSurface remote-method init, otherwise logs and closes the connection.
  - **Create = sel 0**: scalar in [parent id or 0], struct in = `IOCFSerialize(props, kIOCFSerializeToBinary)` (OSUnserializeBinary format; keys IOSurfaceWidth/Height/BytesPerRow/BytesPerElement/PixelFormat/AllocSize/PlaneInfo/CacheMode/IsGlobal/...), struct out **0xa68 bytes** ("lock result"). **Lookup = sel 4**: scalar in [id], same struct out. LookupFromMachPort = sel 0x22 (scalar in [port name]); CreateMachPort = sel 0x23 (scalar in [id, options], scalar out [port name]).
  - Lock result (copied to client+0x68, size 0x68 + planes*0x80, min 0xe8): 0x00 u64 base address **mapped in the caller's task**; 0x08 u64 task VA of a per-surface shared state page (+0 u64 registry id, +8/+0xa u16 bound accel ids, +0xc u32 seed, +0x14 u8 tiled, +0x20 u32 value generation, +0x24 YCbCr matrix, +0x28 u32 non-bulk values size, +0x2d u8 displayable, +0x2e u8 sysmem-only, +0x30 0x70 bytes bulk attachments); 0x10 u64 task VA of timestamp page (4 u64 indexed timestamps, +0x20 detach code); 0x18 u32 surface id; 0x1c u32 alloc size; 0x20 width; 0x24 height; 0x28 bytes per row; 0x2c buffer offset; 0x30 pixel format; 0x34 u32 (dcache flush length); 0x38 plane count; 0x40 u16 bytes/element; 0x42 u8 element width; 0x43 u8 element height; 0x44 cache mode; 0x4c u8 subsampling; 0x4d u8 prohibit-use count; 0x50 parent id; 0x54 slice count; 0x58 u64 trace id; 0x60 u64 protection options; planes[n] at 0x68+n*0x80 (+0 width, +4 height, +8 bytes/row, +0xc offset, +0x14 size, +0x18 u16 bpe, +0x1a/+0x1b u8 element w/h, +0x1c u8 component count, +0x1d address format, +0x54 u8 compression type (non-zero -> no CPU base address)).
  - **Traps** (IOConnectTrapN -> `IOUserClient::getTargetAndTrapForIndex`): 0 IncrementUseCount(id, category), 1 DecrementUseCount(id, category), 2 **Lock**(id, options, &seed_out), 3 **Unlock**(id, options, &seed_out), 4 Release(id), 5 Release after a failed create/lookup setup (id).
  - Other selectors: 5 SetYCbCrMatrix, 6 WrapClientImage, 7 WrapClientMemory, 9 SetValue (serialized), 0xa UpdateNonBulkValueCache (struct in 9), 0xb RemoveValue, 0xc BindAccel, 0x11 SetSurfaceNotify (async), 0x12 RemoveSurfaceNotify, 0x13 Log, 0x14 SetPurgeable, 0x15 SetOwnership, 0x16 SetTiled, 0x18 SetTimestamp, 0x19 GetTileFormat, 0x1a CopyDataValueBytes, 0x1b SetBulkAttachments (struct 0x88), 0x1e/0x2e-0x31 (via outlined helpers), 0x1f SetCompressedTileDataRegionMemoryUsed, 0x20 GetGraphicsCommPageAddress, 0x21 SetIndexedTimestamp, 0x24-0x26/0x2d IOSurfaceAccelerator, 0x27-0x29 shared events, 0x2a SignalEvent, 0x2b Set/InitDetachModeCode, 0x2c SetOwnershipIdentity, 0x32-0x34 data properties.
  - => SWEET kernel service: class/name **IOCoreSurfaceRoot** + IOSurfaceRootUserClient; minimum = sel 13, 0, 4, 9/0xa/0xb (values), traps 0-5, 0x22/0x23 later for cross-process surfaces (CA sends surfaces to backboardd by mach port). Memory: IOBufferMemoryDescriptor per surface, mapped into each task with createMappingInTask; ids from a global table.

- **Image v8: daemon logs on the console.** `tools/patch-launchd-plist.py IN OUT LABEL...` rewrites launchd.plist (binary, plistlib): renames every `_PanicOnCrash` to `_PanicOnCrasX` and gives the listed jobs `StandardOutPath`/`StandardErrorPath` `/dev/console` (devfs console is 0622, writable by mobile) plus `OS_ACTIVITY_DT_MODE=YES` (os_log mirrored to stderr) and `CFLOG_FORCE_STDERR=1`. v8 = v7 + that plist for com.apple.backboardd and com.apple.SpringBoard, written through the mount (796310 bytes, root:80 0644), SHA256 in `ios16-root-20H392-v8.img.sha256`, `.simg` ready; boot with `shim/out/shim-boot-0045n.img`. Goal: see backboardd's uncaught exception text and the window server's display probing. ODDITY (unresolved): the v5 raw-image rename at offset 0x1e025f000 is present in the v5-v7 image bytes, but the plist read through a Linux mount of v7 still had the original `_PanicOnCrash` keys; filefrag shows the file as one extent. Never patch file contents through raw offsets again; write through the mount.
- **IOMobileFramebuffer.framework reversed (step 1 of the GUI plan).** `ipsw dyld disass research/dsc/dyld_shared_cache_arm64 --image IOMobileFramebuffer`.
  - Display discovery (`IOMobileFramebufferCreateDisplayList` -> `getDisplayListNumber`): iterates children of `IODeviceTree:/arm-io`, counts nodes whose `device_type` is "display-subsystem" or "ext-display-subsystem" (or `compatible` "paravirtualizedgraphics,gpu"); then `iomfb_populate_display_infos` adds an IOServiceAddMatchingNotification(IOServiceFirstMatch, **IOServiceMatching("IOMobileFramebuffer")**) and runs the run loop up to 30 s until that many services matched. `iomfb_match_callback` reads service properties `dfr`, `AppleTV`, `external` (CFBoolean) and names displays (external ones "%s-%d").
  - `IOMobileFramebufferOpen(service, task, type, &fb)`: `__ioMobileFramebufferAlloc` (CFPreferences com.apple.iokit.IOMobileGraphicsFamily: canvas_width/height, override_display_width/height, override_panel_width/height, benchmark, enable_ktrace), `IOServiceOpen(service, task, type)` (GetMainDisplay passes type 0), `getEDTProperty` reads `canvas-width`/`canvas-height` from the service's IODeviceTree parent, then fills a table of `kern_*` function pointers.
  - User client selectors (`kern_*` -> IOConnectCall*): 3 _kern_GetLayerDefaultSurface[ScalarMethod_stub]; 4 _kern_SwapBegin[ScalarMethod_stub]; 5 _kern_SwapEnd[StructMethod_stub]; 6 _kern_SwapWaitWithTimeout[ScalarMethod_stub] _kern_SwapWait[ScalarMethod_stub]; 7 _kern_GetID[ScalarMethod_stub]; 8 _kern_GetDisplaySize[ScalarMethod_stub]; 10 _kern_SetTVOutMode[ScalarMethod_stub]; 11 _kern_SetWSSInfo[ScalarMethod_stub]; 12 _kern_RequestPowerChange[ScalarMethod_stub]; 13 _kern_EnableStatistics[ScalarMethod_stub]; 14 _kern_SetFlags[ScalarMethod_stub]; 15 _kern_SetDebugFlags[ScalarMethod_stub]; 16 _kern_SetTVOutSignalType[ScalarMethod_stub]; 17 _kern_SetGammaTable[StructMethod_stub]; 18 _IOMobileFramebufferIsMainDisplay[ScalarMethod_stub]; 19 _kern_SetWhiteOnBlackMode[ScalarMethod_stub]; 20 _kern_SwapSignal[ScalarMethod_stub]; 22 _kern_SetDisplayDevice[ScalarMethod_stub]; 23 _kern_SetDigitalOutMode[ScalarMethod_stub]; 24 _kern_GetHDCPDownstreamState[StructMethod_stub]; 25 _kern_GetDigitalOutState[ScalarMethod_stub]; 26 _kern_printDisplayRegs[ScalarMethod_stub]; 27 _kern_GetGammaTable[StructMethod_stub]; 28 _kern_GetDotPitch[ScalarMethod_stub]; 29 _kern_GetDisplayArea[StructMethod_stub]; 30 _kern_EnableDisableDithering[ScalarMethod_stub]; 31 _kern_SetUnderrunColor[ScalarMethod_stub]; 33 _kern_EnableDisableVideoPowerSavings[ScalarMethod_stub]; 34 _kern_SetVideoDACGain[ScalarMethod_stub]; 35 _kern_SetLine21Data[ScalarMethod_stub]; 41 _IOMobileFramebufferEnableMirroring[ScalarMethod_stub]; 42 _IOMobileFrameBufferGetMirroringCapability[StructMethod_stub]; 43 _IOMobileFramebufferSetRenderingAngle[StructMethod_stub]; 44 _IOMobileFramebufferSetMirrorContentRegion[StructMethod_stub]; 47 _kern_HDCPSendRequest[ScalarMethod_stub]; 48 _kern_HDCPGetReply[ScalarMethod_stub]; 49 _kern_SurfaceIsReplaceable[ScalarMethod_stub]; 50 _kern_SetBrightnessCorrection[ScalarMethod_stub]; 51 _kern_SetColorRemapMode[ScalarMethod_stub]; 52 _kern_SwapCancel[ScalarMethod_stub]; 53 _IOMobileFramebufferSetCanvasSize[ScalarMethod_stub]; 54 _IOMobileFramebufferGetMatrix[Method_stub]; 55 _IOMobileFramebufferSetMatrix[Method_stub]; 56 _IOMobileFramebufferKernelTests[StructMethod_stub]; 57 _kern_GetColorRemapMode[ScalarMethod_stub]; 66 _kern_SPLCSetBrightness[ScalarMethod_stub]; 67 _kern_SPLCGetBrightness[ScalarMethod_stub]; 68 _kern_SetParameter[Method_stub]; 69 _kern_SwapSetColorMatrix[StructMethod_stub]; 72 _kern_DisableNotifications[ScalarMethod_stub] _kern_EnableNotifications[ScalarMethod_stub]; 73 _kern_ChangeFrameInfo[ScalarMethod_stub]; 74 _kern_SupportedFrameInfo[Method_stub]; 75 _kern_FactoryPortal[StructMethod_stub]; 77 _kern_GetCurrentAbsoluteTime[ScalarMethod_stub]; 78 _kern_SetBlock[Method_stub]; 79 _kern_GetBlock[Method_stub]; 80 _kern_GetLinkQuality[ScalarMethod_stub]; 81 _kern_SwapCancelAll[ScalarMethod_stub]; 82 _kern_GetProtectionOptions[ScalarMethod_stub]; 83 _kern_CopyLayerDisplayedSurface[ScalarMethod_stub]; 84 _kern_SetContrast[StructMethod_stub]; 85 _kern_GetBufBlock[Method_stub]; 86 _IOMFBGainEncoderFinishEncoding[Method_stub]; UNKNOWN {}
  - => Kernel needs: an `/arm-io` child node with device_type "display-subsystem" (+ canvas-width/height) and an IOService of class **IOMobileFramebuffer** (subclass name match) attached under it, opened with type 0, implementing at least GetDisplaySize(8), IsMainDisplay(18), GetID(7), GetLayerDefaultSurface(3), SwapBegin(4)/SwapEnd(5 struct)/SwapWait(6), Enable/DisableNotifications(72), frame info(73/74), CopyLayerDisplayedSurface(83), plus IOSurface for the swapped buffers. NEXT: CoreAnimation's AppleDisplay/IOMFBDisplay usage of these (constructor, first swap, vsync), then IOSurface.framework's IOSurfaceRoot selectors.
- **GUI PLAN (decided 2026-10-16): CPU rendering + kernel IOMobileFramebuffer.** User: CPU rendering is fine for now (goal = prove the GUI runs), may later research an Apple-style GPU driver for the Adreno 618 -> keep display output and renderer separable. QuartzCore findings (symbols from the cache's .symbols subcache: `ipsw dyld symaddr research/dsc/dyld_shared_cache_arm64 --image QuartzCore`; strings: `ipsw dyld macho ... QuartzCore --strings`):
  - Renderers: `sw_new_context` (CA::OGL::SWContext, full CPU renderer incl. blur, images, IOSurface-backed surfaces, make_buffer_current(WindowServer::Surface)), `gles_new_context`, `metal_new_context`, `new_null_context`. Env knobs include CA_ENABLE_OGL, CA_DISPLAY_TYPE, CA_FORCE_LOCAL_SERVER, CA_FORCE_TIMER, CA_CANVAS_WIDTH/HEIGHT, CA_MAIN_DISPLAY_SCALE/ORIENTATION, CA_DISABLE_RENDER, CA_ALWAYS_RENDER (selection logic not traced yet).
  - `-[CAWindowServer _detectDisplays]` (0x1884e3150) iterates static tables `open_funcs`/`count_funcs` = AppleCLCDDisplay, AppleRGBOutDisplay, AppleWirelessDisplay only; each `count()` = `display_count_of_type(IOMFBDisplayType)` over **`IOMobileFramebufferCreateDisplayList()`**, `open(i)` = `create_display_of_type` -> `CA::WindowServer::AppleDisplay(CFString name, ..., IOMFBDisplayType)` (an IOMFBDisplay driven by IOMFBServer: vsync_callback, frame_info_callback, swaps). `CA::WindowServer::VirtualDisplay` exists but is never auto-detected (explicit API only). => the main display MUST come from an IOMobileFramebuffer kernel service.
  - NEXT: reverse IOMobileFramebuffer.framework: IOMobileFramebufferCreateDisplayList / IOMobileFramebufferOpen (service matching, display type property), the user-client selectors used by IOMFBServer (display size/modes, swap begin/set-layer/end with IOSurface ids, vsync notifications), then the IOSurface kernel side (IOSurfaceRoot user client: create/lookup/lock, memory mapping) that both IOMFB swaps and CA surfaces need. Kernel: SWEET IOMobileFramebuffer service that copies the swapped IOSurface to the 1080x2400 framebuffer at 0x9c000000.
- **logd fixed; backboardd = DISPLAY WALL (boot 0045n on v7, 21:08:57 UTC, frames VID_20261016_230850 00:55-01:28, slide 0x4c3ec000, `research/crash-0045n-v7.txt`).** No `CRASH logd` any more; new daemons run (runningboardd, WirelessRadioManagerd, networkserviceproxy, dasd, cloudpaird, magicswitchd, atc, askpermissiond, ManagedSettingsAgent, containermanagerd uses AKS 0/17). New: locationd sig 11 at CFRunLoopAddSource+132 (NULL source) from its main+0x2af138 in a dispatch_once. **backboardd** sig 6: abort <- std::terminate <- _objc_terminate <- dispatch_once <- main+0x9334 = the "start %{public}@..." wrapper (0x100009264) for **"window server"** (block 0x10000a770 -> dispatch_once body 0x10001d7f0 = StartWindowServer): MTLSetShaderCachePath, `[CAWindowServer serverWithOptions:@{kCAWindowServerDisableUpdatesOnMainDisplay: @YES}]`, `setRendererFlags:`, **`mainDisplay`** -> `displayId` -> `[CADisplay displayWithDisplayId:]`, setWindowServerDisplay:, bounds, pointScale, currentMode, preferredScale, nativeOrientation, touchScales... With no display, mainDisplay is nil and it throws. (HID system and GS start fine before it.) SpringBoard dies on the same missing display (FBSDisplayMonitor). QuartzCore display backends (from the cache's .symbols subcache, `ipsw dyld str`): `CA::WindowServer::AppleCLCDDisplay` (IOMobileFramebuffer hardware) and **`CA::WindowServer::VirtualDisplay`** (open(), new_server, clone_update). `CA_DISPLAY_TYPE` and `CA_FORCE_LOCAL_SERVER` strings exist in QuartzCore but have no direct xref (likely read via a table of CA_* env names). NEXT: find how CA::WindowServer::Server enumerates displays (IOMobileFramebuffer services vs VirtualDisplay / CA_DISPLAY_TYPE) and choose: (a) kernel IOMobileFramebuffer service + IOSurface, or (b) a VirtualDisplay rendered by CA's CPU path (CA::OGL::SW) and copied to the framebuffer.
- **watchdogd + CommCenter + identityservicesd fixed (boot 0045n on v6, 20:41:30 UTC, frames VID_20261016_224133 00:39-01:13, slide 0x20fec000).** `SWEET WDT: watchdogd sel 0 in 0/0 out 1/0 -> ok`, no watchdogd/CommCenter/identityservicesd crashes (CommCenter/identityservicesd now call AKS 0/17/7). usermanagerd boot task runs (UMD_INIT creates primary session uid 501 "mobile", personas 99 System and 199 Default registered with the kernel); `Failed to atomically swap writing file /private/var//keybags/usersession.kb: Operation not supported (45)` (HFS lacks the atomic swap rename; non-fatal so far). Remaining: SpringBoard (FBSDisplayMonitor, no display), backboardd (uncaught exception), mediaserverd, lockdownd (crash inside obfuscated code, main+0x4c1b4?), logd. **logd**: main+0x18160 = `BUG IN LIBTRACE: Failed to migrate directory` from 0x10001801c(dir 0): 0x100016538 requires the dir to exist with uid/gid/mode from the table at 0x10002df14 (0: /private/var/db/diagnostics 272:272 0751, 1: /private/var/db/uuidtext 272:272 0755, 2: /private/var/db/diagnostics/timesync 272:272 0755) plus a `.migrated` file, else XPC "operation 6" to a helper and crash. **Image v7** = v6 + those dirs/markers (also in mkiosroot.sh), SHA256 in `ios16-root-20H392-v7.img.sha256`, `.simg` ready. Boot with `shim/out/shim-boot-0045n.img`.
- **Exit-reason text works (boot 0044n, frames VID_20261016_221726 00:32-00:53, slide 0x22d5c000).** CommCenter/identityservicesd: `couldn't dlopen libobjc-trampolines.dylib: dlopen(/usr/lib/libobjc-trampolines.dylib, 0x0106): tried: '/usr/lib/libobjc-trampolines.dylib' (no such file, not in dyld cache)`: the file only exists in the OS cryptex and dyld does not search cryptexes at ignition_level=1. 19 cryptex files have no root counterpart (OS: DriverKit dyld cache + .symbols, VisualTestKit, libffi-trampolines, libobjc-trampolines, libstdc++ 6.0.9 + 2 symlinks; App: SafariSupport.bundle, AuthenticationServicesAgent, com.apple.Safari.History, passwordbreachd, safarifetcherd, webbookmarksd, webinspectord, webpushd) -> hard-linked (symlinks copied: Linux hfsplus cannot hard-link symlinks); `tools/mkiosroot.sh` does it generically. watchdogd still crashed: the `-wdt_no_pmu` / `/arm-io/wdt no-pmu` check (0x10000a01c) only runs when os_variant_has_internal_diagnostics; otherwise 0x100009b18 looks up IOServiceMatching("IOService") + IOPropertyMatch {IOPMUPrimary: 1} (NSConstantDictionary) and crashes if absent, then IORegistryEntrySetCFProperty(boot stage 0xff) (failure only logged). Patch **0045**: IOWatchdog sets IOPMUPrimary = 1 and accepts setProperties; CI `38961814194` -> `xnu/out-0045`. **Image v6** = v5 + the 19 cryptex links, SHA256 7c610c6a...297a, `ios16-root-20H392-v6.simg` (full flash needed). Boot image `shim/out/shim-boot-0045n.img` (0045 + sweet-0044hi.adt). Still open: SpringBoard (no display), backboardd (uncaught exception, reason none), mediaserverd (Fig NULL dict), logd (main+0x18160), lockdownd (main+0x4c1b4).
- **System survives daemon crashes (boot 0043p, video frames VID_20261016_215006 00:25/00:42/00:54).** With the v5 plist patch no panic: launchd keeps launching (runningboardd, powerd, tccd, healthd, peopled, cryptexd, routined, aksd, mediaremoted, familynotificationd, nanoprefsyncd, navd, cloudpaird, passd, amsaccountsd, accessoryupdaterd, wcd ...). Shared cache slide that boot 0x406b4000 (`research/crash-0043p.txt`). watchdogd still crashed at main+0xb82c from the PMU step: `-wdt_no_pmu` is only honored when os_variant_has_internal_diagnostics; customer builds read `no-pmu` from IODeviceTree:/arm-io/wdt (IORegistryEntrySearchCFProperty) -> mkadt adds /arm-io/wdt {no-pmu}. **cryptexd** sig 6: abort_with_payload <- os_crash_fmt <- `__darwin_arm_secure_boot_chip.cold.7` ("panic: failed to get crypto algorithm") <- `_img4_chip_select_personalized_ap`: reads /chosen use-ddi-secure-boot, allow-ecid-mismatch, crypto-hash-method ("sha1" | "sha2-384"), /chosen/asmb lp-smb0/1 -> mkadt adds crypto-hash-method "sha2-384". **identityservicesd** sig 6 = same `_objc_fatal` in imp_implementationWithBlock as CommCenter (block trampolines; message needed). lockdownd sig 5 at main+0x4c1b4. Patch **0044**: crash report adds `CRASH name reason ns N code X: text` (exit reason description = abort_with_payload text). CI `38959096811` -> `xnu/out-0044`, QEMU OK. Image `shim/out/shim-boot-0044n.img` = 0044 + `shim/out/sweet-0044hi.adt` (wdt no-pmu, crypto-hash-method) + cmdline (wdt=-1, no -wdt_no_pmu).
- **First symbolicated daemon crashes (boot 0043u on journaled v4, 19:38:53 UTC; video frame chat image 36; transcribed in `research/crash-0043u.txt`; shared cache slide 0x40d60000 for every process).** (Gemini's video transcription invented values, use frames only.) `tools/sweet-crash.py research/dsc/dyld_shared_cache_arm64 x research/crash-0043u.txt`:
  - **watchdogd** pc main+0xb82c (`_os_crash` trap helper) from 0x100009bb0 = set PMU boot stage via IORegistry (no PMU) -> fix: boot-args `wdt=-1 -wdt_no_pmu` (Apple's own test mode writes "%s wdt=-1 -wdt_no_pmu"; watchdogd logs "skipping setting PMU boot stage because -wdt_no_pmu found in boot-args or no-pmu found in EDT"). Kernel effect of wdt=-1: sched hygiene debug off, zone_exhausted_timeout -1 (harmless).
  - **SpringBoard** sig 5 in `-[FBSDisplayMonitor _initWithBookendObserver:transformer:]+1160` <- `+[FBDisplayManager sharedInstance]` <- `FBSystemShellInitialize` <- `SBSystemAppMain`: no main display. GUI WALL: display service (IOMobileFramebuffer / CoreAnimation display).
  - **backboardd** sig 6: abort <- std::terminate <- _objc_terminate (uncaught exception; message not shown).
  - **CommCenter** sig 6: `_objc_fatal` in `imp_implementationWithBlock` (from `+[_PFRoutines initialize]`, CoreData): objc block trampolines cannot be allocated -> likely kernel gap (trampoline page remap); will hit many processes.
  - **mediaserverd** sig 11: CFDictionaryGetValue(NULL) in FigNotificationListenerStartNotifications (routing session manager).
  - **logd** sig 5 at its main+0x18160 (bt main+0x9dfc); lockdownd sig 5 (not yet symbolicated).
  - Image v5 = v4 + launchd.plist (`/System/Library/xpc/launchd.plist`, contiguous at image offset 0x1e025f000, 1456980 bytes) with the 7 `_PanicOnCrash` keys renamed `_PanicOnCrasX` in place (raw image patch, no metadata change) -> `diff-v4-v5.simg` = 7 blocks; v5 SHA256 78f96974...185a. Boot image `shim/out/shim-boot-0043p.img` = 0043 + `wdt=-1 -wdt_no_pmu`.
- **0043 console crash reports (QEMU verified); image `shim/out/shim-boot-0043u.img`; NEXT: flash v4 + boot 0043u.** Boot 0042u (video photo IMG_20261016_211646): short exec lines work; watchdogd crashes with NO `SWEET WDT:` line (fails before its first IOWatchdog call: lookup or IOServiceOpen, or elsewhere); lockdownd, SpringBoard, mediaserverd, CommCenter, identityservicesd, backboardd, watchdogd all crash repeatedly ("Too many corpses being created" = corpse limit, no crash reports). AKS callers: lockdownd (0, 7), imagent/sleepd (0, 17, 7), backboardd (0, 17), UserEventAgent (0, 7, 102, 103 -> unsupported). Patch **0043**: `sweet_crash_log` (osfmk/kern/exception.c, called from proc_prepareexit for crash exits on the current proc) prints `CRASH name[pid] sig S code (exc<<32|code) sub X slide SR mh MH`, `CRASH name pc lr sp fp far`, `CRASH name bt` (10 fp frames); AKS sel 103 notify_state_is_set -> 0. CI `38954520419` -> `xnu/out-0043`. QEMU test: init forks, child `brk #1`: `CRASH launchd[2] sig 5 code 0x600000001 sub 0x1000004f0 slide 0x0`, pc correct, parent keeps running (pid 1 crashes panic before proc_prepareexit, so test with a child). `tools/sweet-crash.py CACHE ROOT [report]` symbolicates typed-in CRASH lines (`ipsw dyld a2s` with addr - slide; main binary offsets = addr - mh + 0x100000000).
- **v3 reflashed 18:50-18:55 UTC (`research/flash-userdata-v3b.log`, 24/24 OKAY); 0042u booted 19:01:17 UTC on the clean disk (`research/boot0042u-2.log`), SLOW MO VID pending (watchdogd failure reason).** ABL hangs on the first `fastboot boot` after every big flash; user re-enters fastboot. User gave standing approval to reflash/boot without asking (memory standing-flash-approval). Commits now end with `Co-Authored-By: dipa-studio <183933817+dipa-studio@users.noreply.github.com>` (user request; never a Claude trailer).
  - watchdogd flow: connect_to_kext (0x100005408): IOServiceGetMatchingService("IOWatchdog") fails -> "failed to discover" + _os_crash; IOServiceOpen(type 1) fails -> "IOServiceOpen failed with error : 0x%x" + _os_crash. Then sel 0 (out 1 scalar): 0 -> "userspace monitoring disabled", 0x100009bb0, sleep 2, exit(0); nonzero -> "userspace monitoring enabled", normal operation.
  - **Image v4 (JOURNALED):** `tools/mkiosroot.sh` now does `mkfs.hfsplus -J`, mounts with `-o loop,force`, adds the /System/Library/Caches/com.apple.dyld hard links (44) and /private/var/keybags/systembag.kb (0700/0600 root). Built from the IPSW dmgs (OS 087-86698-044, SystemOS 087-86593-047, AppOS 087-86715-047) -> `/run/media/dipa/android/ios-sweet-ipsw/ios16-root-20H392-v4.img` SHA256 fba4aeae...ec0f9 + `.simg`. Header: attr 0x80002100 (unmounted, journaled), journal info block 129, journal 8 MiB at 532480 flagged need-init. Linux `fsck.hfsplus -n` reports "Volume header needs minor repair" on any fresh journaled volume even after -y (quirk). QEMU: 64 MB journaled test root (`rd=md0 rootrw=1`, 0042 kernel): `hfs: Initializing the journal (joffset 0x3000 sz 0x80000)` -> mounted -> init runs, no panic. NEXT: flash v4 (full), boot 0042u.
- **SPRINGBOARD STARTS (boot 0041u 18:39:53 UTC, photo IMG_20261016_204142).** backboardd, bluetoothd, fairplayd.H2, SpringBoard (pid 111, crashed: "Too many corpses"), xpcproxy run; `SWEET AKS: backboardd sel 0 -> 0`, `sel 17 in 1/0 out 0/4096 -> 0`. Panic: watchdogd[113] exited, namespace 2 subcode 5 (SIGTRAP = its _os_crash): watchdogd crashes on purpose when IOServiceGetMatchingService("IOWatchdog") fails ("connect_to_kext() unexpectedly failed") or IOServiceOpen(type 1) fails ("IOServiceOpen failed with error"); IOWatchdog DOES register (QEMU msgbuf: `SWEET WDT: IOWatchdog registered`), cause not on screen yet -> need video. Note `wdt_test=no_user_checkin` makes watchdogd log "detected testing boot-args to not run, exiting" (path not reached here?). **HFS CORRUPTION:** `hfs_swap_BTNode: offset #0 invalid (0xBC1D) (blockSize 0x2000 numRecords 81)`, `node=19677 fileID=4` (catalog), `hfs_mark_inconsistent` repeated. Likely cause: non-journaled HFS + unclean panics while writing (0038e wrote a 2.7 GB core then panicked; every boot since ends in panic). Plan: reflash v3 (clean), longer term HFS journaling. Patch **0042**: one short `exec NAME` console line instead of the 3-line "Allowing spawn of iOS binary" notice; CI `38949451276` -> `xnu/out-0042`; image `shim/out/shim-boot-0042u.img` (same cmdline as 0041u).
- **LAUNCHD DAEMONS RUN (boot 0039u, 18:29:13 UTC, photo IMG_20261016_203052).** With `launchd_unsecure_cache=1` all boot tasks pass and launchd starts LaunchDaemons (pids > 100: identityservicesd 114 and lockdownd 106 crash, "Too many corpses being created"). Fatal: `watchdogd: ERROR: failed to discover watchdog KEXT service` -> exit (namespace 2 = signal, subcode 5) -> `_PanicOnCrash` panic. watchdogd: IOServiceMatching("IOWatchdog"), IOServiceOpen type 1, IOConnectCallScalarMethod sel 0/1 (check in)/3/4 (disable/enable userspace monitoring)/5, IOConnectCallStructMethod sel 2 (1 KiB in) and 9 (small out); VM path ("detected virtual machine environment and no watchdog KEXT found, exiting...") only when it detects a VM. Console also flooded with `hfs: set hardlink bit on vol=iOSRoot cnid=321318` (Linux-made hard links lack kHFSHasLinkChainBit; repaired only in memory on each lookup). Patches **0040** (`iokit/Kernel/arm/SweetWatchdog.cpp`: IOWatchdog + IOWatchdogUserClient, all selectors succeed with zeroed outputs, each logged once as `SWEET WDT: ...`) and **0041** (sweet_hfs hfs_catalog.c: the three link-repair printfs limited to 8 per boot); CI `38948245372` PASSED -> `xnu/out-0041` (QEMU regression OK). Image `shim/out/shim-boot-0041u.img` (0041 + sweet-0038hi.adt + ufsrw rootrw + launchd_unsecure_cache=1) booted 18:39:53 UTC (`research/boot0041u.log`), photo pending.
- **v3 FLASHED + keybag passes; next wall AMFI (launchd_cache_loader).** User said "flash, nothing to lose": `fastboot -S 512M flash userdata ios16-root-20H392-v3.simg` 17:51:52-17:57:01 UTC, 24/24 chunks OKAY (`research/flash-userdata-v3.log`). userdata = v3 (SHA256 fa84274c...22df) until the next rw boot. ABL fastboot then hung ("Sending" forever, `reboot bootloader` timed out) until the user re-entered fastboot by hand (common Xiaomi ABL crash). Boot 0038e 18:06:15 UTC (`research/boot0038e-3.log`), photos IMG_20261016_200812/200838: keybag OK, then boot tasks tzinit (`Bad zoneinfo link`, resets to system partition, OK), finish-restore, finish-demo-restore, sysstatuscheck, prng_seedctl (`failed to load kernel prng seed`, `failed to load virtual random (-147)`, AllowCrash), auearlyboot, then **launchd_cache_loader: `abort: Unable to find AMFI`** -> 2.7 GB core written to /cores in 91 s -> launchd panic `launchd_cache_loader[22] exited -- exit reason namespace 7 subcode 0x1`. launchd_cache_loader: SecStaticCodeCheckValidity of /System/Library/xpc/launchd.plist with detached .sig, then IOServiceMatching("AppleMobileFileIntegrity") + IOServiceOpen type 0 + IOConnectCallMethod sel 6 (1 scalar = 1, struct in = cdhash) = trust the cdhash, then sends the cache to launchd. Boot-arg `launchd_unsecure_cache=1` skips signature + AMFI ("Using unsecure cache"); the value is parsed with strtoul base 10 (helper 0x100002da8), so a path = 0 = off: boot 0039w (18:17:13 UTC, `=/System/Library/xpc/launchd.plist`, photo IMG_20261016_202008) still aborted `Unable to find AMFI` (core dump now skipped: `Failed to generate core file ... error 14`, so 0039 works). Image `shim/out/shim-boot-0039u.img` uses `launchd_unsecure_cache=1`. Patch **0039**: do_coredump = 0 on SWEET (kern.coredump sysctl still works); CI `38945267341` -> `xnu/out-0039` (_do_coredump now in __common). Image `shim/out/shim-boot-0039w.img` = 0039 + sweet-0038hi.adt + ufsrw rootrw + `launchd_unsecure_cache=/System/Library/xpc/launchd.plist`. TODO later: real AppleMobileFileIntegrity IOService (sel 6 trust cdhash etc.).
- **Image v3 ready, awaiting user "flash".** Boot 0038w 17:38:10 UTC, photo (chat image 30): `SWEET AKS: keybagd sel 0 -> 0x0`, `sel 14 out 1/0 -> 0x0` (x2), `MKB_INIT: mount is with NO CPROTECT ... does not support Data Protection`, `System Keybag loaded`; then keybagd still opens /private/var/keybags/systembag.kb (0x100012d3c, for BackupKeyBagKeys) -> ENOENT, `no-effaceable-storage` not set -> `Can't load the keybag. tears in rain... Time to die` -> `FATAL KEYBAG ERROR: kb_load` -> reboot -> Halt/Restart Timed Out panic. Fix: ADT `/defaults/no-effaceable-storage` (mkadt.py; `shim/out/sweet-0038hi.adt`, `research/q0038-hi.adt`, QEMU OK) + file `/private/var/keybags/systembag.kb` (0600 root, dir 0700; XML plist {KeyBagKeys: data}). **v3 image** `/run/media/dipa/android/ios-sweet-ipsw/ios16-root-20H392-v3.img` = v2 + that file, fsck OK, SHA256 fa84274c...22df; `ios16-root-20H392-v3.simg` (img2simg: zero blocks become FILL chunks, so a full flash overwrites every block the rw boots changed). Flash: `fastboot -S 512M flash userdata ios16-root-20H392-v3.simg`, then boot `shim/out/shim-boot-0038e.img` (0038 + sweet-0038hi.adt + ufsrw=1 rootrw=1).
- **0038 AppleKeyStore (CI 38938744130 PASSED -> `xnu/out-0038`; QEMU msgbuf: `SWEET AKS: AppleKeyStore registered (no passcode, unlocked)`; phone image `shim/out/shim-boot-0038w.img` booted 17:38:10 UTC, `research/boot0038w.log`, photo pending).** QEMU full kernel log trick (fb.txt is only the last screen): `llvm-nm KERNEL | grep _msgbufp` -> `--hmp "x /1gx ADDR"` gives struct msgbuf address (static, 0xfffffe0007b56678 on 0038) -> `--hmp "x /3gx STRUCT"` gives bufc (3rd quad) -> `--hmp "memsave BUFC 0x20000 \"FILE\""` (quote the file name), `tr -d "\0" < FILE`. Same inputs give the same addresses. Boot 0037w 17:08:35 UTC, photo IMG_20261016_191052: bindfs fixed mount; mount-phase-1/2 pass; `cc_fips_test` boot task: all corecrypto FIPS POST tests PASSED in userspace; then keybag boot task `keybagd --init`: `MKB_INIT: FATAL KEYBAG ERROR: failed to load system bag`, `Could not get options entry from the device tree` (x2, IODeviceTree:/options = NVRAM, non-fatal), `REBOOTING INTO RECOVERY MODE` -> reboot -> panic `Halt/Restart Timed Out @IOPlatformExpert.cpp:884` (no restart path on SWEET).
  - keybagd (static libaks): load_devicebag (0x100012c30) calls aks_get_system (sel 14, 0-1 scalar in, 1 out) and loads /private/var/keybags/systembag.kb only if the result is 0xe00002f0 (NotFound); any other error -> fatal; SUCCESS -> skip the file (userspace-reboot path). systembag.kb is a plist {KeyBagKeys}; decrypted with effaceable storage unless IODeviceTree:/defaults has `no-effaceable-storage`. Image has no /private/var/keybags. has_data_protection: statfs of /private/var; no cprotect on our HFS -> device-bag volume mapping skipped.
  - libaks connection: IORegistryEntryFromPath / IOServiceMatching("AppleKeyStore"), IOServiceOpen type 0, then selector 0 (no args) must succeed.
  - **AppleKeyStore selector map (iOS 16.7 AppleKeyStore.framework, via `ipsw dyld disass`):** 0 open, 2 create_bag, 3 save_bag, 4 unload_bag, 5 set_system_with_passcode, 6 load_bag, 7 get_lock_state (1 in, 1 out; bit 2 = unlocked since boot), 9 unlock_device, 10 wrap_key, 11 unwrap_key, 12 unlock_bag/test_stashed_kek, 13 lock_bag, 14 get_system, 15 change_secret_se, 16 internal_state, 17 get_device_state (1 in, struct out <=4K: DER SET of SEQUENCE{UTF8 key, INTEGER}: ss state, sls lock_state (MKBGetDeviceLockState returns it), sb backoff, sbo, sfa failed attempts, sfao, sgs generation, sas assertions, sgpe grace, srcd countdown, sr reserved), 18 recover_with_escrow_bag, 19 obliterate_class_d, 20 drain_backup_keys, 21/22 set/clear_backup_bag, 23 get_bag_uuid, 24 rewrap_key_for_backup, 26/27 assert_hold/drop, 30/31 set/get_configuration, 33-37 stash, 38 auth_token_create, 40 generation, 41 fdr_hmac_data, 42 verify_password, 43 _aks_operation, 44 remote_session, 49/50 signing keys, 51/53/54 stash enable/persist/escrow, 55 unload_session_bags, 57/58 remote peer, 59-62 smartcard, 63 migrate_s_key, 65 set_keybag_for_volume_with_cookie_persona, 66/67 sync bags, 68 copy_volume_cookie_persona, 69-73 se_*, 74-79/84/85/99 fv_* (FileVault/VEK), 80/81 absinthe, 82 make_public_backup_bag, 83 drop_auxiliary_auth, 86 kext get/set options, 87 invalidate_bag, 88-91/94/95/106/107 se_*, 92 lower_iteration_count, 93 get_internal_info, 96-98/117 keybag_persona create/list/delete, 100/101 assert promote/consume, 102/103 notify_state set/is_set, 104 fairplay, 105 change_secret_epilogue, 108 delete_xart_leak, 110-113 backup volume, 114 sealed_hashes_set, 115 prewarm_sps, 118-128 AKSIdentity*/AKSGetLastUser.
  - Patch **0038**: `iokit/Kernel/arm/SweetKeyStore.cpp` (class AppleKeyStore on IOResources, IOUserClientClass AppleKeyStoreUserClient; personality in KernelConfigTables.cpp): 0/4/5/9/12/13/26/27/55/102 success, 14 -> handle 0, 7 -> 0x4, 17 -> DER state (ss 4, sls 0), others kIOReturnUnsupported; logs `SWEET AKS: <proc> sel N arg0 in a/b out c/d -> ret` for every call.
  - Tools: shared cache copied to `research/dsc/` (git-ignored; ipsw needs a writable dir for its .a2s symbol cache); `ipsw dyld disass research/dsc/dyld_shared_cache_arm64 --image AppleKeyStore|MobileKeyBag`; scratchpad `annot2.py BIN DIS FIXUPS` annotates llvm-objdump output with strings and import names (`ipsw macho info --fixups`).
- **0037 bindfs (phone boot 0037w pending photo).** Boot 0036mw 16:57:47 UTC, photo IMG_20261016_190102: WRITABLE ROOT WORKS: `/dev/ufsroot0 on / (hfs, local, noatime)` after mount_hfs update (GetMasterBlock EBUSY harmless), coredump of mount written to /cores (rw). Then `mount: failed to mount /private/preboot/5CBE3601.../usr/standalone/firmware -> ...: Operation not supported by device (19)` -> exit 74 -> launchd panic `mount[2] exited`. Cause: the macOS-derived config had nullfs but no bindfs (ENODEV = unknown fs type). Caller passes env 0 -> bind not required, ENOENT (missing source dir) tolerated. Patch **0037** adds `bindfs` to FILESYS_BASE in MASTER.arm64.sweet; CI `38936550483` -> `xnu/out-0037` (bindfs_vfsops present; QEMU probe regression OK). Image `shim/out/shim-boot-0037w.img` (0037 + sweet-0036hi.adt + ufsrw=1 rootrw=1) booted 17:08:35 UTC (`research/boot0037w.log`). NOTE: userdata has now been modified by rw boots; it no longer equals the v2 image, so sparsediff with v2 as OLD is not safe any more (full reflash or a new baseline needed).
- **0036 phone: launchd boot tasks run; mount -P 1 needs /chosen/boot-manifest-hash.** Boot 0036hr 16:15:32 UTC, photo IMG_20261016_185236: platform check passes; fsck boot task runs (`fsck: not booting main or diagnostic OS. Skipping fsck on OS container`); mount-phase-1: `failed to get filesystem info` x2 (no IODeviceTree:/filesystems/fstab, non-fatal), `mount: data volume missing, but not required in env: 0`, mount_hfs update of /: `GetMasterBlock: Error 16 opening /dev/ufsroot0` (EBUSY, mounted block dev, non-fatal) then mount() EROFS (read-only boot) -> `mount: / failed with 1`; then `failed to get boot-manifest-hash` -> errx exit 66 -> launchd panic `mount[3] exited`. /sbin/mount: fn 0x100005f90 reads IODeviceTree:/chosen boot-manifest-hash (hex), bindfs-mounts /private/preboot/<HEX>/usr/standalone/firmware (ENOENT tolerated unless required). `tools/mkadt.py` now adds `boot-manifest-hash` = SHA-384("sweet boot manifest") (5CBE3601...5205). ADTs `shim/out/sweet-0036hi.adt`, `research/q0036-hi.adt` (QEMU probe OK, csops 0x26000001). Image `shim/out/shim-boot-0036mw.img` (0036 + new ADT + ufsrw=1 rootrw=1), booted 16:57:47 UTC (`research/boot0036mw.log`): FIRST WRITABLE BOOT of userdata (restore source: v2 image on SSD).
- **0036 CS_SIGNED (phone boot 0036hr pending photo).** Phone boot 0035hr 2026-10-16 15:57:02 UTC (`research/boot0035hr.log`, photo IMG_20261016_180249): highmem works on hardware; shared cache maps (trust-cache warnings only), Apple launchd runs (`Darwin Bootstrapper Version 7.0.0`, `entering ondemand mode`), starts boot task fsck, then userspace panic `boot task is not a platform binary (fsck, /sbin/fsck)`. launchd+0x3fea0: `csops(pid, CS_OPS_STATUS)` must have bit 0x04000000. Cause: nothing set CS_SIGNED (AMFI does it in vnode_check_signature), so csproc_get_blob() returns NULL for every process and csops never reports CS_PLATFORM_BINARY (also breaks per-process cdhash/entitlement queries). QEMU probe init (`csops` status printer, scratchpad csq/) on 0035: `0x02000001`; patch **0036** (`*cs_flags |= CS_SIGNED` in the SWEET AMFI hook), CI `38929635791` -> `xnu/out-0036`: `0x26000001`. Images `shim/out/shim-boot-0036hr.img` / `-0036hw.img` (same cmdlines as 0035). 0036hr booted 16:15:32 UTC (`research/boot0036hr.log`). Next launchd boot tasks (embedded __config plist): fsck -qL and mount -P 1/2 (RequireSuccess); no /etc/fstab on the image.
- **0035 ENTITLEMENTS + PLATFORM BINARIES (QEMU verified).** `xnu/patches/0035-sweet-amfi-entitlements-platform-binaries.patch`: new `iokit/Kernel/arm/SweetEntitlements.cpp` (OSObject subclass: OSDictionary from OSUnserializeXML of the signature's XML entitlements + original XML for CS_OPS_ENTITLEMENTS_BLOB); `bsd/kern/sweet_amfi.c` answers queryEntitlementBoolean/String(+WithProc, string also matches array members), copyEntitlementAsOSObject(+WithProc, retained), asdict (retained), get_xml (kalloc_data copy); built-in MAC policy "SWEET AMFI" (registered from bsd_init before vfs/exec) with mpo_vnode_check_signature: every signed binary on the MNT_ROOTFS mount gets CS_PLATFORM_BINARY (stand-in for AMFI's static trust cache: iOS system binaries are ad-hoc, cd_flags 0x2, platform byte 0), and attaches entitlements ONLY for the writable copy (cs_blob != csb_ro_addr; revalidation passes the RO blob). LESSON: first version attached in adjustContextWithoutMonitor -> QEMU `unable to adjust OSEntitlements context without monitor: 53` because ubc_cs_convert_to_multilevel_hash (4K-page signatures on 16K kernel) sets csb_entitlements_blob = NULL; ALL iOS 16 binaries (launchd, backboardd, SpringBoard) use 4K code pages, so this would have broken launchd on the phone. Boot-arg `sweet_amfi_debug=1` logs `SWEET AMFI: <ident>: N entitlements (test: ...)`. `tools/mkinit.py OBJ OUT [ENTS.plist]` adds an XML entitlements blob (special slot -5; default output byte-identical). QEMU `research/q0035-ent` (RAM disk `research/root-hfs-ent.img`, init with 3 test entitlements, highmem): `org.sweet.init: 3 entitlements (test: bool 1 string 1 array 1)` then init PID 1. MAC policies loaded: 0034 = 1, 0035 = 2 (QMP `mac_policy_list`). CI `38909807230` -> `xnu/out-0035`. Phone images: `shim/out/shim-boot-0035hr.img` (highmem, ro), `-0035hw.img` (highmem, +ufsrw=1 rootrw=1), `-0035r.img` (low mem fallback).
- **PHONE TEST ORDER (updated):** 0035hr -> if instant reset, 0035r -> then 0035hw.

- **HIGHMEM: XNU in the upper DDR bank, ~3.95 GiB (was 1.2 GiB).** Live FDT memory = <0x80000000 2G> + <0x1_00000000 0xfcc00000>; all fixed reserved-memory carve-outs are in the low bank (highest: ramdump_fb 0xaf000000, rmtfs ~0xfde01000), dynamic pools have alloc-ranges <= 0xffffffff, UFS node has no `iommus` (Linux DMAs anywhere). `tools/mkadt.py --highmem` sets /chosen dram-base 0x100000000 dram-size 0xfcc00000; `tools/mkpayload.py` now takes phys_base/mem_size from the ADT (default payloads byte-identical, verified); `tools/qemu-sweet.py` sizes -m from the payload (8G for highmem). Patch **0034** (`0034-sweet-ufs-dma-above-4g.patch`): UFS refuses DMA memory above 4G without UFSHCI CAP.64AS (bit 24), logs `DMA at 0x...`. CI `38905889883` success -> `xnu/out-0034`. **QEMU verified** (`research/q0034-hi`, ADT `research/q0034-hi.adt` --qemu --highmem, HFS RAM disk): phys_base 0x100000000, init PID 1 heartbeat, no panic; `max_mem` = `mem_size` = 0xfcc00000 read via QMP (`research/q0034-hi-mem`). Phone images: `shim/out/shim-boot-0034hr.img` (read-only) / `-0034hw.img` (+ufsrw=1 rootrw=1), ADT `shim/out/sweet-0034hi.adt` (asmb SIP + sweet-ufs + highmem). PHONE RISK: unknown runtime TZ/XPU protection in the upper bank would show as an instant reset; fall back to 0033r/w. Watchdog ruled out for the overnight reset: msm-watchdog bark is 20 s (qcom,bark-time 0x4e20) yet panic screens stay up for many minutes.

- **Offline research 2026-10-16 (user away, phone unavailable). Images rebuilt** `shim/out/shim-boot-0033r.img` / `-0033w.img` now also carry `wdt_test=no_user_checkin`. NEXT ON PHONE: boot 0033r (expect past in6_nigroup), then 0033w (first writes: rw root fixes HFS link-chain bits itself and gives /var for launchd sockets /var/run/syslog, /var/run/lockdown.sock).
- **launchd.plist** (`/System/Library/xpc/launchd.plist`, compiled; 532 daemons, 66 RunAtLoad/KeepAlive, list in scratchpad `early-daemons.txt`). `_PanicOnCrash` daemons: containermanagerd/usermanagerd (InternalOnly), lockdownd/remoted/trustd/remotepairingdeviced (AutomationOnly), **watchdogd unconditional** (KeepAlive SuccessfulExit=false). watchdogd needs IOKit `IOWatchdog` kext service; if absent it exits only when `kern.hv_vmm_present` (ADT `/defaults/vmm-present`, hvg_sysctl.c) or with boot-arg `wdt_test=no_user_checkin` ("detected testing boot-args to not run, exiting"; reads kern.bootargs). Using the boot-arg (vmm-present would change many daemons; keep as an option).
- **GUI path research (QuartzCore in the shared cache, `ipsw dyld str CACHE STR`, ~10 s/search):** CA::WindowServer has IOMFBServer/IOMFBDisplay (Apple DCP/IOMobileFramebuffer), AppleCLCDDisplay, AppleRGBOutDisplay, **VirtualServer/VirtualDisplay** and **MemorySurface**, EAGLServer. Renderers: CA::OGL::MetalContext, GLContext and a **CPU software rasterizer CA::OGL::SW** (samplers/blend modes; "image is too large for software renderer"). Env knobs: `CA_ENABLE_OGL`, `CA_DISPLAY_TYPE`, `CA_FORCE_LOCAL_SERVER` (249 CA_* vars). Hypothesis (unverified): backboardd's render server could run a VirtualServer/MemorySurface with the SW renderer and we copy the surface to the ABL framebuffer -> needs disassembly of CA::WindowServer server creation. Expected other GUI walls: IOSurface (closed-source kext; needs a reimplementation), IOMobileFramebuffer user client, IOHID touch events, AppleKeyStore/keybag (SEP) for lock state, MobileGestalt answers (AppleCLCD etc.).

- **0032r RESULT (boot 05:07:50 UTC, `research/boot0032r.log`, photo IMG_20261016_071200): SHARED CACHE MAPPED, LAUNCHD RUNS.** With SIP relaxed (ADT asmb) the `not in trust cache` lines are only warnings for every subcache (.31 ... .42.dyldlinkedit); no SIP rejection; libSystem loads; launchd configures networking (`skip attaching fsw to lo0 using legacy TX model`) -> kernel data abort far 0x28 in `SHA1Init` (symbolized as sha1_init) from `in6_nigroup` (IPv6 on lo0): g_crypto_funcs NULL. Kernel addresses are unslid: `~/swift/usr/bin/llvm-symbolizer --obj=KERNEL ADDR` works directly.
- **0032** BearSSL SHA-1 (`0032-sweet-bearssl-sha1.patch`), **0033** BearSSL SHA-384/512 (`0033-sweet-bearssl-sha384-sha512.patch`, BearSSL ctx stored in SHA512_CTX, static-asserted to fit; ubc_subr.c uses SHA-384 for code directories). `0020-stage-bearssl.sh` now also stages hash/sha1.c, hash/sha2big.c, codec/{dec,enc}{32,64}be.c. CI `38854909053` success (0032-only run `38854802073` superseded). Kernel `xnu/out-0033` (SHA1Init -> _br_sha1_init verified by disassembly; nm symbols have a leading underscore). Images (ADT sweet-0032): `shim/out/shim-boot-0033r.img` (read-only), `shim-boot-0033w.img` (+ufsrw=1 rootrw=1). Still NULL g_crypto_funcs users: des, chacha20poly1305, rsa, aesxts, rand, flow_divert.
- `research/check-patch-order.py` now skips patches touching CI-staged sweet_hfs sources (0031) instead of stopping.

- **0031r RESULT (boot 05:03:52 UTC 2026-10-16, `research/boot0031r.log`, photo IMG_20261016_070508): SHARED CACHE FOUND.** dyld now opens `dyld_shared_cache_arm64` (v2 image hard links), kernel refuses to map it: `shared_region: ... map(...'dyld_shared_cache_arm64'): not in trust cache` -> `vnode is not SIP-protected` (vm_unix.c: macOS arm64 path needs trust cache, else root-owned + SF_RESTRICTED unless CSR_ALLOW_UNRESTRICTED_FS) -> `dyld cache '(null)' not loaded: syscall to map cache into shared region failed` -> libSystem not loaded -> coredump to /cores fails error 30 (EROFS) -> panic initproc failed -> "MACH Reboot" (spins; screen kept). Lots of `hfs: set hardlink bit on vol=iOSRoot cnid=... linkid=...` spam (Linux-made hard links lack the link-chain bit; read-only mount cannot persist the fix). FIX: ADT `/chosen/asmb` with `lp-sip0`=0x6f (u64; incl. CSR_ALLOW_UNRESTRICTED_FS) and `lp-sip1`=1 (unauthenticated root), `tools/mkadt.py` -> `shim/out/sweet-0032.adt`. Images with kernel 0031: `shim/out/shim-boot-0032r.img` (read-only) and `shim-boot-0032w.img` (+ufsrw=1 rootrw=1).

- **2026-10-16 morning:** userdata now = **v2** image (`diff-v1-v2.simg` flashed 21:06:50 UTC 2026-10-15, OKAY, `research/flash-userdata-diff-v2.log`); future diffs use `ios16-root-20H392-v2.img` as OLD. Booted `shim-boot-0029k.img` (ignition_level=1) right after (`research/boot0029k-v2.log`); **no photo** (user asleep). Next morning the phone was in PixelOS recovery = some hardware reset (ABL then booted Android, which cannot use userdata). OBSERVATION: our kernel cannot reset the SoC itself (`PE_halt_restart` is never set; reboot/halt print "MACH Reboot"/"CPU halted" and spin), so the reset came from outside XNU: Qualcomm watchdog or a TZ/XPU violation. Unknown which; re-boot 0029k and watch/video until the reset. Do NOT tap factory reset/format data in recovery (would wipe the iOS image).
- **0030** (`xnu/patches/0030-sweet-ufs-writes.patch`, CI `38852655542`): UFS WRITE(10) + read-modify-write for partial 4 KiB blocks + SYNCHRONIZE CACHE (DKIOCSYNCHRONIZE), only with boot-arg `ufsrw=1`; `ufs_write_blocks` re-checks partition bounds before every write (only place data goes out).
- **0031** (`xnu/patches/0031-sweet-read-write-root.patch`, CI `38852837176`): boot-arg `rootrw=1` clears MNT_RDONLY before the root mount (no data volume on sweet: /private/var is on the root; image has no /etc/fstab); Apple HFS accepts a dirty non-journaled ROOT read-write on SWEET (logs "mounting dirty non-journaled root read-write"). Later: journaled HFS for crash safety. Kernel `xnu/out-0031` (CI `38852837176` success, 5m31s; 0030 run cancelled by the newer push). Boot images (phone ADT `sweet-0028.adt`, ramdisk byte-matched): `shim/out/shim-boot-0031r.img` = 0029k args (read-only, ignition_level=1) and `shim/out/shim-boot-0031w.img` = same + `ufsrw=1 rootrw=1`. PLAN: boot 0031r first and film until the reset (diagnose overnight reset), then 0031w (first ever writes to userdata; v2 image on the SSD is the restore source). `research/check-patch-order.py` cannot check 0031 (staged sweet_hfs files are not in its index); CI stage scripts run first, so CI is the check.

- **ignition_level=1 result** (boot 21:01:39 UTC, `research/boot0029k.log`, photo IMG_20261015_230308): preboot/cryptex stages skipped (need >= 2/3), `dylib_cache: finding shared cache on system volume: ignition level = 1, search root fd = 4, subpath = System/Library/Caches/com.apple.dyld/` -> not found -> `ignition boot failed: 19` -> no shared cache -> libSystem not loaded. FIX IN PROGRESS: image v2 = copy of the flashed image + `/System/Library/Caches/com.apple.dyld/` with HARD LINKS to the 44 cryptex cache files (no extra space; avoids symlink-following doubts), then `tools/sparsediff.py ios16-root-20H392.img ios16-root-20H392-v2.img diff.simg` and flash only the diff. Boot with `ignition_level=1` (shim-boot-0029k.img).
- **ignition_level=0 result** (boot 20:58:07 UTC, `research/boot0029j.log`, photo IMG_20261015_230037): all stages skipped as "ignition level insufficient" (hello/preboot/cryptex1 sniff >= 2, select os cryptex path/graft >= 3, **dyld_cache >= 1**), `ignition boot failed: 89`, "ignition partially disabled", then same `Library not loaded: /usr/lib/libSystem.B.dylib (no such file, no dyld cache)`. => dyld gets the shared cache directory from ignition's dyld_cache stage. Next: `ignition_level=1` (`shim/out/shim-boot-0029k.img`) to skip preboot/cryptex stages but run dyld_cache; its log "finding shared cache on %s ... subpath = %s" will show where it searches. If it searches rootfs /System/Library/Caches/com.apple.dyld, add a symlink there (image rebuild; consider a diff-only sparse flash tool to avoid rewriting 12 GB).
- **APPLE dyld/launchd RUNNING (libignition) with `unentitled_ios_sim_launch=1`** (boot 20:53:24 UTC, `research/boot0029i.log`, photo IMG_20261015_225617): kernel prints "Allowing spawn of iOS binary ... boot-arg set to true"; `shared_region: ... check_np ... vm_shared_region_start_address() failed` (no region yet, normal); dyld's built-in **libignition** (Darwin Ignition Sequence 1.0.0, libignition-51~1974; prints rd=ufsroot0, hardware target sweet, ignition level 0x5, platform 0x2, boot spec local, 7 stages): `hello from launchd.1` -> `preboot: mounting preboot` -> `failed to lookup preboot: 25` (ENOTTY: looks for a separate Preboot volume by role) -> ignition fails -> dyld `Library not loaded: /usr/lib/libSystem.B.dylib ... (no such file, no dyld cache)` -> launchd exit -> panic initproc failed. dyld boot-args found via strings: `ignition_level`, `ignition_force_dylib_root` (forced rootfs/livefs/cryptex fallback), `ignition_halt_after`, `ignition_live_app_graft`; dyld cache search paths include /System/Cryptexes/OS, /System/Volumes/Preboot/Cryptexes/OS/, /private/preboot/Cryptexes/OS/ (present in our image). Next try `ignition_level=0` (`shim/out/shim-boot-0029j.img`).
- **APPLE launchd EXECUTED FROM UFS (2026-10-15).** Flashed iOS image: `img2simg` -> `ios16-root-20H392.simg` (12.1 GB) then `fastboot -S 512M flash userdata ...simg` (24 chunks, 307 s, `research/flash-userdata-ios16.log`; a raw-image flash was killed by earlyoom at 2.6 GB RSS - always flash the sparse image). ABL fastboot hung on getvar after the flash; power+vol-down fixed it. Boot 0029u 20:49:04 UTC (`research/boot0029u-ios16.log`), photo IMG_20261015_225134: `hfs: mounted iOSRoot` -> load_init_program /sbin/launchd -> panic `unexpected SIGKILL of launchd (CS_KILLED) with reason -- namespace 9 code 0xe` = OS_REASON_EXEC / EXEC_EXIT_REASON_WRONG_PLATFORM: our kernel is XNU_TARGET_OS_OSX, iOS-platform binaries are "alien" and refused unless spawn attr platform set or DEVELOPMENT TUNABLE `unentitled_ios_sim_launch`. Next try: same kernel, cmdline + `unentitled_ios_sim_launch=1` (`shim/out/shim-boot-0029i.img`). LONGER TERM: macOS-config kernel marks iOS maps alien (vm_map_mark_alien) and differs from iOS in many policies; an iPhoneOS-config kernel build may eventually be needed.
- **iOS 16 ROOT IMAGE BUILT:** `/run/media/dipa/android/ios-sweet-ipsw/ios16-root-20H392.img` (16 GiB case-sensitive HFS+, label iOSRoot, 12 GB used, fsck OK after `fsck.hfsplus -y` rewrote 32 non-ASCII localized WorkflowKit Shortcut names Linux decomposes differently). Built by `tools/mkiosroot.sh OS.dmg SYSTEMOS.dmg APPOS.dmg OUT.img [SIZE]` (needs sudo; apfs-fuse as root; OS dmg is UDIF -> link must end .dmg). Contents: iPhone X 20H392 OS root + SystemOS cryptex at /private/preboot/Cryptexes/OS (so /System/Cryptexes/OS -> cache, 44 files, dyld_v1 arm64) + AppOS at .../App. /sbin/launchd and /usr/lib/dyld root:wheel 0755. NEXT: (confirm) `fastboot flash userdata ios16-root-20H392.img` (auto-sparse), boot 0029u (rd=ufsroot0) -> Apple launchd attempt.
- **MILESTONE ON HARDWARE: BOOT FROM INTERNAL FLASH.** 0029 CI `38797924912` PASSED, `xnu/out-0029` SHA256 `a68bc847...2a37`. Image `shim/out/shim-boot-0029u.img` (payload-0029u = 0029 kernel + `shim/out/sweet-0028.adt` + `rd=ufsroot0`, NO RAM disk). Boots 20:01:34 and 20:12:37 UTC (`research/boot0029u*.log`), photo IMG_20261015_221403: `SWEET UFS: "userdata" on LUN 0: first block 0x2b8c00, 109643 MiB, read-only` -> `BSD root: ufsroot0, major 1, minor 0` -> `hfs: mounted SweetRoot on device b(1, 0)` -> `SWEET: root volume is not authenticated (error 25); continuing unsealed` -> `load_init_program ... /sbin/launchd` -> `*** SWEET userspace: init running as PID 1 ***` -> heartbeat (ran for minutes unattended). userdata currently holds the 8 MB `research/root-hfs.img`. NEXT: build a multi-GB HFS+ image with the iOS 16 (iPhone X 20H392) userland (OS rootfs + SystemOS cryptex contents incl. dyld shared cache at /System/Library/Caches/com.apple.dyld; preserve modes/owners/symlinks; decompress LZBITMAP via apfs-fuse), flash it to userdata (sparse, needs user OK), then try Apple's dyld/launchd. Driver is read-only (root mounts RDONLY), fine for first launchd attempts.
- **userdata FLASHED with the 8 MB HFS test volume** (user said "flash it", 2026-10-15 19:53:17 UTC, `research/flash-userdata-hfs-test.log`: `fastboot flash userdata research/root-hfs.img` OKAY; pre-checks: one sweet device, partition-size:userdata 0x1AC4BFB000, partition-type f2fs, image fsck OK, SHA256 3626ea69...). Android userdata is now destroyed (expected/approved). Boot 0028u at 19:53:20 (`research/boot0028u-hfs.log`), photo IMG_20261015_215541: `BSD root: ufsroot0` -> **`hfs: mounted SweetRoot on device b(1, 0)` from internal UFS** -> panic `rootvp not authenticated after mounting @bsd_init.c:931` (arm64 macOS-config requires FSIOC_KERNEL_ROOTAUTH sealed root for non-ramdisk roots). Patch **0029** (`dd1c284`): SWEET logs `SWEET: root volume is not authenticated (error N); continuing unsealed` instead of panicking (Apple configs keep the panic; pivot_root still requires auth). CI **`38797924912`** running. Next: download out-0029, phone image with sweet-0028.adt + rd=ufsroot0 (no RAM disk), boot -> expect init from UFS.
- **UFS ROOT DRIVER VERIFIED ON HARDWARE (read-only).** 0028 CI `38796139570` PASSED, `xnu/out-0028` SHA256 `8b981640...9da6`; QEMU HFS RAM-disk regression `research/q0028-hfs` still runs init. Phone boot 2026-10-15 19:50:24 UTC (`research/boot0028u.log`, image `shim/out/shim-boot-0028u.img`, phone ADT `shim/out/sweet-0028.adt` with /sweet-ufs, NO RAM disk, `rd=ufsroot0`), photos IMG_20261015_215151/215220: `SWEET UFS: "userdata" on LUN 0: first block 0x2b8c00, 109643 MiB, read-only` -> `BSD root: ufsroot0, major 1, minor 0` -> `hfs_ValidateHFSPlusVolumeHeader: unknown Volume Signature : f188` (Android-encrypted data, as expected) -> `cannot mount root, errno = 19`, kernel retries mountroot (no panic). Nothing written to flash. NEXT (destructive, needs user confirmation right before): `fastboot flash userdata research/root-hfs.img` (8 MB HFS with test init) then boot rd=ufsroot0 -> expect init from internal flash.
- **PATCH 0028 (`33aceac`): XNU read-only UFS root device**, CI **`38796139570`** running (next artifacts xnu/out-0028, research/bt29, run29.log). `bsd/dev/sweet_ufs.c`: reuses ABL's UFSHCI state (like the shim probe), takes over UTRL at a kmem_alloc_contig region (DMA layout: UTRL 0x0, UCD 0x1000, 1 MiB bounce 0x4000), verifies UTRLBA readback before any doorbell, IE=0 polled, one SCSI cmd at a time on LUN0 (TUR x3, READ(10) via bounce, PRDT 256 KiB chunks), flush_dcache64 by PA around each command (host not dma-coherent per DT), finds GPT partition by name (`ufsroot=` boot-arg, default `userdata`), exposes `/dev/ufsroot0`/`rufsroot0` (512-byte logical sectors, physical 4 KiB, DKIOC* ioctls), refuses writes (EROFS). IOKitBSDInit: `rd=ufsroot0` -> sweet_ufs_rootdev() (lazy init) else panic. ADT: `tools/mkadt.py` adds `/sweet-ufs` reg <0x1d84000 0x3000> for the PHONE only (not --qemu). Local compile OK, imports resolve. Sandbox research/bt28 (pre0028 originals). FIRST PHONE TEST PLAN (non-destructive): boot 0028 with phone ADT + `rd=ufsroot0` and NO RAM disk: expect `SWEET UFS: "userdata" on LUN 0: first block 0x2b8c00, 109643 MiB` + `BSD root: ufsroot0`, then root mount failure (userdata is still Android-encrypted) -> panic. That validates the driver before flashing an HFS image into userdata (needs explicit user confirmation at that time).
- **SUPERSEDES the 64 GiB iosroot GPT plan: user said "u can delete android" (2026-10-15).** Use the existing `userdata` partition (LUN0 sda34, 4K LBA 0x2B8C00, 0x1AC4B MiB ~107 GiB) directly as the iOS root: NO GPT changes. Keep bootloaders, recovery (OrangeFox), modem/persist/fsg/modemst untouched. Write the HFS image later with `fastboot flash userdata` (sparse, auto-split under the 768 MiB limit). Android will no longer boot normally (expected; reinstallable). Order: XNU UFS driver first, read-only against the current GPT; flash only once it can locate userdata. Nothing erased yet.
- **DECIDED (user, 2026-10-15): 64 GiB `iosroot` on LUN0 (sda), taken from userdata (wipes Android user data; Android/super kept).** Planned GPT (4K LBAs): userdata 0x2B8C00..0xD7D6FF (~43 GiB, keep type/unique GUIDs and attributes); iosroot 0xD7D700..0x1D7D6FF (0x1000000 blocks = 64 GiB, 1 MiB aligned); backup GPT area unchanged. Procedure: user backs up phone data -> boot OrangeFox recovery (adb) -> back up GPT (sgdisk --backup + raw dd of LBA 0-5 and last 6 blocks) to research/ -> sgdisk edit -> Format Data -> verify Android boots to setup. NOT EXECUTED YET.
- **INTERNAL UFS WORKS FROM THE SHIM (read-only), user authorized internal-UFS approach incl. flashing (2026-10-15, "i allow everything").** Shim probe `shim/ufs.c` (commit `12ed3ed` + filter): ufshc@1d84000 is UFSHCI 2.1 (ver 0x210, cap 0x1587031F, 32 slots), ABL leaves HCE=1, HCS=0x10F (device present, lists ready, UIC ready); probe takes over UTRL at its own buffer (verifies UTRLBA readback before any doorbell), TEST UNIT READY/READ CAPACITY/READ(10) all succeed. LUN0 = 0x1D7D800 x 4 KiB (~126.6 GB), valid GPT (64 entries at LBA 2). Photos IMG_20261015_212916/213325/213429. Big LUN0 partitions (start in 4K LBAs / MiB): super 0xCA00/0x2200 (8.5 GiB), logdump 0x22CA00/64, minidump 0x230A00/128, rawdump 0x238A00/128, recovery 0x240C00/128, cache 0x248C00/384 ext4, exaid 0x260C00/384, cust 0x278C00/1024 ext4, **userdata 0x2B8C00/0x1AC4B MiB (~107 GiB), fs unreadable = encrypted (metadata encryption)**. cache..cust contiguous = only 1.75 GiB (too small for iOS ~10+ GiB). Plan needing user consent: shrink userdata in GPT (wipes Android data) and add an `iosroot` partition at the end of LUN0. LUNs 1-5 not listed yet (sdb..sdf backed up in backup/lun).
- **fastboot limit measured (2026-10-15, read-only getvar):** `max-download-size: 805306368` (768 MiB); `max-fetch-size` unsupported; `is-userspace: no` (ABL fastboot). A `fastboot boot` image (shim+kernel+RAM disk) must be < 768 MiB, so the 2.5 GiB iOS shared cache cannot ride in the boot RAM disk even if XNU gets all RAM. Real userland needs storage access (UFS driver, or USB host) or a much smaller cache. Unlocking full RAM is still needed later (GUI).
- **iOS 16 USERLAND SOURCE (Claude, 2026-10-15).** Chose **iPhone X (iPhone10,3/10,6, D22/D221AP)** iOS **16.7.16 (20H392)** over iPhone 8: same A11 (no PAC -> plain arm64, runs on Kryo 470/ARMv8.2), last iOS for A11; X userland is home-button-less and tall-screen (1125x2436 vs sweet 1080x2400), better fit for later GUI. Note the X has its OWN SystemOS cryptex (different digest from iPhone 8's). IPSW URL in `research/ipsw-x/URL.txt` (+ BuildManifest). Images on the user's external SSD (NOT in git, do not format that disk: it holds the user's photos): `/run/media/dipa/android/ios-sweet-ipsw/iPhone10,3_16.7.16_20H392/` — `087-86593-047.dmg` = Cryptex1,SystemOS (2,743,074,816 B), `087-86698-044.dmg` = OS rootfs (4,730,814,044 B), both zip CRC-32 verified, plus Firmware/*.root_hash/.trustcache/.mtree. AppOS cryptex is 087-86715-047.dmg (10 MB, same as iPhone 8).
  - Images are raw APFS; files use LZBITMAP (decmpfs type 14). 7z cannot decode. Tools: `ipsw` 3.1.738 (AUR ipsw-bin, user-approved) needs apfs-fuse on Linux; **apfs-fuse** built in user space (system cmake broken: cmake 4.4.4 wants libjsoncpp.so.27, jsoncpp 1.9.6 installed = partial upgrade, NOT fixed) with pip cmake + `-DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_CXX_FLAGS="-include cstdint"`, installed to `~/.local/bin/apfs-fuse` (+apfs-dump-quick). Mount via a comma-free symlink (apfs-fuse splits options on ',' in `iPhone10,3`; exFAT has no symlinks -> put link elsewhere): `apfs-fuse LINK/087-86698-044.dmg MNT` -> `MNT/root/...`; unmount `fusermount3 -u MNT`.
  - Verified from headers: `dyld_shared_cache_arm64` magic `dyld_v1   arm64`; `/sbin/launchd`, `/usr/lib/dyld` = cputype 0x100000c subtype 0 (plain arm64). libSystem exists only inside the cache.
  - **BLOCKER for real userland via RAM disk:** shared cache = 3.10 GiB in 44 files (~2.5 GiB without the 592 MB `.symbols`), but the kernel manages only 1.20 GiB (0xb0000000..0xfd000000). Options: (A) give XNU the phone's full ~6 GB (banks 0x80000000+2G and 0x100000000+0xfcc00000, carve-out holes need pmap support) AND check fastboot max-download-size for a multi-GB boot image; (B) storage driver (Qualcomm UFS) to read a root from flash (no flashing allowed: would need a file/partition strategy); (C) run against individual dylibs extracted from the cache (uncertain).
- **MILESTONE ON HARDWARE: HFS+ ROOT FILESYSTEM -> PID 1.** Boot 2026-10-15 18:22:12 UTC (`research/boot0027b.log`, image `shim/out/shim-boot-0027b.img`), photo `IMG_20261015_202334.jpg`: `BSD root: md0` -> `hfs: mounted SweetRoot on device b(1, 0)` -> `load_init_program: attempting to load /sbin/launchd` -> `*** SWEET userspace: init running as PID 1 ***` -> repeated `SWEET init: still alive`, no panic. Kernel 0027 (built-in Apple OSS HFS + BearSSL MD5), init with SP alignment fix. NEXT: real iOS 16 userland on the HFS image (dyld, libSystem/dyld shared cache, launchd). Known gaps: entitlements (none granted), SHA-1/SHA-384/512 providers, no storage driver (RAM disk only), root mounted read-only.
- **PHONE HFS ROOT (0027) + SIGBUS ROOT-CAUSED.** Phone boot 2026-10-15 17:49:06 UTC (`research/boot0027.log`, photo `IMG_20261015_200031.jpg`): `hfs: mounted SweetRoot on device b(1, 0)` (HFS works on hardware), init printed its first line, then `pid 1 exited -- exit reason namespace 2 subcode 0xa` = SIGNAL/SIGBUS -> `initproc failed to start` panic. Diagnostic boot 18:08:13 UTC (`research/boot0027d.log`, image `shim/out/shim-boot-0027d.img`, diag init `research/diag-init` from scratch diag-init.S with [a][b][c] markers, `cs_debug=1`; photo `IMG_20261015_201547.jpg`): output `PID [a][b]` then SIGBUS -> fault at first `strb w21,[sp]`; no code-signing messages. Cause: kernel enters a static binary with sp at argc, not necessarily 16-aligned (depends on arg/apple string lengths, differs mockfs vs HFS); EL0 SP alignment check -> EXC_ARM_SP_ALIGN -> SIGBUS (sleh handle_sp_align). QEMU does not enforce SP alignment. NOT a kernel bug: real binaries start in dyld which aligns. Fix `1a8fc15`: sweet-init aligns sp at entry. Rebuilt `research/root-hfs.img`, QEMU `research/q0027-hfs2` OK. Phone image `shim/out/shim-boot-0027b.img` SHA256 `098ba46c...c5c` (payload-0027b, ramdisk match check-0027b) ready, awaiting FASTBOOT. Lesson: Assembly `;` is a comment in Apple arm64 asm (use .macro, not ;-joined #define).
- **HFS ROOT WORKS (QEMU).** 0027 CI `38779441895` PASSED, `xnu/out-0027` SHA256 `a8643886...5f6a`. QEMU `research/q0027-hfs` (RAM disk = `research/root-hfs.img`, rd=md0): `BSD root: md0` -> `hfs: mounted SweetRoot on device b(1, 0)` -> `load_init_program: attempting to load /sbin/launchd` -> `*** SWEET userspace: init running as PID 1 ***` + heartbeat, no panic. Phone image `shim/out/shim-boot-0027.img` (payload-0027 = 0027 kernel + sweet-0021.adt + root-hfs.img + rd=md0, ramdisk byte-match check-0027) ready; awaiting FASTBOOT for phone test.
- **HFS ROOT WORK (Claude), patches 0026-0027.**
  - 0026 (`f0e990c` + link fix `64c96f4`): Apple OSS **hfs-627.100.6** (commit `31d5ec238dfab485e78a9a30b8b92d13e8914f03`, paired with xnu-8796.141.3 in macos-135 release.json) staged by `xnu/patches/0026-stage-hfs.sh` into `bsd/sweet_hfs` (core + hfs_encodings; AppleKeyStore include/key prototypes guarded by CONFIG_PROTECT; SDK TargetConditionals copied). New config option `sweet_hfs` (MASTER + MASTER.arm64.sweet); 40 `optional sweet_hfs` files; Makefile.template foreach adds `_CFLAGS_ADD = -include sweet_hfs_compat.h -I...` (MUST come after kernel -D flags; compat undefs BSD/XNU_KERNEL_PRIVATE and the CONFIG_* HFS tests so kext-config.h decides: macOS profile, no content protection). `sweet_hfs_iokit.c` replaces hfs_iokit.cpp/hfs_encodings_kext.cpp: `sweet_hfs_register()` called in bsd_init after vfsinit (encodings init, vfs_fsadd VFS_TBLCANMOUNTROOT, zones, sysctls); is_ejectable 0, iterate_media none, serial KERN_NOT_SUPPORTED, OSKextGetCurrentLoadTag -> kOSKextInvalidLoadTag (renamed via compat macro). hfs_encodings' own `hfs_allocated` renamed per object (separate kexts on Apple; first CI `38777325964` failed on that duplicate at link). mockfs now validates Mach-O magic (its TODO) so non-Mach-O roots fall through to HFS (new fs entries come AFTER mockfs in vfsconf). CI `38778133720` PASSED, `xnu/out-0026` SHA256 `0b49170c...701a`, prints `SWEET HFS: hfs-627.100.6 registered`.
  - HFS+ image: `research/root-hfs.img` (8 MB, mkfs.hfsplus from AUR hfsprogs installed with user approval; loop-mounted with sudo; /sbin/launchd = research/sweet-init, /dev; fsck.hfsplus OK). QEMU `research/q0026-hfs`: `BSD root: md0` then data abort in MD5Init from hfs_getvoluuid (mount computes volume UUID).
  - 0027 (`14bf2b7`): 0020 stager also copies BearSSL hash/md5.c + codec/dec32le.c/enc32le.c; `corecrypto_md5.c` SWEET branch converts MD5_CTX <-> br_md5_context around br_md5_* calls; wrappers sweet_md5.c/sweet_dec32le.c/sweet_enc32le.c. Host test 40/40 match md5sum. CI **`38779441895`** running.
  - Local tooling: `tools/xnu-cc.py` has `XNU_CC_POST` (flags after logged ones). Sandbox `research/bt28/xnu` = 0025 CI tree + 0026/0027 edits; originals `research/pre0026`, `research/pre0027`. HFS local objects `research/hfs-objs`. Checker entries updated to bt28.
  - SHA-1 / SHA-384/512 still have no provider.
- **MILESTONE ON HARDWARE: USERSPACE PID 1 RUNS ON THE PHONE.** Boot 2026-10-15 17:16:00 UTC (`research/boot0025.log`: send OKAY0.410s, boot OKAY0.135s), image `shim/out/shim-boot-0025.img` SHA256 `9dbfa0b1...89db0`. Photo `IMG_20261015_191733.jpg`: `BSD root: md0` -> `load_init_program: attempting to load /sbin/launchd` -> `*** SWEET userspace: init running as PID 1 ***` -> repeated `SWEET init: still alive` (5 s heartbeat), no panic. Kernel 0025 + mockfs RAM disk + built-in no-entitlements AMFI. No flashing performed.
- **NEXT (toward real iOS userland):** real root filesystem with real binaries. Options: (a) build Apple OSS `hfs` (macOS 13.5 tag `hfs-627.100.6`) into SWEET like libpthread, then an HFS RAM disk image; (b) iOS 16 dyld + libSystem/dyld shared cache from the IPSW (needs APFS or repacking onto HFS). Expected hurdles: entitlements (sweet_amfi grants none), SHA-1/MD5/SHA-384/512 providers (BearSSL), missing kexts/daemons. Current init is a static test program, not launchd.
- **MILESTONE: USERSPACE RUNS (QEMU).** 0025 CI `38774788048` PASSED, `xnu/out-0025` SHA256 `5496069b...4877`. QEMU `research/q0025-rd` (150 s, no panic): `BSD root: md0` -> `load_init_program: attempting to load /sbin/launchd` -> `*** SWEET userspace: init running as PID 1 ***` -> `SWEET init: still alive` every 5 s. Exec, ad-hoc SHA-256 code signature, syscalls, devfs /dev/console, select timeouts all work. Phone image prepared: `shim/out/shim-boot-0025.img` 16,515,072 bytes SHA256 `9dbfa0b15140c0bd733a16c4f727f6a7df44a8741f98d8e266d5f2fa4f689db0` (payload-0025 = 0025 kernel + sweet-0021.adt + research/sweet-init + rd=md0; ramdisk byte-match check-0025). Waiting for user to put phone in FASTBOOT.
- **0024 CI `38773277811` PASSED**, `xnu/out-0024` SHA256 `a0ba964b...4348`. QEMU `research/q0024-rd` and **PHONE (boot 2026-10-15 17:05:55 UTC, `research/boot0024.log`, image `shim/out/shim-boot-0024.img` SHA256 `cf3dac86...6964`, 16,510,976 bytes, payload `shim/out/payload-0024.bin` = 0024 kernel + `shim/out/sweet-0021.adt` + RAM disk `research/sweet-init` + rd=md0; ramdisk byte-match `check-0024`)** agree: `Added memory device md0`, `BSD root: md0`, `load_init_program: attempting to load /sbin/launchd`, then data abort in accelerate_entitlement_queries (PC 0x...77d2458, FAR 0x1a0) = NULL AMFI interface. Photo `IMG_20261015_190715.jpg`. RAM disk root is physically verified.
- **0025 (`2518c79`)**: new `bsd/kern/sweet_amfi.c` registers a built-in AMFI interface at EARLY_BOOT/MIDDLE: no entitlements (adjustContextWithoutMonitor succeeds without creating a context, queries KERN_DENIED, copies NULL/KERN_NOT_FOUND, get_xml/transmuted false); WithMonitor KERN_NOT_SUPPORTED; OSEntitlements_query and query_context_to_object panic explicitly (CoreEntitlements closed; no kernel caller); TrustCache version 0 (0015 keys on trust_cache_rt==NULL, img4 absent -> still unavailable); CoreEntitlements table zero (PMAP_CS only). Compiles locally; checker updated (bt27 entries). CI **`38774788048`** running. Next artifacts `xnu/out-0025`, `research/bt29`, `research/run29.log`. Real iOS binaries will need real entitlements later (no OSS CoreEntitlements exists).
- **0021-0024 RAM-disk-root iteration (Claude), QEMU only so far, no new phone boot since 0020.** Each kernel tested with `tools/mkpayload.py KERNEL research/q0021.adt OUT --ramdisk research/sweet-init --cmdline "debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam -noprogress rd=md0"` then `tools/qemu-sweet.py OUT DIR --secs 150 --kernel KERNEL --fail-on-panic` (PATH needs ~/swift/usr/bin for llvm-nm). Fresh ADTs: `research/q0021.adt` (QEMU), `shim/out/sweet-0021.adt` (phone).
  - 0021 CI `38769532000` PASSED, `xnu/out-0021` SHA256 `2b7500a1...962e`, `research/bt25`/`run25.log`. QEMU `research/q0021-rd`: md0 root, then assert `iomediaClass` in IOService::publishHiddenMedia.
  - 0022 (`20ece9c`, publishHiddenMedia without IOMedia class) CI `38770666158` PASSED, `xnu/out-0022` SHA256 `a4d0e787...30c5`, `research/bt26`/`run26.log`. QEMU `research/q0022-rd`: data abort in SHA256_Init (NULL g_crypto_funcs) from vm_kernel_addrhash_internal.
  - 0023 (`c8089d1`, libkern SHA256_Init/Update/Final use built-in ccsha256_ltc_di + ccdigest_init/update on SWEET; also serves code-signing SHA-256; SHA-1/MD5/SHA-384/512 still have NO provider - BearSSL from 0020 could supply them later) CI `38771876423` PASSED, `xnu/out-0023` SHA256 `d763fed7...1003`, `research/bt27`/`run27.log`. QEMU `research/q0023-rd`: **mockfs mounted md0, `load_init_program: attempting to load /sbin/launchd`**, then panic `mockfs_fsnode_vnode failed to create fictitious pages ... rvalue = 5` (mockfs.c:351).
  - 0024 (`3293c80`): mockfs used memdev mi_base (4K page number of a VIRTUAL kernel address for IOKit RAMDisk, truncated to 32 bits) << PAGE_SHIFT as a physical address. Now zero-copy pager mapping only when mi_phys (with 4K units); virtual md uses pagein/blockmap/strategy -> memdev bcopy. memdev's own mdPhys path assumes 4K ppnums (unsafe on 16K arm64), so do NOT switch the RAMDisk to physical. CI **`38773277811`** running. Next artifacts `xnu/out-0024`, `research/bt28`, `research/run28.log`.
  - Sandboxes: bt25/bt26/bt27 contain the next patch's edited files; pristine copies in `research/pre0022`..`pre0024`.
- **PATCH 0021 (Claude): RAM disk root via mockfs -> first userspace program.** Commits `9c37771` (initial; CI `38768500280` FAILED: mockfs_fsnode.c kfree_type(mockfs_fsnode_t) typed-alloc static assert; local xnu-cc stubs `__builtin_xnu_types_compatible` so it can't catch this) and `193772f` (fix), CI **`38769532000`** running: https://github.com/dipa-studio/ios-sweet/actions/runs/38769532000. Next artifacts: `xnu/out-0021`, `research/bt25`, `research/run25.log`.
  - Kernel: `config/MASTER.arm64.sweet` FILESYS_BASE += `mockfs` (XNU's built-in FS: root device is itself a Mach-O, served as /sbin/launchd, plus /dev for devfs). Upstream mockfs bit-rot fixed: kalloc_type/kfree_type used the POINTER typedef mockfs_fsnode_t (nodes were 8 bytes) -> `struct mockfs_fsnode`. `IOService::setRootMedia` asserted IOBlockStorageDriver class exists (IOStorageFamily absent): SWEET-only, a missing class means root=NULL (same as IOSetImageBoot); Apple path keeps assert. All 21 patches apply (`research/check-patch-order.py`); 5 TUs compile locally with -DMOCKFS (`research/mockfs-objs`), imports resolve vs 0020 kernel. Sandbox `research/bt24/xnu` now holds 0021 versions of those 3 files; pristine 0020 copies in `research/pre0021`.
  - Tools: `tools/mkpayload.py --ramdisk IMAGE` appends IMAGE as an extra payload segment right after the kernel, moves kernel_end past it (shim unchanged: ADT+boot_args follow it, image stays below topOfKernelData), and adds ADT `/chosen/memory-map` `RAMDisk`=<phys,size>. Boot with `rd=md0`. Without --ramdisk output is byte-identical to existing 0020 QEMU and phone payloads (verified). `tools/sweet-init.S` + `tools/mkinit.py`: PIC static init (open /dev/console, print PID, heartbeat every 5 s via select, never exits) wrapped into a static arm64 Mach-O (__PAGEZERO, __TEXT@0x100000000, LC_UNIXTHREAD, ad-hoc SHA-256 CodeDirectory v0x20400, 4K pages). Build: `~/swift/usr/bin/clang -target arm64-apple-ios16.0 -c tools/sweet-init.S -o X.o && tools/mkinit.py X.o research/sweet-init` (ld64.lld cannot link static iOS). Signature not verified by a real codesign; the kernel will tell.
  - QEMU with 0020 kernel + RAM disk (`research/q0020-rd.bin`, rd=md0, 150 s `research/q0020-rd150`): `Added memory device md0`, **`BSD root: md0, major 1, minor 0`** (plumbing works), then the setRootMedia assert (now fixed in 0021). NOTE: QEMU needs >60 s to reach IOFindBSDRoot (60 s run showed nothing after stf0; likely RTC/inittodr wait), so use --secs 150.
  - NEXT: download 0021, QEMU 150 s with ramdisk; expect mockfs mount then init exec -> `*** SWEET userspace: init running as PID 1 ***`. Then phone boot with same payload (phone ADT shim/out/sweet-0020.adt pattern + --ramdisk + rd=md0).
- **0020 PHONE RESULT (user transcription of screen, 2026-10-15): KERNEL INIT COMPLETE, WAITING FOR ROOT.** After Skywalk self-tests PASSED, kminit, ifnet_attach lo0/gif0/stf0, screen prints `BSD`, then `Waiting on <dict><key>IOProviderClass</key><string>IOMedia</string><key>Content</key><string>Apple_HFS</string></dict>` and `Failed to write boot-picker-bringup-reason to NVRAM.` No panic. This is IOFindBSDRoot waiting for a root device (none exists); NVRAM warning is expected (no NVRAM driver). QEMU `cpu_idle` snapshot is presumably the same wait (not GDB-confirmed; milestone GDB run was cancelled by user since phone answered it). Draft `research/check-milestones20.gdb` (hbreaks inittodr/vfs_mountroot/IOFindBSDRoot/bsd_utaskbootstrap) left uncommitted/ignored.
- **NEXT MILESTONE: root filesystem -> launchd.** Plan: (1) RAM disk: shim places an image in RAM, ADT /chosen/memory-map `RAMDisk` entry, boot-arg `rd=md0` (XNU md driver). (2) HFS is a separate kext on Apple; build Apple OSS `hfs` (tag paired with macOS 13.5 in distribution-macOS macos-135 release.json) into SWEET like libpthread 0019. APFS is closed. (3) Minimal HFS image with iOS 16 launchd (later: dyld/shared cache; AMFI/code-signing absent will be a later hurdle). User's end goal is full iOS GUI.
- **0020 (AES) VERIFIED + PHONE BOOTED (Claude took over after Codex usage limit).** Actions `38765422261` (`ab9e23f`) PASSED; kernel `xnu/out-0020/kernel.development.sweet` checksum OK; buildtree `research/bt24`, log `research/run24.log`. Actual-kernel AES checks PASS (`research/check-aes20.gdb` / `.log`, 12 extra CBC cases match OpenSSL). 45s QEMU `research/q0020`: no panic, zero unknown glyphs, past old TCP/AES panic -> Skywalk self-tests PASSED -> bsd_autoconf kminit -> ifnet_attach lo0/gif0/stf0; final snapshot PC in `cpu_idle` (idle or waiting; NOT yet diagnosed, could be root-device wait). Image `shim/out/shim-boot-0020.img` 16,461,824 bytes SHA256 `775200cb02d95fc750981516b79d91dcdc96184bbe67a38f9d57c59b4a391828`, ramdisk byte-matches `payload-0020.bin` (`check-0020`). **Phone temporarily booted 2026-10-15 16:10:00 UTC**: one FASTBOOT product sweet, send OKAY0.407s, boot OKAY0.134s, total0.549s, exit0 (`research/boot0020.log`). Awaiting user photo; do not reboot the phone before it. NEXT: read photo; diagnose what QEMU waits on after stf0 (GDB backtrace of threads / longer run). Codex's STOP request below is complete.
- User requests STOP after completing the current0020 AES iteration (Actions/QEMU/phone), then leave a precise committed handoff for another AI. User says FASTBOOT ready again after0019 photo. Do not start a new blocker fix after this iteration.
- Goal: iOS16-generation XNU on Redmi Note10Pro sweet/SM7150. Always commit, use gh/Actions for kernel builds, keep this handoff current. Temporary fastboot boot only; preserve Android/backups. No userland/root filesystem boot yet.
- **Patch0020 update:** initial `e71098d` / Actions `38765012466` superseded by scalar-only compile flags. Added -mgeneral-regs-only to all six provider/BearSSL TUs and corecrypto_aes.c; object disassembly now confirms no SIMD. Updated implementation `ab9e23f`, Actions `38765422261` queued/running: https://github.com/dipa-studio/ios-sweet/actions/runs/38765422261. Do not launch another run. portable BearSSL AES CBC and legacy one-block ECB wired directly into SWEET corecrypto_aes.c. Genuine bitslice implementation, no CPU AES/SIMD requirement, heap or fake global crypto table. Source fetched by `0020-stage-bearssl.sh` from official BearSSL git at immutable `7bea48e5e850ab4cafbe68d3765cdaba13a86d6f`; MIT license retained, downloaded source stays out of git. Kernel limits include adapter only. All128/192/256-bit keys, CBC encrypt/decrypt, copied contexts, in-place/out-of-place; zero block count and size overflow handled, invalid keys clear context. Seven TUs compile to arm64 objects (`research/aes-objs`), imports resolve, all20 patches apply and sources match (`research/patch0020-check.log`). Sandbox `research/bt23/xnu`, originals `research/pre0020`. NEXT: Actions then actual-kernel NIST/random CBC/ECB checks and >=45s QEMU before another phone boot. Next artifacts out-0020 / bt24 / run24.log. 0020 updated CI pending. Local sources/checks match the scalar-only patch.
- **Latest built kernel0019**, implementation `256d3f0`, patches0001-0019. Actions `38763072907` PASSED (4m5s): https://github.com/dipa-studio/ios-sweet/actions/runs/38763072907. Kernel `xnu/out-0019/kernel.development.sweet`, SHA256 `a27df7568f03fb541cf0e8024c0a594fa178a85054fcf9eba29158cbd4c5ecc0`; checksum verified. Log/source `research/run23.log` / `research/bt23` (no nested .git). Seven pthread source/build/header files and staged adaptations byte-match local compile inputs.
- **0019 hardware photo received** `IMG_20261015_175306.jpg`: pthread registration visible, passes mbinit and DLIL checksum/scheduling, same AES fault as QEMU: PC`0xfffffe00079174e0` (`aes_encrypt_key128`), LR`0xfffffe000767c3a4` (`tcp_init`), FAR0x78, x8=0. Disassembly proves NULL g_crypto_funcs->ccaes_cbc_encrypt. Photo processed; no more0019 observation pending. General crypto table remains absent, other hash/mode operations may still fault after0020. DO NOT bypass TCP or install fake crypto. XNU already contains SHA256/HMAC implementations; AES source there is a dispatch wrapper. Full future provider interface libkern/libkern/crypto/register_crypto.h. Apple/corecrypto default README describes evaluation-only licensing, so no external corecrypto was fetched or staged; BearSSL selected for this portable AES integration.
- **0019 pthread FIXED in QEMU and observed beyond its init on phone**: 45s QEMU `research/q0019`, zero unknown glyphs, then AES panic. Actual-kernel API checks PASS `research/check-pthread19.gdb` / `.log`, guest `research/q0019-api`: function/callback table identity, actual provider pthread_init returns, locks/global hash/threadcall/typed zones initialized, thread_selfid via syscall shim + buffer bounds, process hash init/delete via shims restores NULL. Monitor quit prints expected remote-disconnect after PASS. All fixture guests stopped.
- **0019 provider**: genuine Apple libpthread-514.100.2 commit `a6c70ca0e544347a0377babf748f831577ec24f9`, exact paired release with xnu8796.141.3 in distribution-macOS/macos-135/release.json (`research/macos-135-release.json`). 0019 shell stage runs before patches (workflow copies *.sh); three SWEET wrapper TUs use kext BSD header view, vm_fault_external, renamed provider-side pthread_kern/current_uthread; register real function table at EARLY_BOOT SECOND, real pthread_init later. Stager applies bounded address casts, zero user addresses, proper panic format. SWEET opaque ksyn storage enlarged48->56 for trailing kwe_uth, checked with provider static assertion. Local pre-CI TargetConditionals fixture was syntax-only; artifact bt23 carries actual SDK header and CI is authoritative.
- **Phone0019 temporarily booted** 2026-10-15 15:51:36 UTC: exactly one FASTBOOT/product sweet verified; send OKAY0.406s, boot OKAY0.134s, total0.546s, exit0 (`research/boot0019.log`). Image `shim/out/shim-boot-0019.img`, 16,457,728 bytes, SHA256 `19429a57e486b856880df9e27327ed488e0139345311fdb0350974e72103a9a1`. Phone ADT/payload `shim/out/sweet-0019.adt` / `payload-0019.bin` timer19, unpacked ramdisk byte-match (`check-0019`). EntryPA0xb146b488, kernelendPA0xb2000000, boot_argsPA0xb2004000/top0xb2008000. Last user FASTBOOT+USB reply preceded this boot; do not assume phone is still in FASTBOOT.
- **CPU0018 physically verified** by `IMG_20261015_173951 (2).jpg`: boot CPU0 registered, real SGI1 verified, initialization complete -> BSD/MAC/mbinit -> old pthread-table panic. SweetCPU uses legacy IOCPU, ml_processor_register/processor_start/initCPU, real SGI1 clears SIGPdisabled before max CPUs completion; no forced flags/skipped waits. CPU APIs and two-CPU rejection passed (`research/check-cpu18.gdb`, `q0018-api`, `q0018-smp`). Single core; SMP/suspend unsupported. CURRENT SWEET has NO USE_APPLEARMSMP.
- QEMU next run: generate fresh `tools/mkadt.py research/q0020.adt --qemu` (timer27), mkpayload with `debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam -noprogress`, then `tools/qemu-sweet.py PAYLOAD OUT --secs 45 --kernel KERNEL --fail-on-panic`. 12s can miss later panics because IORTC waits30s. Runner snapshot only: panic exit2, blank/incomplete exit3; absence of panic does not mean complete boot. Qualcomm XPU/ABL/panel and phone SMC PSCI require hardware checks.
- Local checker `tools/xnu-cc.py research/run23.log research/bt23 FILTER --per-file`, XNU_CC_OBJDIR for objects. For new BearSSL TUs add XNU_CC_EXTRA with -I bt23/xnu/libkern/crypto/sweet_bearssl/{inc,src}. Patch checker `research/check-patch-order.py` uses temporary upstream index; source fixtures/artifacts ignored under research. GDB mask registers to unsigned64, use function-entry manual-call return traps, discard manipulated guests. No QEMU guest intentionally left running.

## Session log and earlier handoffs (superseded by the active summary above)

### Prior 0019 transition notes (superseded)

- Goal: iOS 16 generation XNU on sweet. Always commit completed work, use gh/Actions for kernel builds, keep this handoff current. Temporary fastboot boot only; preserve Android/backups.
- **0019 build PASSED** Actions `38763072907` (4m5s), implementation `256d3f0`. Kernel `xnu/out-0019/kernel.development.sweet`, SHA256 `a27df7568f03fb541cf0e8024c0a594fa178a85054fcf9eba29158cbd4c5ecc0`; checksum verified. Log/source `research/run23.log` / `research/bt23`; all seven patched files and staged provider adaptations match local compile inputs. Prefer bt23 as the next baseline.
- **0019 pthread FIXED in QEMU**: 45s run `research/q0019` registers provider, passes mbinit, DLIL SUM16 checks and DLIL thread scheduling. Actual-kernel GDB checks `research/check-pthread19.gdb` / `.log` PASS: function/callback table identity, real _pthread_init returns, locks/global hash/cleanup threadcall/typed zones non-NULL, thread_selfid via actual syscall shim with output bounds, process hash init/delete through actual shims restores NULL. Guest stopped after tests; no fixture left running. GDB monitor quit prints expected remote disconnect after PASS.
- **Current next blocker:** QEMU0019 panic data abort FAR0x78 at `aes_encrypt_key128` PC`0xfffffe00079174e0`, called by `tcp_init` LR`0xfffffe000767c3a4`. Disassembly confirms `g_crypto_funcs == NULL`, loading ccaes_cbc_encrypt at+0x78. General crypto registration is still absent; DO NOT bypass TCP or supply fake crypto. Next integrate a genuine compatible crypto implementation/provider (AES first needed here, other digest/mode APIs also used). XNU contains SHA256/HMAC but no AES implementation; its corecrypto_aes.c is a dispatch wrapper. Full crypto table is in libkern/libkern/crypto/register_crypto.h.
- **0019 phone image prepared and verified**, user reports FASTBOOT+USB again; exactly one device/product sweet verified. `shim/out/shim-boot-0019.img`, 16,457,728 bytes, SHA256 `19429a57e486b856880df9e27327ed488e0139345311fdb0350974e72103a9a1`; unpacked ramdisk matches phone payload (`shim/out/check-0019`, `payload-0019.bin`, `sweet-0019.adt`, timer19). EntryPA0xb146b488; kernelendPA0xb2000000; boot_argsPA0xb2004000/top0xb2008000. Usual debug cmdline cpus=1/-noprogress. **Temporarily booted 2026-10-15 15:51:36 UTC**: send OKAY0.406s, boot OKAY0.134s, total0.546s, exit0 (`research/boot0019.log`). User asked for photo after45s. Await the photo; DO NOT reboot again before observation. Bootloader acceptance only; no0019 physical progress observed yet.
- **Hardware photo confirms 0018 progress** (`IMG_20261015_173951 (2).jpg`): real phone prints `SWEET CPU: boot CPU 0 registered, SGI1 verified, initialization complete`, enters BSD/MAC, reaches `mbinit: done`, then the same missing-pthread-function-table panic as QEMU at pthread_shims.c:318. CPU completion/interrupt delivery is now physically observed. The photo was received; no further phone boot performed yet.
- **Patch0019 committed/pushed `256d3f0`; Actions `38763072907` queued/running:** https://github.com/dipa-studio/ios-sweet/actions/runs/38763072907. Do not launch a duplicate. genuine Apple OSS libpthread-514.100.2 provider (immutable commit `a6c70ca0e544347a0377babf748f831577ec24f9`), paired with xnu-8796.141.3 by Apple's `distribution-macOS/macos-135/release.json` (`research/macos-135-release.json`). `0019-stage-libpthread.sh` fetches/stages it before patches; workflow now copies shell scripts too. SWEET-only wrappers compile all three real kernel sources, rename provider-side symbols, use kext header view and vm_fault_external, register the real function table at EARLY_BOOT SECOND. Existing pthread_init then runs the actual provider initialization. No pthread wait/syscall is bypassed. Source staging includes bounded explicit address casts/zero user addresses and panic-format fixes. SWEET kernel opaque ksyn storage enlarged from48 to56 bytes to contain this provider's trailing kwe_uth, with a provider size assertion. Local compile of three provider TUs plus pthread_shims/kern_fork passed; imports resolve and provider exports do not collide with existing kernel symbols. All19 patches apply and changed sources match (`research/patch0019-check.log`). Source sandbox `research/bt22/xnu`, originals `research/pre0019`, objects `research/pthread-objs`. Local TargetConditionals fixture only has target macros for syntax; CI stages the real macOS SDK header and is authoritative. Next Actions artifacts: out-0019 / bt23 / run23.log; run QEMU >=45 seconds. 0019 CI is pending; no 0019 QEMU run yet.
- **Latest kernel implementation `e7d9550`, patches0001-0018; CI `38760004398` PASSED (3m56s)**: https://github.com/dipa-studio/ios-sweet/actions/runs/38760004398. No build is pending. Kernel `xnu/out-0018/kernel.development.sweet`, SHA256 `b3c8d59acc88f93a2c836eb2527a05ed4fbaac7c580a2ea8c3b795137f4aadf1`; checksum verified. Source/log `research/bt22` / `research/run22.log` (baseline for patch0019; no nested .git). New driver/config sources match CI exactly.
- **CPU wait FIXED in QEMU**: SweetCPU uses legacy IOCPU, validates single boot CPU, ml_processor_register -> processor_start -> initCPU real SGI1 -> scheduler/IOKit completion -> ml_set_max_cpus. It does NOT force a flag or skip a wait. CPU APIs passed: Running CPU0, processor_array[0] association, SGI signalling enabled, name, unsupported secondary-start error (`research/check-cpu18.gdb` / `.log`, `research/q0018-api`). Single-core only; SMP and suspend unsupported. Two-CPU topology fails explicitly (`research/q0018-smp`).
- **Next blocker reproduced in 45s QEMU** (`research/q0018-long`, zero unknown glyphs): BSD initialization reaches MAC framework, network mcache and `mbinit: done`, then **`pthread kernel extension not loaded (function table is NULL). @pthread_shims.c:318`**. Do not bypass pthread_init: find/integrate the matching open-source libpthread kernel implementation and register its real function table. A 12s run `research/q0018` looked panic-free before the 30s IORTC wait elapsed; use >=45s or GDB checkpoints for the next iteration. No userland/root filesystem boot yet.
- **Phone 0018 TEMPORARILY BOOTED** 2026-10-15 **15:31:15 UTC**: exactly one FASTBOOT device verified product sweet; send OKAY0.400s, boot OKAY0.134s, total0.539s, exit0. Local log `research/boot0018.log`. This confirms bootloader acceptance only. User was asked for a photo; await it, DO NOT reboot the phone again before their observation. No flashing performed.
- Current hardware image `shim/out/shim-boot-0018.img`, **16,437,248 bytes**, SHA256 **`b7a23595d143a76c72c9fe2cfcc5d77a8f16987b5af1a2703bbffdfa6922908c`**. Phone ADT/payload `shim/out/sweet-0018.adt` / `shim/out/payload-0018.bin` (timer19), unpacked ramdisk exactly matches payload (`shim/out/check-0018`). EntryPA0xb146b488; kernelendPA0xb1ffc000; boot_argsPA0xb2000000/top0xb2004000. Command line `debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam -noprogress`.
- QEMU payload/ADT `research/q0018.bin` / `research/q0018.adt` (timer27). Run `python3 tools/qemu-sweet.py research/q0018.bin research/NEW-OUT --secs 45 --kernel xnu/out-0018/kernel.development.sweet --fail-on-panic`; fresh ADT seed for a new payload. Output fb.png/fb.txt/regs.txt/qemu.log/result.json. Visible panic exit2; blank/incomplete decode exit3; no_panic_observed is snapshot-only, not successful boot. -noprogress prevents the graphical indicator corrupting console text. Qualcomm XPU/bootloader/panel and SMC PSCI still need physical validation.
- Patches0014-0017 fixed PRNG registration/direct SHA256, explicit unavailable trust-cache service with rejected loads/no matches, built-in SweetPlatformExpert, and timer PPI from ADT (phone19/default19, QEMU27). All their checks/artifacts are preserved in the history below. CURRENT SWEET has NO USE_APPLEARMSMP; do not assume gCPUIC/gAIC/gPMGR AppleARMSMP globals exist.
- Local single-file checker: tools/xnu-cc.py research/run22.log research/bt22 FILTER --per-file, output via XNU_CC_OBJDIR. Patch checker `research/check-patch-order.py` applies all18 via temporary index, matches sandbox sources. Sandbox for0018 `research/bt21/xnu`, originals `research/pre0018`, objects `research/cpu-objs`. First compiler issues were missing machine/atomic.h and nonexistent getNameSymbol; fixed and both TUs compiled successfully before CI. Fixtures/artifacts under research are local-only/ignored.
- GDB: mask int(register)&((1<<64)-1) for unsigned kernel pointers; use function-entry manual-call return traps, discard manipulated guests. No QEMU fixture is intentionally left running.

### Earlier active handoff snapshot (superseded)


- **0018 milestone:** Actions `38760004398` PASSED (3m56s), checksums passed, new CPU/build files byte-match CI tree. Kernel `xnu/out-0018/kernel.development.sweet`, SHA256 `b3c8d59acc88f93a2c836eb2527a05ed4fbaac7c580a2ea8c3b795137f4aadf1`; log/tree `research/run22.log` / `research/bt22`. QEMU `research/q0018` 12s: boot CPU registered, SGI1 verified, CPU initialization complete, **BSD initialization entered** (copyright, MAC framework, buffer headers), no panic/zero unknown glyphs. Direct CPU API checks PASS (`research/check-cpu18.gdb`, `.log`, `research/q0018-api`): CPU0 Running, processor matches processor_array[0], real SGI enabled, CPU name correct, secondary-start returns KERN_NOT_SUPPORTED. Two-CPU ADT correctly panics before registration (`research/q0018-smp`). Longer 45s run `research/q0018-long` still running; next BSD wait/fault not yet identified.
- **Prepared 0018 phone image:** `shim/out/shim-boot-0018.img`, 16,437,248 bytes, SHA256 `b7a23595d143a76c72c9fe2cfcc5d77a8f16987b5af1a2703bbffdfa6922908c`. Phone ADT/payload `shim/out/sweet-0018.adt` / `shim/out/payload-0018.bin`, usual debug args with cpus=1 and -noprogress. Unpacked ramdisk byte-compared (`shim/out/check-0018`). Entry PA remains 0xb146b488; kernel end PA 0xb1ffc000, boot_args 0xb2000000/top0xb2004000. User reports FASTBOOT+USB ready; read-only check found exactly one product sweet. NEXT: temporary fastboot boot of this verified image, record send/boot results, then await hardware photo without rebooting again.
- Patch 0018 committed/pushed **`e7d9550`**; Actions **`38760004398`** queued/running: https://github.com/dipa-studio/ios-sweet/actions/runs/38760004398. Do not launch a duplicate run.
- Active continuation: patch **0018** implemented in `iokit/Kernel/arm/SweetCPU.cpp` + arm64 source list + exact qcom,kryo470 personality. Keeps legacy IOCPU, accepts ONLY the single boot CPU, fills ml_processor_info from parsed topology with CPU object as cpu_id, calls ml_processor_register and processor_start. initCPU sends SGI1 via ICC_SGI1R_EL1 and waits (1-second deadline) for real cpu_signal_handler to clear SIGPdisabled. Only after successful startup calls ml_cpu_init_completed/cpusRunning and publishes completion/max CPUs. Secondary startup/suspend are explicitly unsupported. Local C++ compile passed for both TUs (`research/cpu-objs`), all imports resolve, object contains dsb ishst / ICC_SGI1R / isb; all18 patches apply in order and match sources. Sandbox `research/bt21/xnu`, originals `research/pre0018`; next CI artifacts should use `xnu/out-0018`, `research/bt22`, `research/run22.log`. User has the phone available; first run QEMU, then prepare/temporarily boot useful hardware progress.
- Goal: iOS 16 generation XNU on Redmi Note 10 Pro / sweet. User wants persistent progress, commits, kernel builds via `gh` Actions, and this handoff kept current across agent switches. Temporary `fastboot boot` only; preserve Android and backups.
- Latest kernel implementation: **`aa3f991`**, patches **0001-0017**. All four new Actions builds PASSED: 0014 `38748543058` (4m0s), 0015 `38749549779` (4m3s), 0016 `38750733996` (4m3s), 0017 **`38751507437` (4m7s)**. Latest: https://github.com/dipa-studio/ios-sweet/actions/runs/38751507437. No build is pending.
- **Current blocker: CPU initialization has no SWEET CPU driver.** QEMU registers SweetPlatformExpert, then kernel_bootstrap_thread waits in **kperf_init_early -> ml_wait_max_cpus**. Confirmed via actual-kernel GDB call stack (`research/locate-cpu-wait2.log` / `.symbols`) and normal-run `max_cpus_initialized == 2` (MAX_CPUS_WAIT). Do not force the flag or remove the wait. Next implement real CPU registration and completion using XNU's CPU/processor interfaces. CURRENT SWEET uses legacy IOCPU (`USE_APPLEARMSMP` is absent); enabling AppleARMSMP is a separate architectural change requiring GIC/PMGR services. No userland/root filesystem boot yet.
- Fixed this session: PC=0 unregistered PRNG callback (0014, built-in HMAC-SHA256 provider + direct entropy/write_random hashing); absent Image4/AMFI trust-cache service (0015, unavailable runtime, loads rejected and queries no-match); missing platform driver (0016, SweetPlatformExpert exact personality); incorrect QEMU timer IRQ (0017, validated ADT PPI property, phone default19/QEMU27).
- **Latest kernel** `xnu/out-0017/kernel.development.sweet`, SHA256 `055a80190ab998b4df9203f1102072dcc78faad1779a537a514e522b682b582f`. Buildtree/log **`research/bt21` / `research/run21.log`**; all nine changed C/C++/header/config files byte-match local checked sources. Checksums passed. Entry PA `0xb146b488`, kernel end PA `0xb1ff4000`. Preferred baseline for patch 0018: `research/bt21/xnu` (no nested .git).
- **QEMU verified**: `research/q0017-noprogress` ran **30 seconds**, no visible panic, **zero unknown glyphs**, IRQ exceptions returned normally (4 IRQs, tickless idle). It still waits for CPU completion, so this is NOT a completed boot. Earlier 15s run `research/q0017` captured 122 IRQs, timer value27, GICR_ISENABLER0 `0x08000002`, and CPU WAIT; graphical progress overlay corrupted 13 glyphs. Add **`-noprogress`** to keep the console readable. New runner classifies incomplete/blank decoding explicitly (exit3 with --fail-on-panic), visible panic exits2. Snapshot-only; use regs/GDB to diagnose stalls.
- Current QEMU payload/ADT: **`research/q0017-noprogress.bin` / `research/q0017.adt`**. Run: `python3 tools/qemu-sweet.py research/q0017-noprogress.bin research/NEW-OUT --secs 30 --kernel xnu/out-0017/kernel.development.sweet --fail-on-panic`. Generate fresh seed with mkadt for a new payload. QEMU virt models generic ARM execution, not Qualcomm XPU/bootloader/panel or the phone's SMC PSCI conduit.
- **Prepared phone image**: **`shim/out/shim-boot-0017.img`**, 16,416,768 bytes, SHA256 `51ff7fe30b4a6668c3452ffe1da922c5ac30cb8de60625c2a652587ecbd0ec92`. Phone ADT/payload `shim/out/sweet-0017.adt` / `shim/out/payload-0017.bin` (timer19). Unpacked ramdisk exactly matches payload (`shim/out/check-0017`). Command line **`debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam -noprogress`**. NOT sent to phone this session: known CPU-driver wait should be addressed in QEMU first. Last actual phone boot remains 0013; user's latest photo `IMG_20261015_160033.jpg` confirmed the old PRNG PC=0 panic.
- Direct QEMU/GDB API checks: PRNG 600-byte chunking, buffer bounds, changing output, zero-length reads/writes, user reseed, contended refresh, generator1 init/output PASS again on latest0017 (`research/check-prng17.gdb` / `.log`, guest `research/q0017-api`). Trust-cache unavailable-service/argument/output cases PASS on0015 (`research/check-trustcache.gdb` / `.log`). Platform registration + target/product normal/truncated/zero/null/bounds PASS on0016 (`research/check-platform.gdb`, `research/check-platform3.log`). Different platform ID correctly retains IOPanicPlatform fallback (`research/q0016-negative`). Timer PPI32 and size2 correctly panic (`research/q0017-badppi`, `research/q0017-badsize`); omitted property selects19 (`research/q0017-default`). These are API/bring-up checks, not crypto certification or SMP scheduling validation.
- Local checker **`research/check-patch-order.py`** verifies all17 patches and changed source equality using a temporary upstream git index. Fixtures/logs/artifacts under research are local-only and ignored. For GDB unsigned kernel pointers, mask `int(register_value) & ((1<<64)-1)`; x30/x29 may be rendered signed. Stop at a function entry for manual-call return traps, and discard each manipulated guest after API tests. All fixture QEMU guests have been stopped.


- User wants persistent progress toward iOS 16, commits for completed changes, builds through `gh` / GitHub Actions.
- Keep this file current at every milestone so another agent can resume immediately, including when usage limits interrupt a session.
- Patch 0017 committed/pushed `aa3f991`, Actions `38751507437` running: https://github.com/dipa-studio/ios-sweet/actions/runs/38751507437. Next artifacts: xnu/out-0017, research/bt21, research/run21.log. Do not duplicate.
- Patch 0016 kernel downloaded/checksum verified: SHA256 `d06336c54baa06e0df6561a8bd7df98a9b9f7502c9381c62d1a44c045cd1ce46`, `xnu/out-0016/kernel.development.sweet`; buildtree/log `research/bt20` / `research/run20.log`. QEMU `research/q0016` (10s) prints platform expert registered, zero unknown glyphs, no panic observed BUT stalls (timer mapping still wrong until 0017). Direct actual-kernel GDB tests passed for registered instance and target/product names, including maxLength=1/0 and NULL, sentinels intact (`research/check-platform.gdb`, `research/check-platform3.log`, `research/q0016-api3`). First two fixture attempts used premature/wrong return breakpoints; discarded, corrected fixture uses start-return observation then a function-entry return trap. No phone boot yet.
- Patch 0016 CI `38750733996` PASSED (4m3s); artifacts not yet downloaded/booted. Patch 0017 prepared to fix QEMU timer fidelity BEFORE interpreting future no-panic/stall runs: actual `qemu-system-aarch64 -M virt,gic-version=3,dumpdtb=research/qemu-virt.dtb ...` timer property has virtual PPI 11 => INTID 27, while phone uses INTID 19. Kernel formerly hardcoded 19. New optional /arm-io/gic virtual-timer-intid property selects the PPI (validate exact u32 and 16..31); missing property retains phone default 19. One RO-late global drives GIC enable and sleh_irq dispatch. tools/mkadt.py emits phone19/QEMU27. Both C TUs compile (`research/timer-objs`), ADT serialize/parse checks confirm values/addresses, all 17 patches apply and match. Sandbox `research/bt19/xnu`, originals `research/pre0017`; initial local sleh compile failed due read-only exported header not updated, fixed export and BOTH recompiled successfully. CI exports normally.
- Architecture correction for next agent: CURRENT SWEET board_config does NOT define USE_APPLEARMSMP; it compiles the legacy IOCPU path, not cpu_boot_thread/IOPMGR AppleARMSMP. Existing roadmap mentions AppleARMSMP as a future approach. Do not look for gCPUIC/gAIC/gPMGR globals in the current kernel: they are absent. Determine the actual CPU-init wait after platform registration before choosing the next driver architecture.
- Patch 0016 committed/pushed as `0dcdf5c`; Actions `38750733996` running: https://github.com/dipa-studio/ios-sweet/actions/runs/38750733996. Next artifacts: `xnu/out-0016`, `research/bt20`, `research/run20.log`.
- Patch 0016 implemented: new `iokit/Kernel/arm/SweetPlatformExpert.cpp`, arm64 source list, built-in personality in KernelConfigTables.cpp guarded by ARM64_BOARD_CONFIG_SWEET. Matches only xiaomi,sweet at score 10000, keeps IOPanicPlatform fallback for other hardware. Uses IODTPlatformExpert base initialization/power domain and createNubs CPU logical-ID annotation; overrides top-level publishing because base requires nonexistent Apple NVRAM /options. Publishes real CPU/top-level nodes, provides bounded target/product names, and registers the platform service. GIC/PMGR and arm-io child-bus drivers remain separate work. Both C++ TUs compile (`research/platform-objs`), all imports resolve against 0015/own objects, all 16 patches apply and sources match. Sandbox `research/bt19/xnu`; originals `research/pre0016`. NEXT: full Actions/QEMU; inspect CPU boot waits after the platform registers, do not equate absence of panic with successful boot.
- Patch 0015 CI `38749549779` PASSED (4m3s), checksum verified. Kernel `xnu/out-0015/kernel.development.sweet`, SHA256 `ca1b424a596c7058550ad1659080a333e7643270f019656401d80bf2b876645f`; buildtree/log `research/bt19` / `research/run19.log`. QEMU `research/q0015` (10s, zero unknown glyphs) passes trust-cache handling and machine lockdown, then panics `Unable to find driver for this platform: "xiaomi,sweet" @IOPlatformExpert.cpp:2319` (IOPanicPlatform fallback). Next concrete work: add a built-in SWEET IODTPlatformExpert personality/class; keep the fallback for mismatched platforms. No phone boot yet.
- Direct trust-cache API checks PASSED in the actual 0015 kernel under QEMU/GDB (`research/check-trustcache.gdb`, `research/check-trustcache.log`, `research/q0015-api`): runtime pointers NULL, hash/UUID queries return NOT_FOUND, typed/untyped/legacy loads return NOT_SUPPORTED, capabilities outputs zero and bounds preserved, invalid-argument cases still reject. Second PRNG check also verifies contended refresh returns immediately (`research/check-prng2.log`, `research/q0014-api2`).
- Patch 0015 committed/pushed `8f851d4`, Actions run `38749549779` running: https://github.com/dipa-studio/ios-sweet/actions/runs/38749549779. Do not duplicate.
- Direct PRNG API checks passed in the REAL 0014 kernel under QEMU/GDB, stopped before trust-cache init (`research/check-prng.gdb`, log `research/check-prng.log`, guest `research/q0014-api`). Invoked read_random for 600 bytes (chunking and buffer sentinel intact), repeated output differed, zero-length read/write succeeded, write_random(64-byte input) succeeded, secondary generator 1 initialized and generated distinct output. QEMU log has no exceptions during these checks; guest was discarded after the tests. This tests API behavior, not a cryptographic certification or SMP scheduling.
- Patch 0015 implemented in `bsd/kern/kern_trustcache.c`: SWEET with missing Image4/AMFI marks both runtime pointers NULL and logs service unavailability. Existing static loader handles NULL. Public load APIs return KERN_NOT_SUPPORTED; hash/UUID queries return KERN_NOT_FOUND; capabilities outputs are zero with KERN_NOT_SUPPORTED. Invalid-input checks remain, and Apple paths/available-provider initialization retain existing behavior. No trust is granted. Local arm64 compile passed (`research/trustcache-objs`), all 15 patches apply and sources match. Sandbox `research/bt18/xnu`, baseline `research/pre0015`. Next: Actions/QEMU and direct unavailable-service API checks using GDB.
- Patch 0014 CI `38748543058` PASSED (4m0s), artifact checksum passed. Kernel `xnu/out-0014/kernel.development.sweet`, SHA256 `741de20c851755d333759d7e668346f3edb4f325efac4cc7c142d80d1f5ff75c`; buildtree/log `research/bt18` / `research/run18.log`. QEMU run `research/q0014` (10s, zero unknown glyphs) prints `SWEET PRNG: HMAC-SHA256 registered`, passes commpage initialization, loads vnguard policy, THEN panics `image4 interface not available @kern_trustcache.c:253`. PC=0 fault FIXED IN QEMU. No new phone boot performed.
- Next work: SWEET currently has neither AppleImage4 nor AMFI. `trust_cache_runtime_init` unconditionally requires both; unlike BCM2837, SWEET enters this startup path. Investigate an explicitly unavailable trust-cache runtime with rejected loads/no query matches while providers are absent; preserve all Apple-platform checks. Merely skipping the startup call would leave later AMFI/IMG4 dereferences unsafe. Existing load_static_trust_cache already handles trust_cache_rt == NULL.
- QEMU runner now supports `--kernel MATCHING_KERNEL --fail-on-panic`: runtime font extraction from the payload produces exact `fb.txt`, plus `result.json`; a visible panic returns 2. Baseline 0013 re-run `research/q0013-text` detects the same NULL callback panic with zero unknown glyphs. Synthetic glyph roundtrip (including literal `?`) and invalid-VA rejection passed. Screen rows remain circular, not a full log; `no_panic_observed` does not prove successful boot. README has the invocation.
- Patch 0014 committed/pushed as `be61f99`; Actions run `38748543058` is running: https://github.com/dipa-studio/ios-sweet/actions/runs/38748543058. Do not start a duplicate build.
- 2026-10-15 active: hardware photo `IMG_20261015_160033.jpg` confirms the same PC=0 instruction-fetch abort as QEMU (LR `0xfffffe0007443fe4` = read_random). Independently reproduced with kernel 0013 in `research/q0013` (8-second run); prior allocator fix works. Latest tooling commit reviewed: `8d66d2d`.
- Patch 0014 implemented: registers a built-in HMAC-SHA256 DRBG provider at EARLY_BOOT/FIRST, before commpage creation. A shared mutex serializes output/reseed across CPUs (correctness first; no per-CPU scaling yet), initgen validates CPU identities, refresh uses try-lock and the existing entropy filter/health tests. SWEET entropy accumulation and write_random now use the built-in SHA256 directly; no incomplete g_crypto_funcs table is registered. The existing bootloader-seed requirement remains enforced.
- Local validation: both PRNG translation units compile to arm64 objects in `research/prng-objs`; no SHA256 wrapper imports remain. All 14 patches apply in CI order and resulting PRNG sources match local inputs. Sandbox `research/bt17/xnu`, originals `research/pre0014`, checker `research/check-patch-order.py`. NEXT: Actions kernel build, download to `xnu/out-0014`, run the QEMU payload before requesting another phone boot. Baseline QEMU ADT/payload are `research/q0013.adt` / `research/q0013.bin`.
- 2026-10-15 08:15 QEMU EMULATION WORKS (`tools/qemu-sweet.py`, see "QEMU emulation" below). Patch 0013 VERIFIED in QEMU: boot passes kmem_crypto_init and ulock_initialize. NEXT BLOCKER (reproduced in QEMU, expected on hardware too): `pmap_create_commpages -> random() -> RandomULong -> read_random -> prng_funcs.refresh == NULL` (instruction fetch abort at pc 0, lr read_random+0x34). Nobody calls `register_and_init_prng` (closed corecrypto kext does it on Apple). Fix = patch 0014: SWEET-registered cckprng_funcs provider (osfmk/prng/prng_random.c); note random_cpu_init also panics while !prng_ready. The 07:26 hardware boot of 0013 will most likely show this same panic.
- Previous hardware boot: patch 0013 (`a3a46e2`) CI `38686345689` PASSED (3m44s), image `shim/out/shim-boot-0013.img` was temporarily booted on 2026-10-15 at 05:26 UTC: send OKAY (0.407s), boot OKAY (0.134s), total 0.546s. Superseded by the hardware/QEMU PC=0 observation and patch 0014 work above.
- Latest kernel implementation commit: `8f851d4`. Latest successful kernel CI: `38749549779` (patch 0015), https://github.com/dipa-studio/ios-sweet/actions/runs/38749549779.
- CURRENT image: `shim/out/shim-boot-0013.img`, 16,412,672 bytes, SHA256 `110d1c46aee4b60253db24b6535e9781c4cf0fd25ca2a70e9016cf81378cea25`. Kernel `xnu/out-0013/kernel.development.sweet`, SHA256 `f0b1d375995316c550ce7014ff234d8271e9b9ac2857795ceff41b76ba2cd740`, plain arm64. CI log confirms 0013 applied; checksums passed. Entry PA `0xb146b488`, kernel end PA `0xb1ff4000`.
- Current log/buildtree: `research/run17.log`, `research/bt17` (extracted, no nested .git; preferred baseline for patch 0014). Payload/ADT: `shim/out/payload-0013.bin`, `shim/out/sweet-0013.adt` (includes /defaults). Unpacked ramdisk byte-compared with payload in `shim/out/check-0013`.
- Patch-0012 original image: `shim/out/shim-boot-0012.img`, 16,412,672 bytes, SHA256 `cf4b8ec4a65a51888d71c17d09cd0831d6b761b90e2531fdb8e575c32f4fd24a`. Kernel `xnu/out-0012/kernel.development.sweet`, SHA256 `69b78f49f6459cc63a0af44e7cf73c1779ef72130ef72b12ae86c88183ffc742`; checksums passed and sweet_early_relocate symbol present. Entry PA remains `0xb146b488`, kernel end PA `0xb1ff4000`.
- Patch-0012 log/tree: `research/run16.log`, `research/bt16` (extracted, no nested .git; preferred baseline for next patch). CI log confirms 0012 applied. Payload `shim/out/payload-0012.bin`, ADT `shim/out/sweet-0012.adt`; packed ramdisk byte-compared with payload in `shim/out/check-0012`.
- Active payload command line: `debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam`.
- Latest observed photo: `/home/dipa/Downloads/IMG_20261015_071346.jpg` (local only). Stages 9 (kernel framebuffer VA), 10 (TTBR0 off/TLB flush), 11 (physmap table pointers) and 12 (calling pmap_bootstrap) all visible. Persistent diagnostics are VERIFIED ON HARDWARE.
- pmap.c:1987 is the assert after SecureDTLookupEntry(NULL, "/defaults", &entry). The pmap-max-asids property itself is optional; an empty /defaults uses XNU's MAX_ASIDS. Do not bypass the assertion or guess an ASID limit.
- Previous payload-only fix image: `shim/out/shim-boot-0012-defaults.img`, SHA256 `3ff61a268853c6ea7cbf284833f1346a1d791980ca366b6e1a215a86e040512b` (16,412,672 bytes). Same kernel/CI as 0012; ADT 2516 bytes (`shim/out/sweet-0012-defaults.adt`), root /defaults present with no ASID override. Payload `shim/out/payload-0012-defaults.bin`; unpacked ramdisk exactly matches payload (`shim/out/check-0012-defaults`). This boot reached the allocator crypto NULL-pointer fault below.
- Latest hardware photo: `/home/dipa/Downloads/IMG_20261015_071608.jpg` (local only). Normal serial framebuffer console works. VM bootstrap/zone initialization, logging, scheduler, IPC, KDP and ulock_initialize print before the kmem_crypto_init data abort. gPanicBase warnings are expected because PLATFORM_PANIC_LOG_DISABLED is configured, and are not the faulting call.
- Faulting instruction: `ldr x0, [x8, #0x150]` in crypto_random_kmem_ctx_size; x8 = NULL g_crypto_funcs. Source: libkern/crypto/corecrypto_rand.c and osfmk/vm/vm_kern.c:2448. rand.h explicitly permits NON-cryptographic kmem RNGs, but requires no locking in generation and context size <=256. Do not substitute read_random here: the global PRNG provider is also unregistered and kmem generation must remain lock-free. early_random may seed contexts during single-CPU bootstrap; it uses the built-in HMAC-SHA256 DRBG with the host-generated ADT seed.
- Patch 0013 keeps the replacement entirely private to vm_kern.c: SplitMix64 state is 8 bytes per CPU/sizeclass, initialized using early_random. Uniform selection uses rejection sampling to avoid modulo bias. Other platforms retain the original corecrypto calls; SWEET's generic crypto APIs/registration remain untouched. Reference: https://prng.di.unimi.it/splitmix64.c (Sebastiano Vigna, public domain).
- Validation: vm_kern.c compiles to arm64 (`research/kmem-rng-objs`, using `research/run16.log` + `research/bt16`). Undefined symbols include early_random and NO crypto_random_* references. All 13 patches apply in CI order and match the checked source. Original saved as `research/vm_kern.pre0013.c`.
- RNG host checks: extracted actual new helper in `research/kmem-rng-check.c`; 16,384 outputs match the author's downloaded reference (`research/splitmix64-reference.c`), 147,456 bounded outputs satisfy their limits (including 1 and UINT64_MAX), and a forced rejection advances correctly. Full kernel crypto services and the registered kernel PRNG provider remain future work; this patch only supplies the allocator RNG contract.
- Patch-0011 artifacts: kernel `xnu/out-0011/kernel.development.sweet`, log `research/run15.log`, extracted buildtree `research/bt15` (no nested .git). CI log confirms patch 0011 applied; artifact checksums passed. Kernel is plain arm64, entry VA `0xfffffe000746b488` -> PA `0xb146b488`, kernel end PA still `0xb1ff4000`.
- Patch-0011 image: 16,412,672 bytes, SHA256 `29ad5cbfc752473de4af2c471a24a8b34f92da4bff5afec65c614b90cd3ad53a`. Kernel SHA256 `8ac3a956894b09f7bd0d890de8c5de38c65513287feb1e1bcd12db8ca772ee5c`. Payload/ADT in `shim/out/payload-0011.bin`, `shim/out/sweet-0011.adt`. Header unpacked/checked in `shim/out/check-0011`.
- First patch-0011 attempt timed out waiting for FASTBOOT; superseded by the successful send/boot recorded above. Do not repeat the boot before the user reports the current screen.
- Patch-0011 photo: `/home/dipa/Downloads/IMG_20261015_070218.jpg` (local only). Visible stages 1-8 and old red shim text; entry PA B146B488, boot args PA B1FF8000 / top B1FFC000. No evidence yet locating execution after stage 8.
- Patch-0012 sandbox: `research/bt15/xnu` (NO nested .git). Proposed permanent debug VA: VM_MIN_KERNEL_ADDRESS + ARM_TT_L2_SIZE, in the reserved gap below gVirtBase and above low globals; map the same PA framebuffer as Normal-NC in the final TTBR1 before arm_vm_physmap_init changes phystokv(). Keep the early panic sink until normal kprintf startup.
- Patch 0012 validation: all 4 changed C translation units compiled to arm64 objects in `research/post-ttbr0-objs`; internal header export added to osfmk/arm64/Makefile and recreated locally in EXPORT_HDRS for pe_serial.c. All 12 patches apply in CI order and match all 6 edited files. Baselines are saved under `research/pre0012/`.
- Actual mapping-helper host model (`research/early-map-check.c`, barrier stubbed only for host compilation) confirms: VA `0xfffffe0002000000`, L1 index 2016, L2 index 1; descriptor `0x006000009c000605` = framebuffer PA, Normal-NC, outer-shareable, EL1 RW, PXN+UXN. All other L2 entries preserved. The gap is excluded by ARM_LARGE_MEMORY's pmap_virtual_region(0).
- Next boot command line MUST add `-enable_kprintf_spam`: DEVELOPMENT disables kprintf_output by default even when DB_KPRT is set (`pexpert/arm/pe_kprintf.c`). Planned command line: `debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam`.

### Patch 0012 screen legend (after original stages 1-8)
- 9: kernel framebuffer VA live; 10: TTBR0 off / TLB flushed; 11: physmap pointers rebound.
- 12: calling pmap_bootstrap; 13: pmap_bootstrap returned; 14: early I/O page tables ready; 15: arm_vm_init returned.
- 16: calling serial_init; 17: fbcon config read / mapping; 18: fbcon mapping returned; 19: serial_init returned; 20: kprintf startup complete.
- Normal serial initialization clears the screen, so earlier stages may disappear before 19. If serial exists, early console disables after 20; otherwise early panic output stays enabled.
- Local source sandbox: `research/bt13/xnu` (git baseline `623b060`, patches 0001-0008 already in baseline; uncommitted export edits correspond to patch 0009). Preserve those edits when producing patch 0010.
- Previous compile log/tree: `research/run13.log`, `research/bt13`; previous kernel: `xnu/out/kernel.development.sweet`. New successful log/tree: `research/run14.log`, `research/bt14`; new kernel: `xnu/out-0010/kernel.development.sweet`.
- Current device access: patch-0012 image was temporarily started from FASTBOOT; no adb connection is expected. Never flash partitions for bring-up; use `fastboot boot` with the shim image.
- Patch `0010` lives in `xnu/patches/0010-sweet-early-framebuffer-debug.patch`. Its exact compiled sources are under `research/bt13/xnu`; generated objects are in `research/early-objs`.
- Local checks passed: all 5 changed/new translation units compiled to arm64 Mach-O objects; new console only imports `_doprnt` and `iso_font` (both exist in the previous kernel). All 10 patches applied to a temporary upstream git index in CI order, and all 7 resulting changed source files matched the local compile inputs.
- Reproduce changed-file compilation: `XNU_CC_OBJDIR="$PWD/research/early-objs" python3 tools/xnu-cc.py research/run13.log research/bt13 arm_init.c arm_vm_init.c kern/debug.c arm64/start.s osfmk/arm64/sweet_early.c --per-file` (create the output directory first). The helper now accepts explicit new source paths absent from the old artifact's Makefiles and rejects empty selections.
- Device command result: `adb reboot bootloader`, then `timeout 30s fastboot boot shim/out/shim-boot-0010.img`: send OKAY (16028 KB), boot OKAY, total 0.541s. This confirms bootloader acceptance only, not XNU progress.
- The successful boot above was on 2026-10-14. On 2026-10-15, `timeout 45s fastboot boot ...` timed out waiting for a device; no image was sent. Boot image SHA256 rechecked and unchanged. No new build is needed to repeat the trial.
- Earlier retry: `timeout 90s fastboot boot shim/out/shim-boot-0010.img` timed out (exit 124). This is superseded by the successful 2026-10-15 repeat boot recorded above; do not repeat it until the user reports the screen.
- User observation confirms MMU-on C entry, platform expert, CPU topology/bootstrap, startup bootstrap and cpu_init all complete. Failure is within arm_vm_physmap_init (non-XNU_MONITOR branch), before stage 8 / TTBR0 teardown. Old red shim text remains behind the early console; this is expected because only written rows are cleared.
- New edit/compile sandbox is `research/bt14/xnu` (extracted artifact, NO nested .git; `git diff` there would act on the parent project). Use a saved baseline file / generated unified diff, or explicitly initialize a local baseline before editing. `research/bt13/xnu` does have its own baseline git repo.
- Exact user-reported panic: `arm_vm_init.c:1606 Assertion failed: (temp_ptov_table[ptov_index - 1].va + temp_ptov_table[ptov_index - 1].len) <= physmap_end`.
- Root cause: MacOSX build sets `ARM_LARGE_MEMORY=1`; `XNU_MONITOR` is off. Block alignment in arm_vm_physmap_slide can add gaps, but the non-PPL large-memory physmap_end omitted the padding already present in the small-memory branch. Patch 0011 reserves PTOV_TABLE_SIZE*ARM_TT_TWIG_SIZE (8*32MB) in both the aperture bound and its L1 allocation; monitor/PPL builds retain zero padding. The assertion is preserved.
- Validation: `arm_vm_init.c` compiled to an arm64 object using `research/run14.log` + `research/bt14` (object in `research/physmap-objs`). All 11 patches apply in CI order and produce exactly that source. Host harness `research/physmap-check.c` extracts the real XNU slide function with page-table-write stubs: all 65,536 page-aligned slides within 1GB checked against the current kernel memory layout; old bound fails 65,504 cases, padded bound fails zero; worst overrun 0x1ffc000 bytes. Baseline source saved as `research/arm_vm_init.pre0011.c`.
- CI: https://github.com/dipa-studio/ios-sweet/actions/runs/38638702083 (success; artifacts and full log downloaded).
- New image: `shim/out/shim-boot-0010.img` (16,412,672 bytes, SHA256 `ed2c270e0081bad5ff517be415f9bfe8805463aea7866732203fa97ac737e64e`). Previous image preserved as `shim/out/shim-boot-pre0010.img`.
- New kernel SHA256: `3ee05270cc291c49589a101678f904b1b69cb2f2575e05398bce8a4e052f409a`. Artifact checksums passed; arm64 (not arm64e), early-console symbols present. Payload entry VA `0xfffffe000746a488` -> PA `0xb146a488`; kernel end PA `0xb1ff4000`. Command line remains `debug=0xc serial=3 cpus=1 keepsyms=1`.

### Patch 0010 screen legend
- Bottom-left white 64x32 tile: assembly entered `start_first_cpu`, before page tables/MMU.
- Text `SWEET EARLY 1`: entered `arm_init` with MMU on; 2: platform expert done; 3: CPU topology done; 4: CPU bootstrap done; 5: startup bootstrap done; 6: CPU init done; 7: entering `arm_vm_init`; 8: leaving bootstrap TTBR0.
- `SWEET EARLY PANIC:` prints a copy of panic arguments before normal panic handling needs per-CPU/thread state.
- In patches 0010/0011 the console disabled before TTBR0 invalidation; patch 0012 replaces that with a persistent kernel VA alias and diagnostics through normal serial/kprintf startup (see its legend above).
- Screen contents require a physical observation from the user: adb cannot capture a framebuffer after Android has been replaced by a bare-metal kernel.

## QEMU emulation (2026-10-15)
- `tools/mkadt.py OUT.adt --qemu` = same ADT with QEMU virt GICD 0x08000000 / GICR 0x080a0000 / CNTFRQ 62.5 MHz.
- `tools/qemu-sweet.py PAYLOAD OUTDIR [--secs N] [--hmp "x /8gx ADDR"] [--gdb]`: host-side copy of shim/loader.c
  (segments + ADT + boot_args at their PAs, 6-instruction stub sets x0 and jumps), `-M virt,gic-version=3 -cpu cortex-a76`
  (same ID_AA64MMFR0 as Kryo 470), 4G RAM so 0x9c000000 fb and 0xb0000000 kernel are plain RAM.
  Outputs `fb.png` (the screen), `regs.txt`, `qemu.log` (exceptions with ESR/FAR/ELR). `--gdb` halts with a stub on :1234
  (system `gdb` + `set architecture aarch64`, `hbreak *VA` works with the MMU on).
- Not emulated: Qualcomm XPUs, ABL, real panel, PSCI conduit (QEMU virt uses hvc). Hardware still decides those.
- Example: `python3 tools/mkadt.py /tmp/q.adt --qemu && python3 tools/mkpayload.py xnu/out-0013/kernel.development.sweet /tmp/q.adt /tmp/pq.bin --cmdline 'debug=0xc serial=3 cpus=1 keepsyms=1 -enable_kprintf_spam' && python3 tools/qemu-sweet.py /tmp/pq.bin /tmp/q`

## Layout
- `backup/`  partition dumps + full sdb..sdf LUNs, `SHA256SUMS` (all verified on-device == local)
- `dtb/`     live FDT (from OrangeFox), PixelOS boot.img dtb, dtbo, dts versions
- `shim/`    bare-metal boot shim (`./build.sh` -> `out/shim-boot.img`)
- `research/` mainline sm7150 dts, XNU pe_fiq.c etc, PocketDarwin patches
- `tools/unpack_bootv2.py`

## Device access
- No root in PixelOS 17 (user build, adb root disabled). Root = `fastboot boot recovery/recovery.img` (OrangeFox R12.0_2, temp boot, not flashed).
- `fastboot boot` works for stock boot.img, OrangeFox, and our shim.
- Shim resets itself via PSCI SYSTEM_RESET; IMEM restart_reason 0x77665500 is seen
  (bootreason=bootloader) but ABL still boots Android, so it does not stop in fastboot.

## Hardware facts (live DT + shim measurements)
- Framebuffer (ABL cont splash): 0x9c000000, 1080x2400, stride 4320, a8r8g8b8, panel is DSC *video* mode (no kick needed).
- RAM: 0x80000000+2G, 0x100000000+0xfcc00000. Live reserved-memory = PixelOS base dtb + sweet dtbo fixups.
- GICv3: GICD 0x17a00000, GICR 0x17a60000 (stride 0x20000, 8 PEs). GICD_TYPER 0x007B041D: SecurityExtn=1 (DS=0).
  ABL leaves GICD_CTLR = 0x10 (ARE_NS on, groups off). Writing 0x13 reads back 0x12: EnableGrp1A (bit1) is the one that matters.
- GIC Group 1 VERIFIED (shim 2c): vtimer INTID 19 = 30 IRQs/300ms, ptimer INTID 18 = 30, SGI 1 to self = 10/10.
  ICC_SRE=1 already, ICC_CTLR 0x8440, priority/enable writes stick. GICR_IGROUPR0 and GICD_IGROUPRn read 0 from NS
  even though Group 1 delivery works (RAZ in NS view) - do not use them as a health check.
  INTID 28 shows pending constantly (unknown PPI 12).
- Timer 19.2 MHz. Qualcomm PPI numbering: secure-phys/phys/virt/hyp = PPI 1/2/3/0 -> vtimer INTID 19, ptimer 18 (NOT 27/30).
- PSCI 1.1 via SMC, SMCCC 1.1. CPU_ON ok; SYSTEM_SUSPEND and SYSTEM_RESET2 unsupported.
- SMP: CPU_ON works for all 7 secondaries (MPIDR 0x81000n00).
- Entry EL1, MMU off, x0 = DTB (magic ok). ID_AA64MMFR0 = ...101122: 16K granule YES, 4K YES.
- No serial console: debug UART SE is in SPI mode on sweet. Screen is the only debug channel.

## XNU implications
- XNU GICv3 path (pexpert/arm/pe_fiq.c, VMAPPLE) puts the timer (PPI 27) in Group 0 = FIQ. With SecurityExtn=1,
  Group 0 is secure -> impossible from NS EL1. Need: Group 1 IRQ, ICC_IGRPEN1, INTID 19, and the timer handled in the IRQ path.
- XNU VMAPPLE PSCI uses `hvc`; sweet needs `smc`.
- PocketDarwin NonAppleGenericCpu.patch only swaps -mcpu=apple-h7 for -march=armv8-a.

## Milestone 3 (2026-10-14): 16K MMU verified
- ABL loads the Image at 0x80080000 (base 0x80000000 + 0x80000) regardless of text_offset=0.
- 16K granule, T0SZ=28 (L2 start, 32MB blocks), MAIR 0x44ff00, TCR 0x1409CB51C, PARange=2 (40-bit PA).
- Only own image pages WB (Qualcomm XPUs: never map carve-outs cacheable); fb Normal-NC; rest Device.
- AT S1E1R checks all as expected; unmapped -> translation fault L2.
- Fill fb: 110 ms (MMU off) -> 3.5 ms (NC). Memory loop 70 ms -> 0.7 ms. vtimer + SGI IRQs still fine with MMU on.

## XNU loader design notes (xnu-8796)
- Entry: `_start` -> `start_first_cpu`, x0 = boot_args (PA), MMU off, EL1. boot_args: Revision/Version 2,
  virtBase/physBase/memSize/topOfKernelData, Boot_Video (fb 0x9c000000, rowBytes 4320, 1080x2400, depth 32),
  deviceTreeP/Length (ADT), CommandLine[608], bootFlags, memSizeActual.
- start.s maps [kernel mach header .. physBase+memSize) with cacheable BLOCKS. On Qualcomm every XPU carve-out
  must therefore lie below the kernel: use physBase = 0xb0000000 (above ramdump_fb 0xaf000000+16M,
  cdsp_sec, qseecom), end before rmtfs 0xfde01000 -> memSize ~0x4d000000 for bring-up.
- Base ADT: iPhone 8 d20ap DeviceTree from iOS 16.7.16 IPSW (tools/remotezip.py + tools/adt.py; LZFSE payload).
  Template values are empty: the loader must fill chosen/*, memory-map, cpu*/reg etc. like iBoot.
- XNU build: GitHub Actions (dipa-studio/ios-sweet, xnu.yml) via blacktop/darwin-xnu-build, MACOS_VERSION=13.5.
  New-clang fixes in xnu/patches; Xcode 16 iig is incompatible (IORPC.kernelContent) -> macos-14 runner, oldest Xcode.

## Kernel architecture plan (SWEET machine config)
- First stock build (VMAPPLE) is arm64e (PAC). Kryo 470 = ARMv8.2, no PAC -> SWEET must build plain arm64
  (HAS_APPLE_PAC is only defined for __arm64e__, so arm64 drops PAC automatically).
- Template: VMAPPLE (16K pages, GICv3 code in pe_fiq.c) minus APPLEVIRTUALPLATFORM hypercalls/paravirt PAC,
  plus BCM2837 (generic ARM: no APPLE_ARM64_ARCH_FAMILY Apple sysregs). Do not link the KDK lib<cfg>.os.*.a.
- Timer: XNU expects it on FIQ (sleh_fiq -> rtclock_intr). SWEET: GIC Group 1, so sleh_irq must ack ICC_IAR1,
  route INTID 19 to the same timer path, SGIs to cpu_signal_handler, EOI via ICC_EOIR1.
- SMP/interrupts: open-source AppleARMSMP (USE_APPLEARMSMP) needs an IOInterruptController (AIC role) and an
  IOPMGR (CPU power -> PSCI CPU_ON via SMC). Plan: built-in IOKit classes (SweetGIC, SweetPMGR, platform
  expert) compiled into the kernel and matched via iokit/KernelConfigTables.cpp -> no closed kexts needed.
- Debug: xnu patch 0003 sweet-fbcon = kprintf drawn on the framebuffer (ADT node "sweet-fbcon").
- ADT /arm-io ranges must not map to parent 0 (pe_arm_get_soc_base_phys()==0 disables serial): use parent 0x1000000.

## Status 2026-10-14 late: first XNU boot attempt
- SWEET kernel builds (CI run 38635343732, patches 0001-0009). Verified offline: arm64, no PAC, no >v8.2 code,
  70300 classic relocs all in range (slide 0 = no loader work), entry = __start.
- Boot: shim loader worked (initrd 0x846F0000-0x855FE3E0, BOOTARG 0xB1FF8000, JUMP 0xB146A488) but screen stayed
  red -> xnu died/hung before serial_init (fbcon). kprintf is a no-op before STARTUP_SUB_KPRINTF.
- Historical next-step plan (patch 0010, now implemented and built; see active handoff above): early fb debug channel
  1. start.s start_first_cpu (after mov x20,x0 / mov x21,#0): PA marker band (MMU off, direct store to 0x9c000000).
  2. start.s after both create_bootstrap_mapping calls: add ONE block entry to the existing V=P L2 table
     (x25 + 2*PGBYTES; do NOT call create_bootstrap_mapping again: fb and RAM share L1 entry 0, it would replace
     the L2 table). Entry = TYPE_BLOCK|VALID|SH(OUTER)|ATTRINDX(CACHE_ATTRINDX_WRITECOMB=1)|AF|PNX|NX|0x9c000000,
     index = (va & ARM_TT_L2_INDEX_MASK) >> ARM_TT_L2_SHIFT.
  3. new osfmk/arm64/sweet_early.c (+files.arm64 entry): sweet_early_mark(n) colored bands at screen bottom and
     sweet_early_putc using iso_font via VA=PA while the bootstrap TTBR0 is live; disable before
     arm_vm_init's set_mmu_ttb(invalid_ttep) (arm_vm_init.c:2148).
  4. markers in arm_init after PE_init_platform, ml_parse_cpu_topology, cpu_bootstrap, kernel_startup_bootstrap,
     cpu_init, before arm_vm_init.
  5. panic hook at top of panic_trap_to_debugger: va_copy + _doprnt(fmt, &copy, sweet_early_putc, 16).
  Verify with tools/xnu-cc.py (compile+symbols) and patch-order simulation before the single CI run.

## Status 2026-11-16 late: probe81 GPU shapes, touch, jetsam, SweetMali

- probe81 (a10gpu=1 a10audio=1 a10audio_diag=1 a10prof=15): **all six GPU table
  shapes ran** (stock AArch64, stock + PTW outer-shareable, Panfrost AArch64
  INA 7, Mali LPAE attr 0/1, A21s three-level), each followed by a successful
  identity control job.  The loader leaves AS0..AS3 unmapped (transtab 0,
  transcfg 0), so every shape is written into all four spaces and the GPU is
  reset before each: a faulted Bifrost slot stays faulted.  Chosen format for
  the driver: the stock kbase one, TRANSTAB = bare table PA, TRANSCFG
  0x02000006, MEMATTR 0x8d888f88, tables phys|0x403, leaves phys|0x743.
- probe81 profiler: 11776 ticks over 2 CPUs, top CPU SpringBoard 1955,
  kernel_task 1488, locationd 548, backboardd 529; the system is not CPU
  saturated, so latency/serialisation and the missing GPU offload dominate.
  Panel copy is 3-6 ms per present, not the limiter (many 10 s windows show 0
  swaps on a static screen).
- probe81 touch: the 0156 bring-up works (ID `ac 7a 70 ff ff`, boot status 20,
  SET_TOUCHFUNCTION 61 00, sense-on), then the bit-banged bus fails under app
  launch load and the driver power-cycles.  One MOVE event was parsed; the IC
  queue had 63 stale events.  0156 adds preemption-protected transactions; if
  it still loses the bus the next step is the HSI2C controller
  (hsi2c@13930000, USI mode 0x10032000 <- 3, 400 kHz), not more bit-banging.
- 0157 (jetsam): MASTER.arm64.sweet is MacOSX-based and its VM_BASE had no
  jetsam, so launchd's SET_JETSAM_HIGH_WATER_MARK returned EINVAL, nothing
  reclaimed memory and with no writable swap volume the VM only dropped file
  pages.  0157 adds `jetsam` to VM_BASE, the macOS-target swap-file macros in
  vm_compressor_backing_store.c and an A10 override that keeps band-based
  jetsam on with the iPhone X per-process high-water limits off
  (`sweet_memlimits=1` restores them).
- 0158 (SweetMali): the a510f Mali driver ported to the G71 -- pd-g3d through
  PMU 0x40a0/0x40a4, CMU_TOP/CMU_G3D gates and QCH, soft reset, 4-level
  AArch64 tables in the stock kbase format, 64 KB-granule VA allocator with
  the 16 MiB shader window, BOs from IOBufferMemoryDescriptor mapped
  write-combined into the client, queued submits (selector 17) with a worker
  thread, selector 18 waits, panfrost GET_PARAM values, WRITE_VALUE self-test.
  Opt-in: `sweetmali=1`.  Next: Mesa 26.2.4 panfrost + sweet_drm_pan.c +
  the sailfish EAGL shim, delivered as a dyld insert into backboardd.
- CI note: a push cancels the queued/running build (concurrency group), so
  patches are pushed one batch at a time and the artifact is downloaded before
  the next push.

## Status 2026-11-23: probe93 kmem panic, 0165 largest-hole anchor

- probe93 (0164 kernel, full-RAM ADT, `sweet_mem4g=1 nointr_consio=1 debug=0xd`)
  panicked in `kmem_range_init`: `vm_map_locate_space failing for claim
  kmem_ptr_range`.  The early console was overwritten by the video console, so
  none of the 0164 `sweet_early_hex` values survived; the retry-from-min also
  failed.
- Geometry: on this non-KTRR/non-CTRR build `pmap_virtual_region` region 3
  reserves `[VM_MIN_KERNEL_ADDRESS, LOW_GLOBAL_BASE_ADDRESS)` (64 GB) as
  bootstrap mappings, and region 2 reserves 32 MB at `LOW_GLOBAL_BASE_ADDRESS`
  for the early framebuffer alias.  The physmap sits just above the kernel
  (`physmap_base = phystokv(topOfKernelData)` plus a random slide of up to
  1 GB), so the free space is a small gap between the low globals and the
  static kernel region plus a multi-GB gap between the static region and
  VREGION1 near the top.
- `kmem_fuzz_start()` is first-fit from `kernel_map->min_offset`, so it lands
  in the small low-globals/static gap, while the claims are sized from
  `vm_map_sizes`'s *largest* free extent (the upper gap).  The fuzz-end anchor
  therefore does not match the hole the claims must fill.
- 0165 anchors the claim loop at the start of the largest hole from
  `kernel_map->holes_list` (or right after the fuzz allocation if it landed in
  that hole), removes the unsafe retry-from-min (it can overlap already
  assigned claims), and replaces the early-console diagnostics with `printf`
  (`kmem free=`, `kmem map=`, `kmem holes=`, per-claim `kmem claim`/`-> kr=`,
  and `KMEMFAIL`).
- CI run for 8f49ff4 is green; the 0164 verify marker was fixed to the printed
  `retry at` string and is now superseded by the 0165 markers.
- Next: build probe94 with the 0165 kernel, flash from TWRP, and read the
  `kmem` lines on the video console.  If the largest-hole anchor is right the
  boot proceeds past kmem; if not, `kmem free` vs `kmem holes` shows whether
  `vm_map_sizes` and the hole list disagree.

## Status 2026-12-07: full-RAM 0168, touch 0169/0170, QEMU blind spot

- 0168 (commpage text VA alignment, bounded retry, commpage allocation
  checks) is CI-green in run `46043627792`; QEMU passes 1/2/4 cores with
  `kmem claims=883a98000` and `placed=free0`.  The phone has not run 0168:
  probe95 was built with the old `0xC4000000/0x24F00000` ADT and no
  `sweet_mem4g=1`, so it is not a valid test.
- 0169 (`92761a4`) adds the touch HSI2C transport at `0x13930000` (USI0
  channel 1): QCH `0x10013008`, PCLK gate `0x10012028`, USI0 mode 2 default
  (3 as an experiment), GPC2-2/3 function 2, as-found timing with the
  `FS2=0x7c0ff8f8` fallback, polled auto-mode transfers, 24-bit trailing
  count, NAK-vs-error classification, bounded 100 ms/20 ms polling and
  automatic bit-bang fallback.  Bit-bang remains the default under QEMU
  and the first hardware test.
- 0170 (`a1a9f9c`) fixes the `sec_ts_write()` stack bound: `uint8_t buf[4]`
  holds the register plus at most three data bytes, so `len==4` must be
  rejected.  The resulting kernel is byte-identical to 0169
  (`B9925636...`) because current callers pass 0 or 2; it is source
  hardening, not a new machine-code build.
- CI `47858161214` is green.  QEMU 0169/0170 runs only reach
  `SWEET CPU: boot logical=0`; they never enter `sweet_emmc_rootdev()` and
  therefore never call `a10_touch_init()`.  The QEMU passes prove early
  boot only, not HSI2C or touch.  This limitation is documented in
  `docs/QEMU_A10.md`.
- Device artifacts prepared: `a10-2core-0168.bin`,
  `a10-2core-0170.bin`, `boot-a10-2core-0168.img`,
  `boot-a10-2core-0170.img`, `a10_probe96.zip` (0168) and
  `a10_probe97.zip` (0170).  All use the full-RAM ADT with CPU order
  `0x100,0x0` and `cpus=2`.  Boot/ZIP checks were fixed to read the
  embedded ADT and the actual ZIP path; both previously gave false
  verdicts.
- Hardware order remains: pull the probe95 log, flash probe96 (0168,
  2 cores), verify kmem/launchd/GUI, then probe97 with
  `a10touch_bus=2`, then auto and HSI2C-only.  Four cores stay deferred
  until two cores are stable; three cores remain forbidden.


## Status 2026-12-09: probe100 silent hang, 0173 safe SMP markers

- probe100 (0161 kernel, 2 cores, `nointr_consio=1`, `sweetmali=1`,
  sha256 `3F24A6E69155AC319C3CED88DCF817D9E3A1B82FB1157E61A4C06A6369456F53`)
  stops after the second `SWEET STEP: ps: locked`.  The 202-line ring log has
  no `panic(cpu`, no `Console I/O`, no `SWEET MALI`.  probe101
  (`sweetmali=0`, sha256
  `B7914AB5D2839AD47E150EC2F69D879DEA369C3684196FE29D2DD44D1927FB23`) is
  built and remains the unflashed control.
- The 0161 markers run inside `processor_startup()`, and the first marker
  after `splsched()` (`ps: pset-locked`) calls
  `sweet_emmc_log_flush_now()`, which takes the sleepable
  `sweet_emmc_lock`.  If the log thread owns that mutex and was preempted on
  cpu0, the boot thread can never make progress because preemption is
  disabled, so the owner cannot run again.  `printf()` also only reaches the
  persistent ring through the console drain, which is skipped at that
  preemption level; the `ps: pset-locked` text therefore was never written
  to the ring used by the eMMC flush.
- A panic in that window was equally invisible: the bootstrap console is
  disabled after `serial_init()`, the video console is muted by
  `sweetfb_noconsole=1`, and `DebuggerXCallEnter()` waited for a `SIGPdebug`
  ack from cpu1.  `ml_processor_register()` had already registered cpu1, but
  it had not reached `cpu_machine_init()`, so it could not acknowledge.
- 0173 (`xnu/patches/0173-a10-smp-safe-markers.patch`) is one batch:
  1. `sweet_emmc_step()` appends `SWEET STEP` directly to the lock-free
     console ring, draws the same tag in the bottom two framebuffer rows
     (`sweet_early_status()`), and only then attempts a flush.
  2. `sweet_emmc_log_flush_now()` uses `lck_mtx_try_lock()` whenever
     interrupts, preemption or IRQ context forbid sleeping; a contended
     flush is skipped and the next safe marker writes the accumulated ring.
  3. `sweet_early_panic()` ignores `early_disabled`, draws the panic on the
     panel, and mirrors it into the persistent ring before any debugger work.
  4. `panic_trap_to_debugger()` calls `sweet_emmc_log_sync()` immediately
     after that first copy, so the panic reaches the eMMC even if stopping
     the other cores hangs.
  5. `DebuggerXCallEnter()` skips CPUs that do not have `StartedState` set.
- New processor markers: `ps: pre-spl`, `ps: spl`, `ps: pre-pset`,
  `ps: pset-locked`, `ps: state-ok`, `ps: pset-unlocked`, `ps: wait-start`,
  `ps: bad-state`, `ps: cpu-started`.
- Offline: 0173 applies cleanly to the 0172 tree; the applied result is
  byte-identical to the edited build tree (CRLF-normalised locally).
  probe102 uses the probe100 cmdline, the same full-RAM ADT
  (`0x82000000 + 0x66F00000`) and only the new kernel.
- Next: push 0173, download the CI `xnu-kernel-only` artifact, build
  probe102 with `build_probe_smp.ps1 -Version 102 -Cpus 2`, verify
  SHA256/ADT/cmdline, then request explicit flash confirmation.  If the
  phone panics, photograph the bottom `SMP:` line and the top
  `SWEET EARLY PANIC:` text before rebooting.


## Status 2026-12-09: probe102 flashed to `boot`; hardware result pending

- CI `xnu` run **48301986642** on `main` commit `11eedef` (on top of
  `0aba5e6`) is green: `Build`, `Scan built kernel for ARMv8.1 LSE
  instructions`, `Verify A10 port patches applied`, `A10 port markers OK`,
  and artifact upload.  The earlier run `48170069518` for `0aba5e6` failed
  only because `sweet_emmc.c` did not see `get_preemption_level()`; `11eedef`
  adds an `extern int get_preemption_level(void);` matching `sweet_ufs.c`
  (definition in `osfmk/arm/locks_arm.c`).  `xnu-kernel-only` was downloaded.
- Kernel `kernel.development.sweet`, size 16,759,792 bytes, sha256
  `0710461767adfae1f84cc4064b587a43b33c97926cabc3a64ec133a011e27c34`
  (matches the artifact `SHA256SUMS`).  CI scanned 2,318,506 instruction
  words in 4 Mach-O executable sections; no ARMv8.1 LSE.  CI verifies no LSE
  (ldadd/cas/swp); ARMv8.0 has no LSE.  No separate 16 KiB-granule test
  was run here; the A10 patch set uses 4 KiB pages.
- probe102 `dist/boot-a10-probe102.img`, size 16,889,856 bytes, sha256
  `A7886465AD2DAE56954E03E2FB07F9F8E020F6955879A0821DE7EB92B84369A9`.
  TWRP `a10_probe102.zip`, sha256
  `9DAB3A665F565E66C2A87C62EBA7DAD252E6045857FADDBC2B7C7658220C1738`;
  inner `a10/images/boot.img` is byte-identical to the probe102 image.
  Scratch `dist/payload-a10.bin`, sha256
  `98DD938083DAC804931343EDE94B150377532B07DA87DC7374FF0DF0329A63F2`.
- Built:
  `tools/build_probe_smp.ps1 -Version 102 -Cpus 2 -Kernel
  work/kernel-0173/kernel.development.sweet -Adt work/probe100-embedded.adt
  -ExtraArgs 'sweet_mem4g=1 nointr_consio=1 a10audio=1 a10audio_diag=1
  a10prof=15 a10prof_at=150 wqchk=0 sweetmali=1'`
  `work/probe100-embedded.adt` was extracted from probe100 and is
  byte-identical to `work/a10-fullram-4cpu.adt`.
- **Only the kernel input changed vs probe100.**  probe100/probe102
  cmdline match **byte-for-byte** (printed payload line; ordered token diff
  empty); embedded ADT match **byte-for-byte**.  Cmdline includes
  `cpus=2`, `sweet_mem4g=1`, `nointr_consio=1`, `sweetmali=1`,
  `a10audio=1`, `a10audio_diag=1`, `a10prof=15`, `a10prof_at=150`,
  `wqchk=0`, `sweetfb_noconsole=1`, fullscreen 1125x2436 fit, sweetlog,
  `emmcw=1`, `emmcroot=userdata`, `rootrw=0`; no `sweetmali=0`.
- Offline checks passed: `check_adt`, `check_payload`, `check_bootimg`,
  `check_zip`, source self-check, shim self-check, payload-info check, ZIP
  byte comparison, kernel SHA256, image SHA256.  Physical memory
  `0x82000000 + 0x66F00000` (1647 MiB), end `0xE8F00000`.  CPU order for
  `cpus=2`: `0x100,0x0`; `cpus=4` reserved: `0x100,0x0,0x1,0x101`.
  Boot core MPIDR `0x100`.  `0x1` + `0x101` added only for `cpus=4`.
  No other partitions.  `LastSystemVersion=20H392` (no DataMigration);
  no `userdata` rewrite; probe101 `sweetmali=0` remains unflashed control.
- **Flash 2026-12-09:** explicit user confirmation was given.  Write
  **only `boot`** (`mmcblk0p15`); no other partition was touched.  The
  offline-verified image was pushed to `/tmp`, its sha256 matched, `dd`
  copied exactly **16,889,856 bytes**, `sync` ran, readback of the first
  16,889,856 bytes of `boot` had sha256
  `a7886465ad2dae56954e03e2fb07f9f8e020f6955879a0821de7eb92b84369a9`
  (same image as `A7886465AD2DAE56954E03E2FB07F9F8E020F6955879A0821DE7EB92B84369A9`),
  the `/tmp` copy was removed, and `adb reboot` was issued once.
- **Probe100** previously flashed sha256
  `3F24A6E69155AC319C3CED88DCF817D9E3A1B82FB1157E61A4C06A6369456F53`;
  **probe102** previously flashed sha256
  `A7886465AD2DAE56954E03E2FB07F9F8E020F6955879A0821DE7EB92B84369A9`;
  **probe103** last flashed sha256
  `83694DD0E2A0B4224F67C816F017D7C100CCFFE846193FFD5BA8E600CA4309B1`;
  **probe101** sha256
  `B7914AB5D2839AD47E150EC2F69D879DEA369C3684196FE29D2DD44D1927FB23`
  (`sweetmali=0`) remains unflashed.  `userdata`, GPT, recovery,
  bootloader, modem, persist, stock backups, other partitions, and
  `LastSystemVersion=20H392` are unchanged by this flash.  No `userdata`
  rewrite.  No DataMigration.
- **Hardware result:** no Kernel Panic; black screen with backlight;
  no Apple logo/interface; user reports no `SWEET EARLY PANIC`.  Details
  and framebuffer/crash evidence in `### probe102 hardware result + probe103
  diagnostic`.  Full RAM, stable 2-core operation, GPU acceleration, touch
  and power menu remain unconfirmed.  SMP bringup diagnostic
  `SMP: ps: pset-locked` / `SMP: ps: state-ok` no longer applies as blank:
  probe102 passed those stages; see pulled sweet log.


### probe102 hardware result + probe103 diagnostic

- **probe102 hardware result:** phone does not enter Kernel Panic; it shows a
  black screen with backlight instead of Apple logo/interface.  No
  `SWEET EARLY PANIC` was shown.  Phone was returned to TWRP; sweet log pulled
  read-only from `mmcblk0p32` to
  `dist/logs/probe102/a10-sweetlog.txt`.  Log header `version=1`,
  `ring=4194304`, `total=285679`, `seq=1149`; decoded body `285,679` bytes.
- No `SWEET EARLY PANIC`, no `CRASH backboardd`, no `CRASH SpringBoard`, no
  kernel panic lines.  `DumpPanic` runs but exits `status 256`; that does not
  create a panic.  `SMP backboardd`, `SMP SpringBoard`, `SWEET SURF`, and
  `SWEET FB` are present.  SpringBoard main thread is idle in
  `UIApplication _run`; backboardd is active/idle dispatch, no renderer fatal.
- `AppleCLCD` physical `720x1560`, presented `1125x2436`, `sweetfb_fit=1`.
  `SWEET SURF backboardd create id ... 1125x2436 fmt 0x42475241
  bpr 4608`, fullscreen `a 0,0 1125x2436 b 0,0 1125x2436`.
  `SWEET FB` `fit copy 1125x2436 at 0,0 720x1560`.
  But source frames are empty: `nz 0/56028`, `sum 0`, `max 00000000`,
  `p0=pm=pe=00000000`, `fit copy px 00000000 -> 00000000`.  Framebuffer
  output path runs; blank output means blank input surfaces at the captured
  frames.  `fit rejects=0`; `fit copies` increase.
- `backboardd display on/off`, `A10 BATTERY backlight on/off`, later
  `display on` + `backlight on`.  No backlight-off persistence in the log;
  user reports black screen **with backlight**.
- Separate `CRASH PosterBoard sig 5`, symbolicated:
  `-[PBFPosterExtensionDataStore _stateLock_setupSwitcherConfigurationForFirstTime]+0x7f8`
  <- `_stateLock_updateExtensions...` <- `executeUpdate...` <-
  `prewarmWithCompletion` <- `PBFPosterExtensionDataStoreXPCServiceGlue
  server:prewarmWithCompletion` <- `PRSServer prewarmWithCompletion`;
  `far=0x223fc7a40`; reason `ns 2 code 0x5`.  PosterBoard/wallpaper crash
  is a real finding but **not proven** black-screen root cause; wallpaper is
  deferred.  `DumpPanic`, `PosterBoard`, `AppleM2ScalerCSCDriver` observations
  must not be conflated.
- `AppleM2ScalerCSCDriver` is not found repeatedly; `AGXAccelerator` not
  found; `IOAcceleratorES` match exists but carries no `MetalPluginName` /
  `MetalPluginClassName`.  `sweetmali=1` publishes `SweetMali`, not an iOS
  Metal plugin.  Absence of `AppleM2ScalerCSCDriver` is **not yet proven**
  root cause.  Known-good probe40 comparison is inconclusive because its
  kernel, RAM window, CPU count and cmdline differ, and its ring has
  truncation/NUL/interleave artifacts.
- **Probe103:** `dist/boot-a10-probe103.img`, size `16,889,856`, sha256
  `83694DD0E2A0B4224F67C816F017D7C100CCFFE846193FFD5BA8E600CA4309B1`.
  `a10_probe103.zip`, sha256
  `689C3E1E1ED9EDD505AACE65D9B3B689F51CE62C2ED7CA190D794EEB568CF283`;
  inner boot image byte-identical.  Same CI `48301986642` kernel sha256
  `0710461767adfae1f84cc4064b587a43b33c97926cabc3a64ec133a011e27c34`;
  no new kernel changes.  `sweetfb_test=1` appended; ordered diff vs
  probe102 has no removals and only `sweetfb_test=1` added.  ADT byte-for-byte
  match; `0x82000000 + 0x66F00000`; `cpus=2`; CPU `0x100,0x0`; `sweetmali=1`.
  `check_adt` (input ADT), `check_payload`, `check_bootimg`, `check_zip`,
  source/shim self-check, SHA256, ZIP match passed.  Probe103 renders one
  white fullscreen test pattern and ignores userspace frames; no `sweetfb_bar`.
  Prediction: visible **white screen** means panel + backlight + kernel copy
  work and probe102 black means blank source; still-black screen points to
  panel/backlight/final-copy, not proven which.
- **Flash 2026-12-09:** explicit user confirmation.  Source + pushed SHA256
  `83694dd0e2a0b4224f67c816f017d7c100ccffe846193ffd5ba8e600ca4309b1`
  (= `83694DD0E2A0B4224F67C816F017D7C100CCFFE846193FFD5BA8E600CA4309B1`); `dd` exactly `16,889,856` bytes; `sync`; readback SHA256
  match; `/tmp` removed; `adb reboot`.  Flash only `boot` (`mmcblk0p15`);
  no `userdata`, no other partitions, no `LastSystemVersion` change, no
  DataMigration.
- **Hardware result probe103: screen is WHITE.**  User confirms the
  fullscreen white test pattern.  Therefore panel + backlight + kernel
  final-copy/fit-copy are working.  **Proven:** probe102's black screen is
  due to blank source rendering, not panel/backlight/final-copy.  **Not
  proven:** PosterBoard crash, `AppleM2ScalerCSCDriver`, `AppleM2Scaler`,
  `AGXAccelerator`, Metal renderer, or any other rendering service as root
  cause.  No probe103 sweet log was pulled; ADB state was not checked after
  reboot, but the screen result is known.  Next is renderer selection and
  blank source production in backboardd/CoreAnimation, not display output.
  Returning to probe102 requires separate explicit confirmation.


## 2026-12-09: probe113 verified offline - SweetMali CPU cache coherency

- **Root cause candidate (not hardware-verified):** SweetMali runs Mali
  `COHERENCY_NONE`. `JS_CONFIG_VAL` already sets GPU `START_FLUSH_CLEAN_INV` +
  `END_FLUSH_CLEAN_INV`, but no CPU cache maintenance existed on
  submit or completion. Reference `xnu_kernel_mediatek_common` MappleGPU uses
  `kMappleCacheFlush` (`dc civac`) before GPU reads and invalidates outputs
  after GPU writes; its docs require cache maintenance around every chain.
- Patch `xnu/patches/0175-a10-mali-cpu-cache-coherency.patch`: extern
  `FlushPoC_Dcache()`; call it (clean + invalidate all D-cache) before trigger
  and after successful completion in `gpu_run`. Applies after `0174`, which
  stays on temporary branch but is not enabled in probe113. No sweetgl change;
  `PAN_MESA_DEBUG=nofp16`. Patch `git apply --check` passed.
- `PAN_DBG_LINEAR` test built (`48364078327`, variant `A2F97A...`); no
  hardware result. `A2F97A...` was written + read back in place of `29BCFF...`;
  verified `10AD...` restore not done because TWRP/ADB unavailable. User:
  nothing changed; no more diagnostic reboots; requested verified final output.
- Kernel CI `48372256970`; sweetgl CI `48372282719`; branch
  `diag/surface-dump-probe112`. Kernel sha256 `9f33f8a5...`; reproducible
  original padded sweetgl sha256 `29BCFF...`. CI checks: `Build`, ARMv8.1 LSE
  scan, `Verify A10 port patches applied`, `Check the library`, artifact upload.
- probe112 hardware diagnostic (log `dist/logs/probe112/a10-sweetlog.txt`):
  source surface itself is scrambled; `SWEET FB` stats identical across frames
  and probes; `SFD` 64x96 + raw32 maps show no recognizable UI; frames 2-4
  identical; vertical + horizontal stripes; not panel/fit-copy. Device not
  restored; userdata region currently `A2F97A...`, not verified `10AD...`.
  Device is not in TWRP; no reboot performed by this work.
- probe113 `dist/boot-a10-probe113.img`, size 16,889,856, sha256
  `34231FB96AF464C15256D40E7D154DB69BC96CD9658E0FAD628ADDDB1709DC9D`;
  `dist/a10_probe113.zip`, size 6,119,947, sha256
  `4F6FA75F989E031E512D892A20A355CA6DFC3DF12E558D976DC61AC82689958B`.
- Original padded sweetgl `work/sweetgl-orig-0175-artifact/sweetgl.dylib`,
  67,108,864 bytes, sha256 `29BCFF1A03F97799D16EE026F716D92AFCDCCA1033CBE4CEE213453CEFDAD371`.
- Offline checks passed: `check_adt`, `check_payload`, `check_bootimg`,
  `check_zip`, inner `a10/images/boot.img` byte-identical, SHA256, sizes,
  full-RAM `0x82000000 + 0x66F00000`, `cpus=2` `0x100,0x0`, 1125x2436@3,
  `sweetmali=1`, `CA_ENABLE_OGL=1`, `sweetfb_noconsole=1`, `sweetfb_fit=1`,
  `LastSystemVersion=20H392`; nothing flashed/merged. Runtime rendering not
  confirmed; touch/GPU stable 2+4 core/full-RAM/power menu remain unproven.


## 2026-12-10: probe114 built offline - real 0175/0176 applied, per-BO dc civac

- **Critical CI finding:** xnu runs `48392758930` (head `59ea123`) and
  `48372256970` (head `e03cac6`) **silently skipped both patches**:
  `Skipping patch ... 0175 ... patch failed:
  iokit/Kernel/arm/SweetMali.cpp:642` and `0176 ... :52`. Their context
  predated 0172 (`!(mmu & 1)` vs `!mmu`, `gpu_run` without `SweetMaliVM`).
  The probe113 kernel `9F33F8...` therefore contains neither cache change.
- Regenerated 0175/0176 against the real post-0174 series base
  (`work/patchgen-0175-0176`): base 44,709 B, intermediate 44,831 B, final
  48,290 B. Sequential `git apply --check` + apply of both patches on the
  actual base produces the final source byte-identically (48,290 B, file
  SHA256 `4879B32C...`). Final state has no `FlushPoC_Dcache()` call;
  `mali_flush_bos()` calls `FlushPoC_DcacheRegion(va, size)` and `gpu_run`
  flushes before `JS_COMMAND_NEXT` and after successful completion.
- sweetgl fix `e6b86ab` (duplicate `const uint32_t *h` in `submit_async`);
  sweetgl CI `48408316773` green; padded `work/sweetgl-e6b86ab/sweetgl.dylib`,
  67,108,864, SHA256 `19EB96E0...`, supersedes probe113's `29BCFF...`.
- `b95ecda` regenerated patches + 12 offline tests (current `fVM` ABI, all
  pass) + `xnu.yml` markers (`mali_bos_retain` present,
  `FlushPoC_DcacheRegion(va, (size_t)bo->size)` present, `FlushPoC_Dcache();`
  absent); pushed to `diag/surface-dump-probe112`.
- xnu CI `48410461323` green; log shows both patches **applied** (no
  "Skipping patch"). Kernel `work/ci48410461323/kernel.development.sweet`,
  16,760,160 bytes, SHA256
  `59488DD0C0EC280B5E601B49DF22C7961DC66A09F31C75294EEA8EB74DA65036`.
- probe114 `dist/boot-a10-probe114.img`, 16,887,808, SHA256
  `30348F539145085783093A56575A03F92C50525C16950E4F4CCC9692271042B6`;
  `dist/a10_probe114.zip`, 6,120,470, SHA256
  `1A89DEF09990C326E0507600356557F25F669F4091C6DCE82539E37D6E3F04BF`;
  payload 16,757,776 SHA256 `D798D371...`; Image SHA256 `5077C507...`;
  builder `work/build_probe114.py`, report `work/probe114-final-artifacts.json`.
- Offline checks pass: `check_adt`, `check_payload`, `check_bootimg`,
  `check_zip`, inner boot/Image byte compare, embedded ADT byte match,
  602-byte cmdline match, ZIP boot byte match, LSE scan PASS.
- Disassembly proof `work/verify_probe114_kernel.py`: `gpu_run` calls
  `mali_flush_bos` exactly twice (`0xfffffff007a3d61c`, `0xfffffff007a3da0c`);
  `mali_flush_bos` calls `FlushPoC_DcacheRegion` once and the coarse
  `FlushPoC_Dcache` zero times; `gpu_run` never calls the coarse flush.
- **Not hardware-verified.** Nothing flashed, no reboot, no restore. Device
  unavailable; userdata is still `A2F97A...`; verified `10AD...` restore and
  writing padded `19EB96E0...` into `arm64SURamDisk.dmg` first 64 MiB remain
  pending explicit confirmation. probe113 never tested 0175/0176.


## 2026-12-10: probe115 prepared - structureInput BOs + present synchronization

- Patch `xnu/patches/0177-a10-mali-structure-input-present-sync.patch`
  (13,112 B) is incremental after 0176 and touches four files:
  - `iokit/Kernel/arm/SweetMali.cpp`: `SWEET_MALI_MAX_BOS 256u`; submit
    selectors 13/17 keep only `[jc, requirements, bo_handle_count]` scalars
    and read up to 256 `uint64_t` handles from `structureInput` (descriptor
    fallback copies into `IOMallocData`); every unaligned entry is `memcpy`'d
    before range checks; `SweetMaliBO` caches `kernelMap` so `mali_flush_bos()`
    never maps/releases per job; `sweet_mali_wait_idle()` wraps
    `mali_queue_idle()`.
  - `iokit/Kernel/arm/SweetFramebuffer.cpp`: `AppleCLCD::present()` calls
    `sweet_mali_wait_idle()` before the frame log and before reading a
    surface for the fit copy; an idle queue also means the worker's
    completion `dc civac` has made the lines CPU-coherent.
  - `osfmk/arm64/sweet_early.c`: clean+invalidate the drawn marker/status/
    panic rectangles after the last store (`sweet_early_flush_px`,
    `sweet_early_flush`).
  - `osfmk/console/video_console.c`: `vc_blit_rect()` flushes the touched
    rows after the blit, covering the boot-logo/progress path.
- `sweetgl/sweet_drm_pan.c`: both `SUBMIT` and `SUBMIT_ASYNC` now call
  `IOConnectCallMethod(..., 3 scalars, handles, count * 8, ...)`; 256-entry
  stack arrays, no `malloc`; >256 BOs rejected with `-EINVAL`. The old
  `[jc, requirements, count, handles...]` scalar stream hit
  `io_scalar_inband64_t`'s 16-entry limit at 14 BOs (`0xfffffecd`).
- Offline tests: `tests/test_a10_mali_structure_input.py` covers ABI
  round-trips for 32/64 handles, the 256 boundary, short/unaligned
  structureInput, the descriptor fallback, the cached kernel map, present
  wait ordering and early flushes. The 0176 submit tests were updated to the
  new ABI. `python -m unittest discover -v -s tests` -> 34 tests, OK.
- Sequential verification in `work/verify-0177/tree` from the real post-0174
  base (buildtree `SweetMali.cpp`, 44,709 B): 0175 -> 0176 -> 0177 apply
  cleanly; normalized content matches the 0177 final tree byte-for-byte
  (SweetMali 51,332 B, SweetFramebuffer 34,673 B, sweet_early 7,566 B,
  video_console 90,865 B).
- `xnu.yml` markers: `SWEET_MALI_MAX_BOS 256u`, `mali_submit_handles`, cached
  `kernelMap`, `sweet_mali_wait_idle`, the present call, early framebuffer
  flush and progress blit flush.
- Next: commit/push `diag/surface-dump-probe112`, dispatch xnu CI, confirm
  0177 appears as applied (no `Skipping patch`), build probe115, then ask for
  explicit confirmation before flashing `boot` and writing the ramdisk
  region.


## 2026-12-10: probe115 built offline - CI 0177 applied, new BO ABI

- Commit `0f1647a` pushed to `diag/surface-dump-probe112`; xnu CI
  `48562791767` **green**. The build log shows `Applying patch ...
  0177-a10-mali-structure-input-present-sync.patch` and no skip for
  0175/0176/0177; "Verify A10 port patches applied" is green with
  `ok 0177 structureInput BO array`, `0177 structureInput parser`,
  `0177 cached kernel map`, `0177 queue wait wrapper`, `0177 present waits
  for GPU`, `0177 early framebuffer flush`, `0177 progress blit flush`
  and `A10 port markers OK`.
- Kernel `work/ci48562791767/kernel.development.sweet`, 16,760,248 bytes,
  SHA256 `30770FCA493946A3144A743EC39462D27643A5173CF35160104BC25AD9C184F9`.
- sweetgl CI `48563053132` **green**. Artifact `work/sweetgl-0f1647a/`:
  padded `sweetgl.dylib` 67,108,864 bytes SHA256
  `2B801BC4E3D820C51ABE4804E14E5B4800111849AE49D74F906027A8433ED9C7`;
  unpadded `sweetgl-unpadded.dylib` 20,433,360 bytes SHA256
  `CD7FF65131D1DC65E2D38D63498672A5F224AE68A20A01059DC80AE9F7D8CB21`.
  The padded file is the unpadded image followed by 46,675,504 zero bytes.
  The new ABI is in the binary: the string
  `sweetgl: submit %u bos exceeds limit %u` is present.
- `work/verify_probe115_kernel.py` adjusted for optimizer inlining:
  `mali_flush_bos`, `sweet_early_flush_px` and `sweet_early_flush` have no
  symbols in this build. Proof from the linked code: `gpu_run` reaches
  `FlushPoC_DcacheRegion` exactly twice and never the coarse
  `FlushPoC_Dcache`; `mali_bos_retain` is `PKv` (not `PKy`);
  `externalMethod` calls it twice and compares against `0x100`;
  `sweet_mali_wait_idle` calls `mali_queue_idle`; `AppleCLCD::present`
  calls `sweet_mali_wait_idle`; `vc_blit_rect` and `sweet_early_mark`,
  `sweet_early_status`, `sweet_early_panic` all reach
  `FlushPoC_DcacheRegion`. `PASS: probe115 kernel contains the 0177
  changes`.
- probe115 built with `work/build_probe115.py` (template probe114, old
  `19EB96E0` padded dylib not reused):
  - payload `work/probe115/payload-a10.bin`, 16,757,872 bytes SHA256
    `855C6949B3B19A0C44E012822DC8D6B4256FB8954FE80F46369A34943FF39F27`;
  - Image `work/probe115/Image`, 16,884,880 bytes SHA256
    `ABDC5BDEA5C5EED14115FAC81B1EABE0D1C8A138D738092948656B09E0270BD8`;
  - `dist/boot-a10-probe115.img`, 16,887,808 bytes SHA256
    `4E5554C51A242BB93E4F8BF52CBBE418F81A8FBC1AA2687EB1C8A72975EBF3F1`;
  - `dist/a10_probe115.zip`, 6,121,732 bytes SHA256
    `3D5A8F0D700FAB188CDFA4C0B4785FD2B063524467E6C50173BED34FE8BD10D6`;
  - report `work/probe115-final-artifacts.json`.
- Offline checks pass: `check_adt` (`0x82000000 + 0x66F00000` ->
  `0xE8F00000`; first CPUs `0x100,0x0,0x1,0x101`), `check_payload`,
  `check_bootimg`, `check_zip`, boot/Image/payload SHA256, inner Image
  byte compare, ZIP `a10/images/boot.img` byte-identical to the dist boot,
  `#A10PROBE115` updater script, 602-byte cmdline with `cpus=2`,
  `1125x2436@3`, `sweetfb_fit=1`, `sweet_mem4g=1`, `sweetmali=1`,
  `CA_ENABLE_OGL=1`; LSE scan PASS (0 matches). The `shim image ... outside
  the kernel RAM window` line is the long-standing informational note (the
  shim runs at `0x10008000`, outside the physical kernel RAM window).
- **Not flashed.** Nothing written, no reboot. probe115 needs both the new
  kernel and the new padded dylib: flash `boot-a10-probe115.img` and write
  `work/sweetgl-0f1647a/sweetgl.dylib` into the first 64 MiB of
  `arm64SURamDisk.dmg` (currently the old `19EB96E0` padded dylib) in the
  same TWRP session:
  `python tools/a10_install_sweetgl.py --dylib work/sweetgl-0f1647a/sweetgl.dylib --flash dist/boot-a10-probe115.img`.
  After testing, restore the verified original region
  `work/a10-ramdisk-before-probe109-64m.bin` (SHA256 `10ADA8F9...`) with
  `--restore` in TWRP.

## 2026-12-10: probe115 hardware result; probe116 prepared - per-frame wait + surface flush

### probe115 on device

- Boot `4E5554C5...` (kernel `30770FCA...`) with the padded
  `2B801BC4...` sweetgl dylib in the ramdisk. TWRP serial
  `RZ8MB1G0SCV`.
- Mali: **1268 jobs, 0 faults, 0 failed**; every submit uses the 256-BO
  `structureInput` ABI, no `0xfffffecd`. SpringBoard renders: `prog 69`
  draws 465x465 icons at `(69,213)` and `(591,213)`.
- Presentation collapses while the worker keeps running: `SWEET FB`
  windows show 0 or single-digit presents (probe114: ~3/s), then long
  `0 swaps / 0 presents` stretches. `present()` ran
  `sweet_mali_wait_idle()`, which snapshots `g_q_submitted` on the vsync
  timer and waits for every frame submitted by then, not just the frame
  being copied.
- Geometry: the user photo shows the comb and diagonal row shift again.
  The first eight surface stats are identical to probe114
  (`nz 56028/56028 sum 15941476 max d0bfcf77 clock 6d6d4b4e`), so the
  early-frame content is not a new 0177 regression. probe114's 8th stat
  turns white (`sum 919944 max ffe7e7e7`); probe115 stays on the old
  frame because the copy stalls. `prog 69` before/after samples are flat
  colours, so the comb is already in the GPU-rendered surface/cache, not
  added by the fit loop.
- 0177's fit branch did not check `elementWidth/Height` (the non-fit
  branch does), so a tiled surface would be read as linear.
  `mali_flush_bos()` flushes every BO with a buffer VA or cached
  `kernelMap`, but the logs did not prove that the render target
  (surface 2/3) appears in each job's handle list.

### 0178 / probe116

- `xnu/patches/0178-a10-mali-present-seq-fit-flush.patch` (10,808 B),
  incremental after 0177, only `SweetFramebuffer.cpp` and
  `SweetMali.cpp`:
  - `swap()` records `fPendingSeq = sweet_mali_seq()`; the vsync timer
    copies it to `fPresentSeq`; `present()` calls
    `sweet_mali_wait_seq(seq)` and keeps `sweet_mali_wait_idle()` only as
    the queue-off fallback (the old CI marker still sees the text).
  - `present()` flushes the presented surface itself
    (`FlushPoC_DcacheRegion(sbase, slen)`) before sampling/dump/fit copy
    and logs before/after pixels.
  - logs `geom` (bytesPerRow, bytesPerElement, elementWidth/Height,
    planes, cache mode); the fit branch now rejects tiled surfaces and
    its reject line prints `elem %ux%u`; dumps the panel once
    (`0xEC000000`: 64x96 luminance map + four raw 40-pixel rows).
  - `mali_flush_bos()` counts surface BOs, logs the first 8
    `flush surface bo id ...` and `flush job N bos, S surface` lines, and
    the 2 s queue summary adds `surface bos` / `flush calls`.
- Host tests `tests/test_a10_fitcopy_geometry.py` (12 tests) port the
  exact fixed-point loop: linear bpr 4608 keeps vertical lines on one
  column for every row and rectangle edges straight; reading the same
  buffer with bpr 4500 shears; 16x16 tile-major read as linear loses the
  line on most rows and drifts >8 px. Full suite: 46 pass.
- Visual comparison `work/probe116-fitcopy-sim.png` (four 720x1560
  panels): linear 4608 correct, 4500 diagonal shear, tiled comb, detiled
  correct.
- Patch applies cleanly to the post-0177 tree; the applied tree matches
  `work/patchgen-0178/final` byte-for-byte.
- CI markers added; `sweet_mali_wait_idle();` fallback keeps the 0177
  marker green.
- Commit `353939c` pushed to `diag/surface-dump-probe112`; xnu CI
  `48575901246` dispatched 2026-12-10T15:05:43Z and finished **success**
  in 6m3s. Log shows `Applying patch .../0178-...` (the only skipped
  patches are the long-standing upstream ones), all five 0178 markers
  `ok`, and `A10 port markers OK`.
- Kernel `23B696B5C71EAEC6F1077BA65693A489DE1C5BC5005E9B3C980C20EEEB6C1618`
  (16,760,752 B). `work/verify_probe116_kernel.py` passes every check:
  swap captures `sweet_mali_seq`, present calls `sweet_mali_wait_seq`
  with the idle fallback, present flushes the surface, both
  `mali_flush_bos` call sites retain per-BO `FlushPoC_DcacheRegion`
  (now out of line, one region call in the callee), 0177 ABI intact.
  LSE scan: 0 matches.
- Built `dist/boot-a10-probe116.img`
  `20CB7F702281E350E8E9C266486C370630F3564C09A0DC2ED18BC02F992EF324`
  (16,887,808 B) and `dist/a10_probe116.zip`
  `EDDEECF693751809D4B5F30D0E8F6E811E4924E8CD9EE8B41061E0CE31D0B6A2`
  (6,123,324 B). Payload `6CE6300E...`; ADT check: dram
  `0x82000000+0x66F00000`, `cpus=2 -> 0x100+0x0`; boot inner-image
  compare OK; ZIP marker `#A10PROBE116`.
- **Flashed 2026-12-10** with explicit user confirmation: only
  `/dev/block/by-name/boot` (`mmcblk0p15`) was written. Device readback
  of the first 16,887,808 bytes matched
  `20CB7F702281E350E8E9C266486C370630F3564C09A0DC2ED18BC02F992EF324`;
  the previous probe115 image was confirmed on the partition first
  (`4E5554C5...`). The installed padded sweetgl dylib `2B801BC4...` was
  left untouched. Device rebooted to iOS; runtime result not observed
  yet. After testing restore the ramdisk region to `10ADA8F9...`.

## 2026-12-10: patch 0179 / probe117 - panel output flush + persistent BO maps

- Source `work/patchgen-0179/final`, corrected `SweetFramebuffer.cpp` and
  `SweetMali.cpp`; generated
  `xnu/patches/0179-a10-panel-flush-bo-map.patch`, incremental after
  0178; only those two iokit sources change.
- `SweetFramebuffer`: at the end of `AppleCLCD::present`, after the fit
  copy, `dsb sy`, then
  `FlushPoC_DcacheRegion((vm_offset_t)fPixels, (size_t)fHeight * fRowBytes)`.
  `sweet_fb_bar` remains optional and does not gate the cache flush.
- `SweetMali`: every BO gets a persistent `kernelMap`
  (`md->map(kIOMapWriteCombineCache)`), not just non-
  `IOBufferMemoryDescriptor`. `mali_flush_bos()` prefers
  `kernelMap->getVirtualAddress()`, falls back to
  `IOBufferMemoryDescriptor::getBytesNoCopy()`, and still does not
  map/release per job. Failed map creation remains fatal.
- Patch applies cleanly after 0178; applied source matches patchgen-0179
  (apart from checkout line-ending conversion). No `ci/patchgen` or
  `sweet_emmc.c`; no other patchgen differences included.
- Tests: `tests/test_a10_patch0179.py` (5 contract tests); full suite
  **51 pass**. `tests/test_a10_mali_structure_input.py` map-cache tests
  still pass. Build helpers `work/build_probe117.py` and verifier
  `work/verify_probe117_kernel.py`.
- CI markers added for the panel flush and cached map. CI
  `48601533567`: **success**, `build in 7m47s`. `Applying patch
  .../0179-a10-panel-flush-bo-map.patch`; no `Skipping patch` for 0179;
  all `ok   0179` checks + `A10 port markers OK`; LSE scan PASS. Commit
  `6385385` corrected the regex marker for literal `*`. History:
  `48595829433` kernel + LSE passed but source regex marker failed;
  `48592367929`, `48598162608` runner acquisition; `48591900509`
  cancelled in favor of a sharpened retry. `48595829433` independently
  passed `work/verify_probe117_kernel.py`.
- **Probe117 built.** Kernel
  `4418A4F1228F177FC228F25FE02B7650AC8658F7A6CB30DCB00C8659CA24ED06`
  (16,760,752 B); `dist/boot-a10-probe117.img`
  `D8B46889C8848905CF29D2B2C6CF88A580CD1CCECBD963F7C147DF7D38FBBE5E`
  (16,887,808 B); `dist/a10_probe117.zip`
  `35C9244B0AF8EF2F7FB35A0C057C04EE0BCCF4B862FD900B33EADBE65514222C`
  (6,123,326 B); payload
  `6AD1795432084562C70667D3DF2D628B06ACB56F1D1551D4B4191D9EBBB05FF0`;
  `Image` `ABD37600240DFD1019E876A3F34C48566256D4A5BBC5F8B6C510F903F82E720E`;
  padded `2B801BC4...`. ADT `0x82000000+0x66F00000`; `cpus=2`;
  `sweetfb_fit=1`; `sweetfb_stats=8`; 1125x2436; `sweet_mem4g=1`;
  `sweetmali=1`; `CA_ENABLE_OGL=1`. Boot inner-image compare, payload,
  ZIP, LSE scans and full host suite (51) pass; verifier PASS. Source
  artifacts `work/probe117-final-artifacts.json`.
- **Probe117 flashed 2026-12-10** with explicit user confirmation
  ("Прошивай"). Only `/dev/block/by-name/boot` (`mmcblk0p15`) was
  written. probe116 `20CB7F70...` was confirmed on `boot` first. The
  16,887,808-byte `boot-a10-probe117.img` was copied to
  `/tmp/boot-probe117.img`, written with `dd bs=4096 conv=fsync`, `sync`
  called, and `/tmp/boot-probe117.img` removed. Readback of the first
  16,887,808 bytes matches `D8B46889...`. An initial `adb offline` was
  recovered by restarting the local adb server; no reboot was sent before
  readback match. Device rebooted to iOS. Runtime result not observed.
  No ramdisk (so padded `2B801BC4...` untouched), `D:`, GPT, recovery,
  bootloader, modem, persist, backups or other partition was written.
  After testing restore ramdisk region `10ADA8F9...`.


## 2026-12-10: patch 0180 / probe118 - scalar volatile panel stores

- Source `work/patchgen-0180/final`, updated `SweetFramebuffer.cpp`;
  generated `xnu/patches/0180-a10-panel-volatile-stores.patch`,
  incremental after 0179; only `SweetFramebuffer.cpp` changes.
- Scaled `sweetfb_fit` output uses `volatile uint32_t *dst`;
  `dst[x] = row[sx + (int32_t)(acc >> 16)]`. Non-fit per-row `memcpy`
  into `fPixels` is replaced by scalar `dst[x] = row[x]`, also through
  `volatile uint32_t *dst`. Goal: disable 128-bit NEON vectorization for
  write-combined panel stores.
- Full suite **55 pass**. CI markers added. probe118 builder
  `work/build_probe118.py`; verifier `work/verify_probe118_kernel.py`.
- Patch applies on a clean 0179 tree; applied source matches
  patchgen-0180 (apart from checkout line-ending conversion). Only
  `SweetFramebuffer.cpp`; no `ci/patchgen`, `sweet_emmc.c`, `D:`, GPT,
  recovery, bootloader, modem, persist or backups.
- CI markers added. CI `48615124779`: **success**, `build in 11m33s`.
  `Applying patch .../0180-a10-panel-volatile-stores.patch`; no
  `Skipping patch` for 0180; `ok   0180 volatile panel destinations`,
  `ok   0180 scalar pixel copy`, `ok   0180 no memcpy into panel`,
  `ok   0180 no non-volatile panel dst`, `A10 port markers OK`; LSE scan
  PASS. Earlier `48611978643` hit runner acquisition. Commit `9da0499`.
- `work/verify_probe118_kernel.py`: **PASS probe118 kernel contains the
  0180 changes**; `memcpy` calls in `AppleCLCD::present`: 0; panel
  output cache flush inherited from 0179 intact. Source-level verification
  confirms scaled + non-fit scalar `dst` stores. (Linked disasm vector
  stores in `present`, if any, are stack temporaries; no panel `memcpy`.)
- **Probe118 flashed 2026-12-10** with explicit user confirmation.
  Device in TWRP recovery. Only `/dev/block/by-name/boot`
  (`mmcblk0p15`) was written. probe117 `D8B46889...` was confirmed on
  `boot` first. The 16,887,808-byte `boot-a10-probe118.img` was copied
  to `/tmp/boot-probe118.img`, written with `dd bs=4096 conv=fsync`,
  `sync`, then temp removed. Readback of the first 16,887,808 bytes
  matches `268F3420...`. Device rebooted to iOS; runtime not observed.
  No ramdisk, `D:`, GPT, recovery, bootloader, modem, persist, backups
  or other partition was written. An earlier blocked attempt found no
  ADB/fastboot device; it wrote nothing. Kernel
  `F8DAE679C2BE9427F5FA8B454789E2136F3386BA294383B6566EB0A17380DA04`
  (16,760,752 B); `dist/boot-a10-probe118.img`
  `268F3420D98B483B7AED068A46EB670A834C3CF70C8F014CFA52B318181DECEA`
  (16,887,808 B); `dist/a10_probe118.zip`
  `650C70FAC91FCC754DDFEEFF0155A204AC08C292034F93B26E28D77EDB158383`
  (6,124,267 B); payload
  `758D50DB7E0E0B0C4B05D9DA3A8198C420EA1B4662DF97BBC02059B9C911A47A`;
  `Image` `FCC5F5EE22EBAAFAABAD185AADE72A1963E16E0C0BF63F505C9CCA8DCAF2213F`;
  padded `2B801BC4...`. ADT `0x82000000+0x66F00000`; `cpus=2`;
  `sweetfb_fit=1`; `sweetfb_stats=8`; 1125x2436; `sweet_mem4g=1`;
  `sweetmali=1`; `CA_ENABLE_OGL=1`. Boot inner-image compare, payload,
  ZIP, LSE scans and full host suite (55) pass. Source artifacts
  `work/probe118-final-artifacts.json`. No other partitions were written.
  After testing restore `10AD...`.

## 2026-12-11: Panfrost linear imports, patch 0181 / probe119

### sweetgl: force imported IOSurfaces linear (no tiling, no AFBC)

- `sweetgl/mesa-fixup.py` now patches Mesa Panfrost at both modifier
  selection points: `panfrost_resource_from_handle()` uses
  `DRM_FORMAT_MOD_LINEAR`, and `panfrost_resource_try_setup()` uses
  `chosen_mod = DRM_FORMAT_MOD_LINEAR`. `eagl.c` already passed a linear
  winsys modifier, but Mesa replaced it later; the two overrides cover
  import and render-target paths. Marker-based patches are idempotent.
- `tests/test_sweetgl_linear_modifier.py`; full suite **57 pass**.
  Verified against local Mesa `work/mesa-26.2.4`: both overrides apply
  cleanly (`force IOSurface imports linear`, `force render targets
  linear`). Commit `517ba3c` on `diag/surface-dump-probe112`.
- CI `48630044091` (`macos-15-intel`) stalled in Homebrew `Tools`
  because no bottles were available and then failed `brew link
  python@3.15` (`idle3.15`); runner-acquisition failure on `48647636281`
  retry. Final `macos-15` run `48647636281`: **success** in 3m44s,
  `Tools` / `Sources` / `Cached host tools` / Mesa host tools / `Mesa for
  iOS + sweetgl.dylib` / `Check the library` all green.
- Padded `sweetgl.dylib` (64 MiB) SHA256
  `3F44A1A51B47F98F113A71C62C9B77AD72F123EEB395C74AE1B6FA9F338B7A52`
  (unpadded 20,433,040 B). Installed into the first 64 MiB of
  `arm64SURamDisk.dmg` with `tools/a10_install_sweetgl.py` in TWRP;
  readback matched. No rebuild in the 0181 step.

### patch 0181 / probe119: cacheable flush + write-combined surface

- Source `work/patchgen-0181/final`, files `SweetMali.cpp` and
  `SweetSurface.cpp`; generated
  `xnu/patches/0181-a10-mali-cacheable-flush-iosurface.patch`
  (1,508 B, SHA256
  `082C99A6B8816598AF001E0DAD2F88BFEF3C4772C609427287A1FF53043CDC52`),
  incremental after 0180.
- `mali_flush_bos()` now resolves `IOBufferMemoryDescriptor` and prefers
  `buffer->getBytesNoCopy()` for `FlushPoC_DcacheRegion`; the persistent
  `bo->kernelMap` (`kIOMapWriteCombineCache`) is only the fallback. This
  makes `dc civac` cover the cacheable lines that `AppleCLCD::present()`
  reads. `IOSurfaceRootUserClient::create()` now sets
  `s->mapCache = kIOMapWriteCombineCache` for imported IOSurfaces
  instead of `kIOMapDefaultCache`.
- `tests/test_a10_patch0181.py`; full suite **61 pass**. Patch applies on
  the exact post-0180 CI buildtree (`work/probe119-buildtree/xnu`) and
  the applied files match `patchgen-0181/final` byte-for-byte (LF base).
  Only `SweetMali.cpp` + `SweetSurface.cpp`; no `ci/patchgen`,
  `sweet_emmc.c`, `D:`, GPT, recovery, bootloader, modem, persist or
  backups. Commit `b6685b6`.
- CI `48679965178`: **success**. `Applying patch
  .../0181-a10-mali-cacheable-flush-iosurface.patch`; no `Skipping patch`
  for 0181; `ok   0181 cached buffer pointer preferred`,
  `ok   0181 kernel map is fallback`,
  `ok   0181 flush uses cached pointer`,
  `ok   0181 imported surface write-combined`,
  `ok   0181 no default-cache import`, `A10 port markers OK`; LSE scan
  PASS.
- `work/verify_probe119_kernel.py`: **PASS probe119 kernel contains the
  0181 changes**. Binary checks: `mali_flush_bos` loads method offset
  `0x308` (`getBytesNoCopy`) before `0x138` (`kernelMap->getVirtualAddress`)
  and calls `OSMetaClassBase::safeMetaCast` before the map fallback;
  `IOSurfaceRootUserClient::create` stores `0x400`
  (`kIOMapWriteCombineCache`) to mapCache offset `0x220` and no longer
  stores `wzr`; all 0175-0180 checks still pass (2 `mali_flush_bos`
  calls, no coarse flush, `present` has 0 `memcpy`).
- Probe119 built without rebuilding sweetgl:
  `work/build_probe119.py`, reusing
  `work/sweetgl-linear-48647636281/sweetgl.dylib`
  (`3F44A1A5...`). Kernel
  `8A6BA6173D51DEF6F886E38AA35D6761A36145107FC7281A2502F13F2FA69386`
  (16,760,752 B); payload
  `02C76944C338D53AB8CAEAB562BF31AD1283B3994D31C30B80713AC1F1ED4061`;
  `Image` `1016C74457015BADA7A2987B1FEF84D32FC429CAC00A098E01E51699C7410AE0`;
  `dist/boot-a10-probe119.img`
  `10C7474324B9CD40EDE12BEC7BB4B4BF59C33B088132253459CEAECE654AB3D3`
  (16,887,808 B); `dist/a10_probe119.zip`
  `6599AD5974D17372281DCD14911B794F964C9908458CF7D92FFA06ED14021047`
  (6,124,341 B). ADT `0x82000000+0x66F00000`; `cpus=2`;
  `sweetfb_fit=1`; `sweetfb_stats=8`; 1125x2436; `sweet_mem4g=1`;
  `sweetmali=1`; `CA_ENABLE_OGL=1`. Boot inner-image compare, payload,
  ZIP, LSE scan and artifact report
  `work/probe119-final-artifacts.json` pass.
- **Probe119 flashed 2026-12-11** to `boot` only. Device in TWRP
  recovery; current `boot` was probe118 `268F3420...`. Pushed
  `boot-a10-probe119.img` to `/tmp/boot-probe119.img`, wrote with
  `dd bs=4096 conv=fsync`, `sync`, removed the temp file; readback of
  the first 16,887,808 bytes matches `10C74743...`. Device rebooted to
  iOS; runtime not yet observed. No ramdisk, `D:`, GPT, recovery,
  bootloader, modem, persist, backups or other partition was written.
  Ramdisk still carries `3F44A1A5...`; restore `10AD...` after testing.

## 2026-12-11: probe119 result, Panfrost descriptor diagnostics / probe120

### Probe119 runtime result: corruption unchanged by forced linear imports

- Probe119 log `dist/logs/probe119/a10-sweetlog.txt/a10-sweetlog.txt`
  shows the same SweetSurface output as probe118: 4-pixel groups and a
  diagonal shift that starts at `SFD42` (about 40% of the height).  The
  panel raw rows (`SWEET FB: panel row 60/600/1218/1500`) confirm the
  4-pixel groups in panel memory, e.g. `a0a0a05d` x4 then `d0bfce75`
  x4.  Because the kernel fit copy is a straight pixel gather, the
  CA-written source surface itself is the leading suspect.
- The probe119 dylib (`3F44A1A5...`) already forces
  `DRM_FORMAT_MOD_LINEAR` for imports and render targets, so "just use
  linear" did not change the visible result.  That does not yet prove
  the FBD is linear with row stride 4608; the runtime descriptor values
  were never logged.
- Static audit of Mesa 26.2.4 and the kernel found the intended path
  already correct: `eagl.c` passes pitch 4608 and linear,
  `panfrost_resource_from_handle()` honors `whandle->stride` through
  the explicit layout, linear `init_slice_layout` sets
  `row_stride_B = wsi_row_pitch_B`, and the linear color-attachment
  emitter writes `MALI_BLOCK_FORMAT_LINEAR` with that row/surface
  stride.  A blind stride change is not justified without runtime
  numbers.

### Diagnostic sweetgl build `diag-fbd-20261211`

- Commit `8b5cceb` adds bounded logging on top of the linear patches:
  - `eagl.c`: up to 8 `sweetgl: import surf <id> <w>x<h> plane <p>
    whandle stride <n> off <n> mod <mod> fmt <fmt>` lines with the
    exact winsys handle handed to Mesa;
  - `pan_resource.c`: up to 16 `sweetgl: mesa create ...` lines with
    the requested/chosen modifier; a `sweetgl: mesa import ...` line
    with requested modifier, winsys stride/offset, and the layout Mesa
    computed (`row`, `surf`, `base`) for every imported IOSurface;
  - `pan_desc.c`: up to 32 deduplicated `sweetgl: FBD rt ...` lines
    with extent, format, modifier, slice offset, row stride, surface
    stride and base used for the render-target descriptor;
  - `sweetgl.c`: screen line now ends with `diag-fbd-20261211`, so the
    runtime log proves which dylib actually loaded.
- `tests/test_sweetgl_linear_modifier.py` checks the log strings and
  the build marker.  Full host suite **62 pass**.  Fixup re-run against
  local `work/mesa-26.2.4` is idempotent, all seven patches "already
  applied".
- CI `48772869635` (`macos-15`) **success**.  Padded dylib
  `319524D87698484F8CC50E83FEEA772C6AE38E633171B063777765AA19839B8B`
  (67,108,864 B; unpadded 20,433,984 B), downloaded to
  `work/sweetgl-diag-48772869635/`.  All new log strings and the
  `diag-fbd-20261211` marker were verified present in both the padded
  and unpadded binaries.

### Probe120 boot image (same kernel, `sweetfb_dump=1`)

- `work/build_probe120.py` (copy of build_probe119 with probe120
  names) built the image with the unchanged probe119 kernel
  `8A6BA6173D51DEF6F886E38AA35D6761A36145107FC7281A2502F13F2FA69386`.
  Cmdline `work/probe120-payload-cmdline.txt` is 600 bytes: probe119's
  602-byte line minus `a10touch_debug=1` plus `sweetfb_dump=1`
  (608-byte payload limit).
- Artifacts: `dist/boot-a10-probe120.img`
  `9C7FB0C04653BF9D4AE6F125EB8126140697E2CA93B5FCF388C98A58A7D4A698`
  (16,887,808 B); `dist/a10_probe120.zip`
  `BDDC74DAAEF9B9DB312F813AB20726505D38688CBEC85B0C925D78A1CF4D7A86`;
  report `work/probe120-final-artifacts.json`.  Boot inner-image
  compare, payload/ZIP checks, `check_adt` (`0x82000000+0x66F00000`,
  `cpus=2`), cmdline 600 bytes, and the LSE scan all pass.

## 2026-12-12: probe120 result, fn 0x3d fix and probe121

### Probe120 result

- `dist/logs/probe120/a10-sweetlog.txt`: the comb and the half-screen
  diagonal are already in the first frame, before program 23 exists:
  `stats 2 1125x2436 nz 56028/56028 sum 15941476 max d0bfcf77` and
  `SFD frame 1 surface 2`, panel rows show the 4/5-px runs
  (`a0a0a05d` x4 / `d0bfce75` x4).
- The diagonal is exactly the screen diagonal (slope 1125/2436): the
  comb fills the lower-left triangle of a full-screen quad and the
  upper-right triangle keeps the pre-pass image.
- `fn 0x3d` is QuartzCore's noise filter.  Its template declares only
  `noise_scale`, `sampler2D texture0` and `texcoordN` (no `s0`, no
  `texcoord0_0`); the shim fallback `texture2D(texture0, texcoordN.xy)`
  used the 32x32 noise texture as the base, which is the magnified comb.
  The correct 0x2d noise shader reads its base (`s0`) and takes noise
  from `texture1`.

### Fix (commit 73821f8)

- `sgl_texfns` 0x3d -> `gl_LastFragData[0]`; the existing
  `fbfetch_rewrite` turns that into
  `texture2D(sgl_fb, gl_FragCoord.xy * sgl_fb_scale)` and
  `fbfetch_bind` supplies the destination texture + `1/w,1/h` after a
  flush.
- Added `trace_first_draw`: the first 48 draws with viewport width
  >= 1000 log real mode/count/first/type/ebuffer, client indices,
  cull/front-face, FBO attachment name/size, vertex_position /
  vertex_texcoord0 / vertex_color and texmat0..2.  It should show why
  only one triangle of the noise quad reaches the screen (count, vertex
  data, or driver).
- Binary check of the new unpadded dylib: `gl_LastFragData[0]` x2,
  old fallback 0, `detail %d %s mode` x1, `diag-fbd-20261211` x1.

### Build

- Dispatch 48791211654 (default `macos-15-intel`) was cancelled after
  the Tools step hung in `brew install` for 2 h.  Re-dispatched with
  `-f runner=macos-15` (the label of every earlier green build):
  run **48966112649 success**.
- Padded `work/sweetgl-fix0x3d-48966112649/sweetgl.dylib` 67,108,864 B
  SHA256 `8E996BA92E82BE72141AC06D09E5CE942E29F57F43C108A17BD2508244BE4DB9`;
  unpadded 20,434,240 B
  `F7ADE553972A08F8889008B1067DF4538E003B49E36A76025627542354E824C2`.

### Disk cleanup 2026-12-12

- Freed ~6.9 GB (free 1.06 -> 7.99 GB): old 120-280 MB
  `work/ci*.log` dumps (~2.9 GB), 8 superseded `a10-catalog-*.bin`
  snapshots (~1.0 GB; kept `-before-migration` and `-dev-now`), old
  `sweetgl-*` builds, old probe boot images/zips, superseded `ci4*`
  kernel artifacts/buildtrees, `probe114..119`, `kernel-0173/0174`,
  `ap-extract/vendor.raw`, one duplicate `userdata-first64-current`
  and `dist/archive`.
- Kept: `a10-ramdisk-before-probe109-64m.bin` (`10AD...`),
  `a10-ramdisk-orig-64m.bin`, `boot-stock.img`, probe119/120 images
  and logs, current kernel `work/ci48679965178`, `probe119-buildtree`,
  `dyld-cache-main.bin`.

### Active step

- The new dylib is **not installed yet**: ADB/fastboot lost the device
  during this session (no `adb devices`, TWRP had been up at the
  start).  Boot is still probe120 `9C7FB0C0...`; ramdisk first 64 MiB
  still the old diagnostic dylib `319524D8...`.
- With the phone in TWRP:
  1. `python tools/a10_install_sweetgl.py --dylib
     work/sweetgl-fix0x3d-48966112649/sweetgl.dylib`; readback must
     match `8E996BA9...`.  No boot flash is needed (kernel/boot
     unchanged).
  2. `adb reboot`, observe the screen (comb should be gone; the
     diagonal, if still present, is the missing-triangle bug and the
     detail lines identify it).
  3. TWRP: `python tools/a10_log_pull.py --out dist/logs/probe121`;
     check `texture function 0x3d = gl_LastFragData[0]: installed`,
     `detail ...` lines for programs 3/5/7/9, `fbfetch draw ... prog 9`
     and the `SFD frame`.
  4. Restore the ramdisk:
     `python tools/a10_install_sweetgl.py --restore
     work/a10-ramdisk-before-probe109-64m.bin` (`10AD...`).

## 2026-12-12: probe121 fix confirmed; probe122 black frame traced to fbfetch feedback

### Probe121 (dylib 8E996BA9..., boot probe120 9C7FB0C0...)

- `dist/logs/probe121/a10-sweetlog.txt` (6134 lines):
  `texture function 0x3d = gl_LastFragData[0]: installed`;
  the comb/stripes are gone, and the user saw the lock screen
  (white clock, green battery, camera icon) before it went black.
- No SpringBoard/backboardd crash.  The `SMP P ...` stack dumps are the
  planned `a10prof` sampler (`sweet_sample.c`, boot-arg
  `a10prof=15 a10prof_at=150`), not a fault.  SpringBoard[27] runs from
  the start; the compositor just stops presenting new frames.
- `SWEET FB` 10 s windows: first frames at ~119 s (4 swaps), lock-screen
  burst at ~183-194 s (`8 swaps, 8 fit copies`), then 0-1 swaps
  per window; user power/touch attempts at ~246-331 s present only
  black.  One `display off/on` pair at ~120/182 s; `backlight off/on`
  at the same points; the backlight stays on afterwards.
- The kernel has no brightness path (iOS cannot dim the LM3632), so the
  panel really is on during the black screen.

### Probe122 (boot E4723CB7..., same kernel/dylib, `sweetfb_stats=200 sweetfb_bar=1`)

- Green 24-px bar painted after every fit copy: the user reports the
  screen goes black but **the green bar remains** - panel, DSI and the
  presentation path are alive; the presented surface itself is black.
- `stats` by frame (`sum`/`max` of the sampled surface):
  - fc 0 `sum 54031 max ff020201` (first present)
  - fc 1-2 `sum ~500000 max ffffffff`
  - fc 3 `sum 250707 max ff727271`
  - fc 4 `sum 81001 max ff090708`
  - fc 5-7 bright `sum 1127736/1115047/1116199 max ffffffff`
    (lock screen)
  - fc 8-20 all `sum 54031 max ff020201` - identical to fc 0,
    an opaque deterministic near-black/noise frame.
- Draw immediately before fc 8 (line 3548):
  `trace fbfetch draw 10 of prog 9: fb 2 texture 4 1125x2436`,
  `vp 0,0 1125x2436`, `scissor 0,0 1125x2436`, `blend 0`,
  `uniforms ... noise_scale=0.0156`; then `swap 12` presents fc 8.
  No other draw follows it.  The fbfetch shader samples the active
  render target (fb texture 4 on unit 15), i.e. a feedback loop; on
  Mali the read returns black, so the full-screen noise pass writes
  opaque near-black over the lock screen.  This matches fc 8+ being
  constant until the next bright frame would be drawn.
- Note: `prog 9` also appears earlier (`fbfetch draw 1..`) when the
  destination is legitimately black, so the early draws looked fine.
- Runtime confirms the 0x3d destination-base fix (`gl_LastFragData[0]`)
  is right; only the fbfetch delivery (sampling the live target) is
  wrong.

### Next

- `fbfetch_bind` must not bind the render target itself: copy the
  framebuffer into a separate texture (`glCopyTexSubImage2D`) before
  the fbfetch draw, bind that copy on unit 15, keep the 0x3d fix.
  Rebuild via `gh workflow run sweetgl.yml --ref
  diag/surface-dump-probe112 -f runner=macos-15`.
- probe122 boot `E4723CB7...` may stay for the retest (the green bar is
  useful); rebuild a clean boot without `sweetfb_bar` afterwards.
- Restore ramdisk `10AD...` after testing.

## 2026-12-12: probe123 - destination copy installed, still black; destination may be black already

### Build and install

- `fbfetch_bind` copies the framebuffer with `glCopyTexSubImage2D`
  (scissor-limited, one texture per destination size, `FBFETCH_COPIES`
  4) and binds the copy on unit 15; commits `7fed68e` + `b48e32a`.
  CI `48970349048` (`macos-15`) success in ~2.5 min; padded dylib
  `D9D67CFC2E81AE45318EE37FEE20AB5B760EC9E1204B7507574451632544F36E`
  (unpadded `3264990B...`), installed into the ramdisk first 64 MiB with
  a matching readback, rebooted on the probe122 boot `E4723CB7...`.

### Result

- The user reports the screen still goes black.  The copy path runs:
  every fbfetch draw logs `copy 4` / `copy 13` with the scissor rect;
  full-screen passes copy `0,0 1125x2436`, small ones `181,261
  763x413`, `837,2136 150x150`, `896,32 192x64`, etc.
- `dist/logs/probe123/a10-sweetlog.txt` (4983 lines): fc 4 `sum 913853`,
  fc 5 `1127815`, fc 6 `1128343`, fc 7 `1101095`, then fc 8-13 all
  `sum 54031 max ff020201` (identical to fc 0).
- A **full-screen** copy did preserve a bright frame earlier: the
  full-screen `prog 9` at line 4056 (copy `0,0 1125x2436`) is followed
  by bright fc 6 (line 4063).  So the copy path itself can work.
- The black frame comes after: full-screen `prog 21` (vcm) at 4096
  (copy full-screen), small passes, full-screen `prog 9` at 4137
  (copy full-screen), then black fc 8 at 4144.  The destination may
  already be black at 4096, not the copy.
- CA's pipeline includes a full-screen black clear: `prog 3` (shader 2
  `gl_FragData[0] = color`, vertex color 0,0,0,1, blend off, mode
  triangles count 6) seen at 3018 drawing into surface 2 while
  sampling it.  Then an offscreen `1125x2436` texture (tex 6, fb 3) is
  cleared and composed, and a composite (`prog 11`, `u0=6 into 5`)
  draws it onto the surface.  If the composite into the surface is
  skipped for the black frame, the vcm/noise filters legitimately read
  black and the result is fc 0's pattern.
- Small fbfetch passes do read real content: at 4077-4081 the
  192x64 `prog 9` pass reads a bright destination (mean `142919ff`)
  and keeps it (`15291aff`).

### Diagnostics added (this build)

- `trace_region` no longer skips regions >250,000 px: it now reads the
  full scissor/viewport and prints mean + max RGB + thumbnail, so the
  full-screen `before`/`after` means decide bright vs black.
- `fbfetch_bind` trace also reads the copy texture back through a
  scratch FBO (`copy` line) next to the destination `before` line.
- fbfetch traces log the real `mode`/`count` instead of `0/0`.
- When a full-screen fbfetch draw finds an almost black destination
  (max RGB < 8), it dumps the last 256 draws (mode/count/prog/fb/tex0;
  `glClear` recorded as count -1, mode 0) to see the clear/composite
  order.

### Next

- Build, install and retest.  If `before` is bright and `copy` black,
  switch the source to `glReadPixels` + `glTexSubImage2D`.  If `before`
  is black, find the missing composite/clear in the draw-ring dump.
- Restore ramdisk `10AD...` after testing.

## 2026-12-12: probe124 - copy faithful, destination itself goes black

### Build and install

- sweetgl `9bb1069` (full-screen fbfetch `before`/`copy` means, 256-entry
  draw ring, `glClear` as count -1); CI `48972643549` (`macos-15`)
  success; padded dylib `2517B9D0...A8C7`, installed into the ramdisk
  first 64 MiB (readback matched), boot probe122 `E4723CB7...`.
- User reports "Чернеет как раньше" (same blackout as before).

### Result (`dist/logs/probe124/a10-sweetlog.txt`, 5200 lines)

- `before` and `copy` are identical in every traced pass (mean and max),
  including the full-screen ones, e.g. line 3653/3654
  `before 181,261 763x413 mean 060606ff max 1f` == `copy`.  The
  `glCopyTexSubImage2D` mirror is faithful; it is not the bug.
- The surface is already black before the full-screen noise pass:
  `before 0,0 1125x2436 mean 000000ff max 00` at 3683, and `copy`
  matches; after the pass `mean 000000ff max 02`.  fc 9 (swap 13)
  presents `sum 54031 max ff020201`, identical to fc 0.
- Full-screen fbfetch timeline: 3415 prog 9 bright (max c4) -> fc 5/6;
  3478 prog 23 vcm black; 3510 prog 9 bright (max ff) -> fc 6; 3553
  prog 23 black; 3583 prog 9 bright (max ff) -> fc 7/8; 3631 prog 23
  black; 3650 prog 23 region `181,261 763x413` makes the region bright
  (`before max 1f` -> `after mean 303030ff max e7`); 3680 prog 9
  full-screen sees black; fc 9 black.
- The bright region is erased between 3655 and 3680.  Candidates in
  that window: tiny offscreen prog 39/27 passes into fb 5 (scissor
  `-1,-1 7x8`), CA `bg`/`solid` L 50x50 at 3668-3670, `fill_round_rect`
  shader 0 blend 46 at 3671, prog 43 icon pass at 3672 (`837,2136
  150x150`), and `fill_color_rect` shader 0 blend 46 at 3679.  No
  `FramebufferTexture2D`/`TexSubImage2D`/swap occurs in the window.
- VCM passes over an all-black destination are no-ops (3478/3553/3631);
  bright frames appear only when the region content exists before the
  vcm (3650).  So the bug is whatever removes the composed content
  between the vcm and the noise pass, not the vcm or the copy.
- The 4-dump limit was exhausted at early frames (lines 1317, 1842,
  1956, 2810), so there is no ring dump for the real transition; the
  first dumps had only 4/37 draws when the screen was legitimately
  black.

### probe125 diagnostics (commit d434b9f, CI 48974369080)

- Dark dumps are gated on real content: `bright_draw` records
  `draw_ring_n` when a traced pass has `max RGB >= 0x60`; a full-screen
  pass with `max < 8` then dumps the ring (up to 8 dumps) and prints
  `destination is black ... after bright at draw N, now M`.
- Ring entries now include the scissor enable flag and box, so the
  erasing draw's coverage is visible without extra lines.
- Main-surface color clears (`viewport >= 1000x1000`) are logged with
  fb, clear color, scissor and viewport (400-line cap); the same for
  `DiscardFramebufferEXT` (200-line cap).
- `fill_round_rect`/`fill_color_rect` hook lines now include fb,
  scissor and viewport at call time.
- Next: install the CI dylib, reboot on probe122 boot, pull the log and
  read the dump at the first black full-screen pass after a bright one.
  Restore ramdisk `10AD...` after testing.

## 2026-12-12: probe125 result - program 7 (fn 0x42) erases the composed frame

### Build and install

- probe125 commit `d434b9f`, CI `48974369080` (`macos-15`) success;
  padded dylib `70C2B8FC5C3F7D40430C7F674A9F60A5CB30C178DE9EB28377C167A35C090720`,
  installed into the ramdisk first 64 MiB with a matching readback,
  rebooted on probe122 boot `E4723CB7...`.

### Result (`dist/logs/probe125/a10-sweetlog.txt`, 6141 lines)

- User: "Чернеет как раньше. Кнопка включения на часы не влияет, но
  зеленая полоса начинает мигать. Телефон в TWRP."  The compositor
  still presents the same deterministic black frame; the green bar
  shows the presentation path stays alive.
- The dark-frame dumps now capture the real transition.  Ring dumps:
  lines 1937, 2840, 3453, 3626, 3820, 4733, 4954, 5138, 5681.
- Bright fc8: `SWEET FB: stats 2 ... sum 1118526 max ffffffff` (line
  3606).  The next full-screen noise pass (line 3814, draw 183) reads
  `before 0,0 1125x2436 mean 000000ff max 00`; fc9 and all later frames
  present `sum 54031 max ff020201`, identical to fc0.
- The clock reaches fb1 in the black frame: draw 160 (`prog 23`, region
  `181,261 763x413`) turns the region from `mean 060606ff max 1f` into
  `mean 303030ff max e7` (lines 3788-3790).  Nothing else writes that
  region before the noise pass.
- The only full-surface draw into fb1 between the clock and the noise
  pass is **draw 182, program 7**: `mode 0x4 count 6 prog 7 fb 1
  tex0 0 scissor 0 837,2136 150x150` (ring lines 4004, 4917, 5138,
  5681).  Scissor test is off, so the whole 1125x2436 target is
  written.  Draw 183 (`prog 9`, fbfetch noise) then reads black.
- fc8's tail has the same camera-button/status sequence but **without**
  program 7: draws 129-135 are `prog 39,41,43,45,47,5,9`; fc9's tail
  is `prog 39,41,43,45,47,5,7,9` (draws 176-183).  Every later frame
  repeats the extra program-7 draw.
- `program 7 = shaders 1 6`; fragment function `0x42`, which was
  `MISSING` in probe106 and is one of our `s0` approximations
  (`sgl_texfns`).  At the erasing draw it samples unit 0 with texture 0
  unbound, blend off.  `s0` on an unbound texture is opaque black.
- Color clears are all `0,0,0,0` and scissored; the
  `fill_round_rect`/`fill_color_rect` hooks are only the 150x150
  `837,2136` region.  The full-surface clear `fb 13` happens only after
  the black transition.  So program 7 is the eraser, not a clear.

### Why the extra draw appears

- `0x42` is CA's "function without an OpenGL ES shader" path.  The
  hakios reference port (`ref/hakios/userland/src/eagl.c:1756-1770`)
  documents the same case: CA draws the lock-screen wallpaper/clock
  with no usable program; where a whole-surface draw has no texture,
  they leave it drawing nothing because using the vertex color alone
  paints the screen white.  Our `s0` fallback instead writes opaque
  black, so the same no-op draw erases the clock.
- The draw starts appearing when CA begins redrawing the wallpaper
  layer without a texture (after fc8).  It is not a clear and not the
  fbfetch path.

### probe126 plan

- Skip program-7 draws whose sampler unit 0 has no texture
  (`unit_held[0] == 0`) and log the skipped draw with state and vertex
  data (first few only).  This is the "draw nothing" behavior the
  hakios port uses for the no-texture case and leaves textured draws
  and the frame-start chain otherwise intact.
- Keep the probe125 dumps enabled for the first skipped draw so the
  log proves the clock was present before the skip and survives after.
- Build with `gh workflow run sweetgl.yml --ref
  diag/surface-dump-probe112 -f runner=macos-15`, install via
  `python tools/a10_install_sweetgl.py --dylib <new>`, verify readback,
  reboot on probe122 boot, pull `dist/logs/probe126`.
- Restore the ramdisk to `10AD...` after testing
  (`--restore work/a10-ramdisk-before-probe109-64m.bin`).

## 2026-12-12: probe126 result - lock screen stays; program-7 skip is the fix

### Build, install, test

- probe126 commit `093f3c6`, CI `48976898712` (`macos-15`) success in
  ~5 min; padded dylib
  `84BC302947FB3D6B446E418BC6477A66BD90CB3DCAED8EA588D6231D5438D404`
  (unpadded `2797A473...`, contains `diag-probe126-20261212` and
  `skip prog 7 untextured draw`), installed into the ramdisk first
  64 MiB with a matching readback, rebooted on probe122 boot
  `E4723CB7...`.
- User: the lock screen **stays**; the clock updates its time; clock,
  date, battery and camera icons are visible.  The wallpaper itself is
  not drawn (background plain), and swiping toward the home screen
  opened the wallpaper editor instead (very slow).  Phone left in TWRP.

### Log (`dist/logs/probe126/a10-sweetlog.txt`, 8348 lines)

- `diag-probe126-20261212` at line 1112.
- The skip fires where probe125 saw the eraser: line 3784
  `skip prog 7 untextured draw 175 ... fb 1`, state
  `scissor 0 837,2136 150x150`, then `fbfetch draw 9 of prog 9` at
  line 3789 reads `before 0,0 1125x2436 mean 060606ff max ff` (the
  clock is still there; probe125 read `max 00` at the same point).
  After the texture pass the content remains `mean 060606ff`.
- First 12 skips logged: draws 2, 6, 175, 200, 248, 274, 299, 347,
  395, 420, 440, 448; all have `tex0 0` (program 7 is never textured
  in this log), so only these no-texture draws are dropped.
- Frames stay bright: fc7 `sum 1115047 max ffffffff clock ff000000`;
  fc30 `sum 7163380`; fc34+ `sum 38312056 max fffcfbf9 clock
  fff5f6f6`; last line `fc 46`.  No "destination is black" after the
  clock pass turns the final frame black any more (the remaining dumps
  are earlier/legitimate black destinations and do not blacken the
  presented surface).
- Boot args still carry the probe122 diagnostics (`sweetfb_stats=200
  sweetfb_bar=1`), so the green bar remains.

### Ramdisk restored

- The verified original baked sweetgl `10AD...` is a padded Mach-O,
  not the pre-sweetgl IM4P head, so `--restore` (which requires
  `30 84 ... IM4P`) rejects it.  `10AD...` was written back with
  `python tools/a10_install_sweetgl.py --dylib
  work/a10-ramdisk-before-probe109-64m.bin`; readback sha256 matched
  `10ADA8F9742922F36318D514CA1438DCA8D50AF0A323360C415C8130C8A5B401`.
  Boot partition first 16887808 bytes remain probe122 `E4723CB7...`
  (full-partition readback saved as
  `work/boot-probe122-full-20261212.bin`); no other partition written.

### Open

- Lock-screen wallpaper is not drawn; PosterBoard runs (`exec
  PosterBoard[126]`, no crash) and SpringBoard/backboardd stay alive.
  The UI is still very slow (software compositor), so the swipe was
  read as a long press and opened the wallpaper editor.  This is a
  separate content/performance issue from the erased-frame bug fixed
  here.
- A clean boot without `sweetfb_bar`/`sweetfb_stats` has not been
  rebuilt yet; probe122 boot may stay for continued diagnosis.

## 2026-12-12: probe127 - PosterBoard injection loads sweetgl but no GL context

### Build and test

- Boot rebuilt from the same kernel/ADT: `work/probe127-payload-cmdline.txt`
  (599 bytes) drops `sweetfb_bar`, `sweetfb_dump`, key/audio debug and
  `-noprogress`, and adds
  `;PosterBoard:CA_ENABLE_OGL=1,DYLD_INSERT_LIBRARIES=/usr/standalone/update/ramdisk/arm64SURamDisk.dmg`
  to `sweetenv`.  Boot
  `0CAA1C86C9F08032AD8549B253CB676C1B106757EA7BCA5078DE73599E398FA9`
  (verified first 16887808 bytes after flash); probe126 dylib
  `84BC3029...` reinstalled (readback matched).
- User: clock is there, **no wallpaper**, and the swipe still opens the
  wallpaper editor; the green bar is gone.

### Log (`dist/logs/probe127/a10-sweetlog.txt`, 6996 lines)

- `A10 ENV: PosterBoard += CA_ENABLE_OGL=1` and `+= DYLD_INSERT_LIBRARIES=...`
  (line 1944), then `exec PosterBoard[126]` (1946).  The library
  indeed initializes in PosterBoard: `SweetMali open`, `QuartzCore at
  ... emit_filter matches`, all texture functions installed, `EAGL shim
  installed` (1947-1958).
- But PosterBoard never calls `sweetgl_init` from an EAGL context:
  only one `sweetgl: screen ... diag-probe126` line exists (backboardd,
  line 1099), and there is **no `SWEET SURF: PosterBoard`** entry.
  PosterBoard creates no IOSurface and no GL drawable.
- Conclusion: PosterBoard does not render the wallpaper through
  EAGL/CA's GL renderer; the path needs Metal (the kernel publishes
  `SWEET FB: empty IOAcceleratorES`), so `sweetenv` injection alone
  cannot restore the wallpaper.  Further wallpaper work is a
  Metal-over-GL task, not another dylib tweak.
- Performance note: every presentation still costs a
  `fit copy` of ~149-152 ms (`SWEET FB: ... copy avg 149503 us`).
  The nearest-neighbour scaling loop writes the panel memory through
  volatile stores (patch 0180), so the UI is ~6 fps and a slow swipe is
  interpreted as a long press.  This is the next usability lever.

### End state

- Ramdisk first 64 MiB restored to `10ADA8F9...` (readback matched);
  boot partition restored to probe122 `E4723CB7...` (first 16887808
  bytes verified; full readback kept as
  `work/boot-probe122-full-20261212.bin`, byte-identical after the
  probe127 round trip).  Phone in TWRP.  No other partition written.
- `dist/boot-a10-probe127.img` `0CAA1C86...` and
  `dist/a10_probe127.zip` kept for reference.

## 2026-12-12: probe128/129 - panel copy 27/156 ms split; touch backlog drain

### probe128 (patch 0182) result

- `dist/logs/probe128/a10-sweetlog.txt` (526 KB): phase timing split
  the present.  Fast frames `surf ~2340 us, copy 26.9 ms, tail ~944 us`;
  slow frames `surf ~1450-1490 us, copy 155-156 ms, tail ~537 us`.
  Slow stretches follow touch/animation, and both surfaces 2 and 3
  appear in fast and slow phases, so the 156 ms is not a surface-2
  mapping problem.
- Mapping audit: normal IOSurfaces are `IOBufferMemoryDescriptor`
  memory read through `getBytesNoCopy()` (cacheable; the `cache 1792`
  geom value is the IOSurface property).  `fRowStage` is cacheable
  `IOMallocData`.  The only non-cacheable destination is the panel:
  `IOMemoryDescriptor::withPhysicalAddress` + `kIOMapWriteCombineCache`.
- Touch: `A10 TOUCH: event queue overflow (36-52), clearing` appears
  around every swipe; the poll loop cleared the IC queue when more
  than 31 events were queued, so all move events were discarded and
  SpringBoard saw down/up at one point (long press).

### probe129 (patch 0183): write-back panel map, gather/panel split, queue drain

- Source `work/probe129/`; patch
  `xnu/patches/0183-a10-panel-wb-touch-backlog.patch` (two files:
  `SweetFramebuffer.cpp` after 0182, `a10_touch.c` after 0169).
  `sweetfb_wb=1` maps the panel `kIOMapCopybackCache`; the existing
  end-of-present `dc civac` makes it coherent for scanout, and the
  write-combined mapping remains the default/fallback.  Fit copies
  now report gather vs panel time and prefetch source rows 128 px
  ahead; the direct branch counts as panel time.  Touch batch size is
  64 (the IC status field is 6 bits), a deep backlog is drained and
  logged (`A10 TOUCH: backlog %d events, draining`) instead of
  clearing the queue.
- Commit `85ff519` + marker fix `7ea2d0e`; CI `49000332373` green in
  ~7m50s (build, LSE scan, all A10 markers).  The first run
  `48995293236` built and passed every 0183 marker but failed the old
  0182 log-format marker because 0183 extends the same line; marker is
  now `SWEET FB: phase %u`.
- Kernel `5C678186...`, 16,761,200 B.  Boot
  `4214F4EC...`, 16,889,856 B; ZIP `732F669C...`, 6,124,663 B;
  report `work/probe129-final-artifacts.json`.
- Flashed `boot` only (`work/flash_boot_verified.py`), readback
  matched.  Ramdisk first 64 MiB still holds probe126 dylib
  `84BC3029...`; test boot cmdline adds `sweetfb_wb=1` to probe128's.
- Device rebooted on probe129 `4214F4EC...` for the user swipe/UI
  test.  Next: pull the log to `dist/logs/probe129`, compare
  gather/panel and touch backlog lines, then restore ramdisk `10AD...`
  and boot probe122 `E4723CB7...`.

### probe130: cacheable surface maps, gather reuse, icon diagnostics

- Sources committed as `aa81f57` (`xnu: cacheable surface maps and
  gather reuse (probe130)`), patch
  `xnu/patches/0184-a10-cacheable-surfaces-gather.patch` (11,384 B,
  LF).  0184 applies cleanly on the post-0183 base and reproduces the
  staged sources.
- Kernel: buffer-surface user mappings default to
  `kIOMapDefaultCache` (0181's `kIOMapWriteCombineCache` aliased the
  cacheable kernel heap mapping and made gathers slow);
  `sweet_user_wc=1` restores the WC mapping for comparison.  Surface
  unlock with a write now runs `dc civac` over the surface through the
  cacheable kernel alias before the seed bump (`SWEET SURF: unlock
  flush id ...`).  First 6 fitted copies log a one-shot
  `SWEET FB: gather bench ...` read benchmark; nearest-neighbour
  scaling reuses duplicate source rows and the phase line reports
  `reuse <reused>/<total>`; completion cache maintenance skips surface
  BOs for non-fragment jobs (`mali_flush_bos(..., (req & 1) != 0)`).
- sweetgl: program-7 untextured draws are skipped only when the
  scissor is off or covers the whole viewport (keeps CA's 150x150
  icon-mask draws), the sampler's real `GL_TEXTURE_BINDING_2D` is
  queried, every first surface copy is logged (`copy surf ... empty
  %d`), and copied surfaces that sampled empty are re-copied every
  250 ms up to 24 tries (`late content surf ...` / `empty refresh surf
  ...`).  Marker `diag-probe130-20261212`.  Cmdline drops
  `SWEETGL_TRACE` and keeps `sweetfb_wb=1`.
- Tests: `test_a10_patch0184.py`, `test_sweetgl_probe130.py`; full
  suite 84 pass.  CI `49006903046` (sweetgl) and `49006903562` (xnu)
  green on `aa81f57`; all 0184 markers verified (`A10 port markers
  OK`).
- Artifacts: kernel `5F100EB0...`, 16,761,432 B; padded dylib
  `4D1CA3A0...`, 67,108,864 B (unpadded `107FEFCE...`, 20,451,984 B);
  boot `4B7C6838...`, 16,889,856 B; ZIP `75EE003D...`, 6,125,337 B;
  report `work/probe130-final-artifacts.json`.
- Dylib installed into the ramdisk first extent and `boot` flashed
  (readback matched for both); device rebooted on probe130 for the
  icon/performance test.  Ramdisk restore target remains
  `10ADA8F9...` (`--dylib work/a10-ramdisk-before-probe109-64m.bin`),
  rollback boot remains probe122 `E4723CB7...`.
- Next: pull the log to `dist/logs/probe130` from TWRP and compare
  icon `copy surf`/`late content` lines, `gather bench`, `unlock
  flush` and `reuse` against probe129; then restore the ramdisk to
  `10AD...` and boot probe122 `E4723CB7...`.

### probe131: real cache maintenance, unified surface cache, bbox gate

- Sources committed as `dfe5620` (`xnu: real cache maintenance and
  gather experiments (probe131)`), patch
  `xnu/patches/0185-a10-real-cache-maintenance.patch` (15,722 B, LF).
  0185 applies cleanly on the post-0184 base (SHA-256 of the three
  sources matched `work/probe130-stage` before the edits) and
  reproduces the staged sources; generator
  `tools/make_patch_0185.py`.
- Root cause candidate confirmed in source: `FlushPoC_DcacheRegion`
  compiles to `dsb sy; ret` on `APPLE_ARM64_ARCH_FAMILY`, so every
  0181-0184 surface/BO/panel flush was a no-op for the non-coherent
  Mali and panel.  probe131 adds `sweet_flush_dcache()` (real
  `dc civac` loop with leading and trailing `dsb sy`) in
  `SweetMali.cpp` and calls it from all three sources.
- Kernel: IOSurfaces are imported with `kIOMapDefaultCache` (the same
  attribute as their write-back kernel heap alias); `bo_make` maps its
  kernel alias with the BO's import `cache` mode instead of forcing
  write-combined, so no page has two conflicting cache attributes.
  `sweet_gather_map=0/1/2` selects heap / copyback / default for the
  gather source.  `sweet_gather_raw=1` copies the whole source row into
  `fRawStage` with memcpy, then downscales in cache.  Unlock logs
  `nz/nsamp/first` and the unlocking process name; surface create logs
  offset and map cache; the gather bench logs map mode, VA and physical
  address; surface BO flush logging cap raised 8 -> 24.
- sweetgl: program-7 untextured draws are now gated by the
  `vertex_position` bounding box (client-side arrays only; VBO/unknown
  geometry fails open) covering the viewport, not by the scissor.
  `prog7_position_bbox()` honours DrawElements indices; keep/skip lines
  log bbox, scissor and viewport.  Marker `diag-probe131-20261212`.
- Tests: `test_a10_patch0185.py`, `test_sweetgl_probe131.py`; full
  suite 103 pass.  CI dispatched on `dfe5620`: sweetgl
  `49016543959` (macos-15), xnu `49016529200`; 0185 markers added to
  `xnu.yml`.
- Pending: verify CI green, build with
  `work/build_probe131.py` (cmdline
  `work/probe131-payload-cmdline.txt` adds
  `sweet_gather_map=2 sweet_gather_raw=1`, keeps `sweetfb_wb=1`, no
  `SWEETGL_TRACE`), install the dylib, flash `boot` only, test icons
  and speed, pull `dist/logs/probe131`, then restore the ramdisk to
  `10ADA8F9...` (`--dylib work/a10-ramdisk-before-probe109-64m.bin`)
  and boot probe122 `E4723CB7...`.
- CI result: sweetgl `49016543959` green (4m06s); xnu
  `49018452186` green (10m29s, `A10 port markers OK`, 185 marker
  checks).  Two earlier xnu runs only failed the marker step:
  `49016529200` still expected the old `FlushPoC_DcacheRegion` and
  `kIOMapWriteCombineCache` strings (replaced by 0185), and
  `49017500767` failed the 0179 marker because the `*` in
  `fHeight * fRowBytes` must stay escaped for grep BRE.  All marker
  lines were replayed locally with `work/markercheck0185.py` (185/185)
  before the green run.
- Artifacts: kernel `4E0861E9...`, 16,761,856 B; padded dylib
  `B83B23C0...`, 67,108,864 B (unpadded `CEDD8822...`, 20,452,032 B,
  contains `diag-probe131-20261212`); boot `ECF63601...`,
  16,889,856 B; ZIP `A9901786...`, 6,126,149 B; report
  `work/probe131-final-artifacts.json`.
- Dylib installed into the ramdisk first extent (readback
  `B83B23C0...` matched) and `boot` flashed (`ECF63601...`); device
  rebooted on probe131 for the icon/performance test.  Ramdisk
  restore target remains `10ADA8F9...`
  (`--dylib work/a10-ramdisk-before-probe109-64m.bin`), rollback boot
  probe122 `E4723CB7...`.
- probe131 device test (user): panel gather 4.8-12 ms, panel 0.8 ms,
  touch works.  Log `dist/logs/probe131/a10-sweetlog.txt`: 50-60
  fragment jobs and ~1000-1100 ms GPU busy per ~2 s window; ~26 nop
  mip draws plus one 24-tap blur per blurred layer.  Surface 19
  (`w30r` 281x609) attach failed (`format failed`) and exactly 8
  one-shot refresh `0x506` errors followed immediately, with no later
  refresh errors: a stale `GL_INVALID_FRAMEBUFFER_OPERATION` from
  draws to the incomplete FBO, not an upload failure.  Icon surfaces
  11-18 (backboardd, 180x180 pitch 720, fmt 0) were CPU-copied empty
  (`nz 0`) and never re-read; 0 `late content` lines.

### probe132: sweetgl-only icon refresh fix and cheaper variable blur

- Committed `834281c` (`sweetgl: import-first surfaces, w30r support,
  cheaper variable blur (probe132)`), `sweetgl/eagl.c` +214/-17 and
  the marker in `sweetgl/sweetgl.c`.  No kernel change: probe131's
  kernel/boot `ECF63601...` stands.
- Direct panfrost import first for every single-plane surface: G71 is
  `PAN_ARCH == 6` (Bifrost), and
  `pan_linear_or_tiled_row_align_req()` returns the component size
  (1 byte for RGBA8) on arch < 7, so pitches 720/92/112/80/148/348
  are legal linear imports.  The old `pitch % 64` gate forced the
  icon surfaces through the CPU copy path, so GPU icon renders never
  landed in the IOSurface.  `copy_surface` remains the fallback when
  Mesa rejects the layout (`... failed, CPU copy` log).
- `w30r` (`0x77333072`, bits 0-9/10-19/20-29 = B/G/R) maps to
  `GL_RGB10_A2` + `PIPE_FORMAT_B10G10R10A2_UNORM` for import, and to
  `GL_RGBA` + `GL_UNSIGNED_INT_2_10_10_10_REV` for the upload
  fallback.  Both constants exist in Mesa 26.2.4 `GL/gl.h`/`glext.h`.
- `copy_surface` drains pending GL errors before uploading, so the
  stale `0x506` from a failed `w30r` attach is no longer blamed on
  the next (successful) copy; refreshes of the same surface use
  `glTexSubImage2D` on the existing storage (tracked `alloc_w/h`,
  `ifmt`, format, type) instead of reallocating with
  `glTexImage2D`, which also detached FBO attachments.
  `copy_refresh` records `render_target` (set in
  `sgl_FramebufferTexture2DEXT`) and keeps the GPU-rendered texture
  while the surface's CPU rows are empty, instead of erasing it by
  re-copying zeros.
- Variable blur: `0x26` `sgl_nop` mip draws are now skipped entirely
  before `draw_prep` (programs marked by `texfn_link` from shaders
  carrying the injected helpers; logged `skip 0x26 nop draw`), and
  `0x27` `sgl_vblur` drops from 24 to 8 taps with the radius clamped
  to 16 px (`note_vblur_program` logs each program's `minmax_dir`
  once).  Marker `diag-probe132-20261212`.
- Tests: `tests/test_sweetgl_probe132.py` (new, 9 tests);
  `test_sweetgl_probe131.py` marker assertion updated so it no
  longer requires the probe131 marker.  Full host suite **112 pass**
  (`python -m unittest discover -s tests`).
- CI: sweetgl `49119102996` green in 3m39s (macos-15,
  workflow_dispatch on `diag/surface-dump-probe112`).  Artifact in
  `work/ci49119102996/`: padded dylib `6D2E933F...` (67,108,864 B),
  unpadded `65AC6B9C...` (20,452,768 B); the padded file contains
  `diag-probe132-20261212` and not the probe131 marker.
- Installed: padded dylib written into the ramdisk extent with
  `tools/a10_install_sweetgl.py --dylib
  work/ci49119102996/sweetgl.dylib` (readback `6D2E933F...` matched);
  boot left on probe131 `ECF63601...`; device rebooted to iOS.
- probe132 device test (user: "Ничего не изменилось").  Log
  `dist/logs/probe132/a10-sweetlog.txt` (230,970 B):
  marker `diag-probe132-20261212` loaded, one EAGLContext, no
  probe131 marker.  Icons 11-17 (backboardd, 180x180 pitch 720,
  surface fmt 0) were imported directly (`import surf ... fmt 84`,
  Mesa `wsi 720 row 720`, bases `0x17480000`-`0x176b0000`), with
  **zero** `copy surf`/`failed, CPU copy` fallbacks.  The only touch
  was one unlock swipe (down `722,2427` -> up `893,123`); Settings
  was never pressed, so there is **no `attachImage`** at all (the
  w30r surface 19 and 23x23/28x28 SpringBoard surfaces of probe131
  never appeared), no `keep GPU content`, no `skip 0x26 nop draw`,
  no `vblur prog`, and no drained-error lines.  `keep prog 7
  untextured draw` lines at `(69,213)`/`(591,213)` show the home
  screen was composited; the log then idles (72 jobs / 57.7 s) and
  reports 0 swaps for the last three 10 s windows (screen off /
  auto-lock).  So the probe132-specific paths (attach w30r, blur
  skip, refresh keep) were not exercised by this test.  Icon
  surfaces still showed `nz 0` at creation (expected: GPU content is
  not in the CPU mapping).
- Next: repeat the device test with an actual icon press/hold and
  open Settings (then pull `dist/logs/probe133` from TWRP); if the
  home-screen icons are still blank, add targeted one-shot logging
  for surface-backed FBO attachments (`glFramebufferTexture2DEXT`)
  and `glTexSubImage2D` uploads to prove who fills surfaces 11-17.
  Afterwards restore the ramdisk first 64 MiB to verified
  `10ADA8F9...` (`--dylib work/a10-ramdisk-before-probe109-64m.bin`)
  and boot probe122 `E4723CB7...`.

### probe133: evidence that nothing produces icon content

- Committed `8006b9d` (`sweetgl: track imported icon surfaces and log
  uploads/FBO/sampling (probe133)`), marker
  `diag-probe133-20261213`.  Host suite **119 pass**.
- CI sweetgl `49156526641` green in 4m54s (macos-15).  Artifact
  `work/ci49156526641/`: padded dylib `198F2D7D...`
  (67,108,864 B), unpadded `9B24724B...` (20,453,280 B); the padded
  file contains the probe133 marker and all probe133 strings.
- Installed with `tools/a10_install_sweetgl.py --dylib
  work/ci49156526641/sweetgl.dylib` (readback matched); boot stayed
  probe131 `ECF63601...`; device rebooted to iOS.
- probe133 device test (user unlocked and waited).  Log
  `dist/logs/probe133/a10-sweetlog.txt` (313,567 B, seq 1295):
  marker `diag-probe133-20261213` loaded.  Icon surfaces 11-17
  (backboardd, 180x180, pitch 720, fmt 84) were imported as
  textures 31/38/41/42/44/45/46, each with CPU centre
  `00000000`; every one was sampled once by program 5 (the 28x28
  surface 14 by program 77) with FBO status complete `0x8cd5` and
  readback `lit 0/256`.  There were **zero** `probe133 upload`,
  **zero** `probe133 teximage`, and no FBO attach/clear/draw for the
  icon surfaces: only display surfaces 2/3 are FBO targets.  The
  probe133 unlock census shows `nz 0` for every icon surface
  (11-16), i.e. the CPU mappings were empty when backboardd
  unlocked them.  After one touch at 879,776 and `exec
  Spotlight[210]` the log ends with the usual SMP dumps.
- Conclusion: the render server creates empty 180x180 surfaces,
  imports and samples them, and no process ever uploads or renders
  into them.  The remaining question is whether a late writer exists
  at all (kernel unlock census only logs the first 12 unlocks
  globally, so later writes were invisible).

### probe134: icon-surface tracking and late re-reads (in flight)

- Kernel patch `0186-a10-surface-icon-tracking.patch` (commit
  `542b3d9`): logs every create, lookup, port handoff, lock and
  unlock of a 180x180 surface (cap 400 lines) with the caller
  process, an argument (read-only flag / create result) and a
  sampled content census (`nz`, first non-zero word).  The existing
  first-12 unlock flush census stays.
- sweetgl commit `a012010`: `surf_tex` keeps a retained
  `IOSurfaceRef` and import time; `probe134_reread_tick()` (called
  from `probe133_draw_surfaces`) re-reads each 180x180 icon texture
  at >=1.5 s and >=6 s after import, logging the CPU census
  (`probe134 re-read`) and a forced scratch-FBO texture readback
  (`probe134 sample`).  Marker `diag-probe134-20261213`.
- Tests: `test_sweetgl_probe134.py`, `test_a10_patch0186.py`;
  probe133 marker assertion moved on.  Host suite **131 pass**.
- CI dispatched on `diag/surface-dump-probe112`: xnu `49160116928`
  (buildtree + kernel artifacts) and sweetgl `49160119849`
  (macos-15).  Device test: install the padded dylib, build the
  probe134 boot from the new kernel (`work/build_probe134.py`),
  flash `boot`, boot iOS, unlock and wait ~20-30 s, pull the log.
  Interpretation: a writer that unlocks with `nz > 0` means the GPU
  import/coherency drops it; no writer means the producer
  (IconServices/CA image path) never runs.

### probe135: working icon fill, colour order, speed and black screen

- Committed `4c78c3d` (fill blank 180x180 format-0 surfaces) and
  `0011771` (gate on geometry, write the sampled byte order).  The
  first build missed the fill because it was gated on `argb`; CA
  passes `GL_RGBA` (`0x1908/0x1401`) with `argb 0`, so probe135
  gates on `180x180`, `fourcc 0`, `pitch >= 720` instead.
- Device test (log `dist/logs/probe135b/a10-sweetlog.txt`, 522,291 B,
  marker `diag-probe135-20261214`): six `probe135 filled blank icon
  surf` lines (IDs 11,12,13,15,16,17), each `180x180` pitch 720,
  `gl 0x1908/0x1401 argb 0`; the textures import and sample back
  `lit 256/256`.  The fill survives display off/on and a texture
  re-import.  User: icons are visible, but the colours are wrong
  (red/blue swapped) and the UI is still very slow; the display also
  goes black with the backlight on.
- Colour root cause: the non-argb branch wrote B,G,R,A, but CA
  samples `GL_RGBA`, so red and blue were swapped.  Commit `8b04bab`
  selects R,G,B,A for `GL_RGBA`, B,G,R,A for `GL_BGRA_EXT` and
  A,B,G,R for the format-0 `argb` path.
- Speed: `sgl_Flush` called `glFinish`, averaging 113-160 ms per
  flush (max 487 ms) at 1.9-3.6 flushes/s.  The Mali queue runs
  ~100 jobs per 2 s (50 fragment/tiler pairs), each 10-18 ms, GPU
  busy ~1.08 s per 2 s; CPU sys is 600-750 ms per 2 s and `in
  submit` 180-430 ms.  `mali_flush_bos` dc-cleans the whole 11 MB
  display surface twice per job (before `JS_COMMAND_NEXT` and after
  completion), which matches most of the per-job time.  The swap
  path already waits for exactly the jobs captured at swap time
  (`fPendingSeq`/`sweet_mali_wait_seq`) and flushes every presented
  layer, so the pre-submit surface flush and the full `glFinish`
  are redundant.
- Black screen: `RequestPowerChange(0)` fades `fPixels` to black,
  but `fPixels` is the published default framebuffer surface CA
  renders the base layer into.  On display on CA sees a black base
  and, with a static home screen, does not submit a new swap; the
  vsync timer keeps running (10 s FB stats continue), so this is
  not a display-link stall.  The panel is an LCD and the LM3632
  backlight switch already blanks it.

### probe136: keep the frame, flush less, submit instead of finish

- Kernel patch `0187-a10-display-off-keeps-frame.patch`: do not
  halve `fPixels` while `fPowerOff`; keep the vsync timer and the
  backlight switch.  Patch `0188-a10-mali-skip-preflush-surfaces.patch`:
  pre-submit `mali_flush_bos(..., false)` (unlock/swap already
  clean surfaces), keep the completion flush for fragment surfaces,
  and log `cache flush %llu ms` per 2 s queue window to measure the
  remaining cost.  Both generated by `tools/make_patch_0187.py`,
  reverse-checked against `work/patchgen-0185/fwd`; tests
  `test_a10_patch0187.py`/`0188.py`, suite **147 pass**.
- sweetgl commit `b794c4c`: `sgl_Flush` is `glFlush` again (the
  kernel presents the frame after `sweet_mali_wait_seq`), marker
  `diag-probe136-20261214`; `flush avg` replaces `finish avg`.
- CI: first dispatch (sweetgl `49327609612`, xnu `49328143727`)
  was cancelled after 15 min in queue — GitHub hosted macOS-arm64
  capacity ("not acquired by Runner of type hosted"); no code
  failure.  Re-dispatched 2026-12-15: sweetgl `49548266202` green
  (8m37s), xnu `49548273079` green (10m55s).
- Artifacts: sweetgl `work/ci49548266202/a10-sweetgl/sweetgl.dylib`
  (67,108,864 B, SHA256 `8DB29E875DE31C418169AF2B40172A06F0B87EF507AD39A8C4E61ADB80B05DB4`,
  marker `diag-probe136-20261214`, `flush avg` string present).
  Kernel `work/ci49548273079/xnu-kernel/kernel.development.sweet`
  (16,761,976 B, SHA256 `620E50E5C73285BF1EDD1A88A24124552CF2A83A1121F61FDA818BB1010351AB`,
  matches `SHA256SUMS`).  Boot `dist/boot-a10-probe136.img`
  (16,889,856 B, SHA256
  `B248CEFCCBC2E824B4252F84ADBA4A71940D166EA8AFA0A047C1CE7D5A962CBE`,
  cmdline unchanged).  Previous 0186 boot backed up at
  `work/boot-a10-probe134-0186-70B904BF.img`.
- Device test (log `dist/logs/probe136/a10-sweetlog.txt`,
  314,528 B, marker `diag-probe136-20261214`): six blank icon
  surfaces are filled with the RGBA placeholder in the sampled
  channel order (`dd9b3fff` orange, `ab71c8ff` purple, `5cacbaff`
  teal, `ddbd3fff` yellow, `5b8bd7ff` blue, `5fba75ff` green) and
  GL readback matches them.  After display off/on the same icons
  are re-imported with matching content.  The black-screen fade is
  gone, but the UI is still slow: `cache flush` remains 1516-1902 ms
  per 2 s queue window (GPU busy 827-1046 ms, CPU sys 485-920 ms),
  and the wake-unlock swipe triggers four scissor-off untextured
  program 7 draws with bboxes `800x2176` and `416x160` (the 150x150
  icon masks are scissor-enabled) plus a burst of 53 fit copies
  (average 110 ms, max 271 ms) before swapping stalls again.
  Direct proof of the panel pixels' channel order was still missing.

### probe137: skip large scissor-off fills, completion flushes, colour scan

- sweetgl: `skip_untextured_prog7()` now also skips untextured
  program 7 draws when the scissor test is off and the known vertex
  bbox is larger than 160 px in either dimension (the 150x150 CA
  icon masks stay drawn; unknown bboxes and small scissor-off draws
  still fail open); separate capped log
  `skip prog 7 untextured large draw %u`.  Marker moved to
  `diag-probe137-20261215`; tests `test_sweetgl_probe137.py`,
  probe135 marker assertion moved on.
- Kernel patch `0189-a10-mali-skip-completion-surface-flush.patch`:
  completion `mali_flush_bos(..., false)` too; unlock cleans CPU
  writes and `present()` flushes the presented surface after
  `sweet_mali_wait_seq` for GPU writes.  Non-surface BO completion
  flush and pre-submit flush stay.  Comments updated in
  `mali_flush_bos()`/`sweet_mali_wait_idle()`; generated by
  `tools/make_patch_0189.py` against the post-0188 snapshot
  `work/patchgen-0189/fwd`, reverse-checked.
- Kernel patch `0190-a10-framebuffer-color-order-scan.patch`:
  bounded one-shot scan at present milestones (present 1 and every
  8th thereafter, max 12 scans, every 4th pixel) of the composed
  full-canvas surface and the panel `fPixels`, comparing both
  B,G,R,A (correct a8r8g8b8/BGRA scanout order) and R,G,B,A decodes
  against the eight known placeholder centre colours.  Logs
  `SWEET FB: color scan %u fc %u surf ...` and `... panel ...` with
  hit counts and first hit; generated by `tools/make_patch_0190.py`
  against post-0189 snapshot `work/patchgen-0190/fwd`,
  reverse-checked.
- Workflow markers updated for 0189/0190; tests
  `test_a10_patch0189.py`/`0190.py`; host suite **161 pass**.
  Next: commit/push, dispatch sweetgl/xnu CI, build probe137 boot,
  install padded dylib, flash `boot` only, retest colours/speed/
  display off-on, pull log, analyze colour scan + cache flush,
  restore ramdisk `10ADA8F9...` and boot probe122 `E4723CB7...`.
