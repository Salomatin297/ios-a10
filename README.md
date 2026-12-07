# ios-a10

**Bringing Apple's iOS 16 kernel and userland to the Samsung Galaxy A10 (SM-A105F).**

This is the Galaxy A10 branch of the ios-sweet work. It ports Apple's open-source XNU kernel (xnu-8796.141.3, the iOS 16 generation) to the Exynos 7884B, with the stock iOS 16.7.16 (20H392) iPhone X userland as the target. The original ios-sweet sources are the starting point; the platform layer here is Exynos-specific.

> **Status: 2026-12-07 — full-RAM/2-core branch is offline-validated, waiting for hardware.**
> The port has already reached iOS userland on the phone: probe40/46 mounted the HFSX root from `userdata`, ran `launchd`, brought up SpringBoard, touch and the power key, and reached the GUI. The current branch changes the memory geometry to the full 1679 MiB window (`0x80000000 + 0x68F00000`) and fixes the commpage/PTE path (0168), then adds a real HSI2C touch transport (0169) with a stack-bound fix (0170). The last flashed image, probe95, used the old `0xC4000000/0x24F00000` ADT and no `sweet_mem4g=1`, so it is **not** a valid test; probe83 remains the last known-good image. QEMU passes 1/2/4 cores for 0168 and early boot for 0169/0170, but it does not reach `a10_touch_init()`; HSI2C and the current GUI line are not hardware-validated yet. The phone is currently unavailable. See `docs/QEMU_A10.md` and the local readiness log for the exact flash order.

## Device

| | |
| --- | --- |
| Model | Samsung Galaxy A10, SM-A105F |
| SoC | Exynos 7884B: 2× Cortex-A73 + 6× Cortex-A53, ARMv8.0 (no LSE, no PAN) |
| RAM | 2 GB. The current kernel payload uses the full `0x80000000` + `0x68F00000` window (1679 MiB) and keeps the secure/TIMA holes out of the VM |
| Storage | 32 GB eMMC (DW-MMC with 64-bit FIFO); no microSD in the current bring-up, flashes and logs go through TWRP ADB |
| Display | 720×1600 S6D7AT0B panel; the bootloader leaves a framebuffer at `0xEC000000`. iOS is presented as 1125×2436@3 and fitted to the panel |
| Interrupts | GIC-400 (GICv2): distributor `0x12301000`, CPU interface `0x12302000` |
| eMMC controller | `0x13500000`, CMDQ `0x13508000`, INTID 178 |
| USB | ADB is available from TWRP; normal Android adb/fastboot is not used for this port |

The device is an experimental bring-up target. Android is already erased; the stock boot/recovery/modem/persist partitions were backed up before any work. iOS is intended to live in the existing `userdata` partition, without changing the GPT.

## Milestones

| Milestone | State |
| --- | --- |
| **M0** — EL1, live FDT, GICv2, framebuffer | ✅ confirmed on device (probe #1/#2) |
| **M1** — eMMC read-only, 64-bit FIFO | ✅ confirmed on device (probe #8, 2026-11-07) |
| **M2** — XNU boots on the A10 to the console | ✅ confirmed on device (probe #13, 2026-11-08): XNU reaches `bsd_init`/`kminit` |
| **M3** — HFS+ root + `launchd` | ✅ confirmed on device (probe40): HFSX root on `userdata`, userland and `launchd` run |
| **M4** — iOS GUI (SpringBoard, touch, buttons) | ✅ confirmed on device (probe40/46): SpringBoard, touch, battery and power key worked |
| **M5** — full-RAM/2-core branch | 🔄 0168/0170 compiled and QEMU-validated; probe96/probe97 ready, hardware test pending |
| **M6** — 4 cores on the current branch | ⏸ deferred: probe70 waitq/turnstile corruption is not explained; 3 cores forbidden |

### What works today

- A shim packaged as an Android `boot.img` v1 enters EL1, reads the live FDT passed by SBOOT and loads an XNU payload with a generated Apple Device Tree.
- XNU starts on the A10 with GICv2 interrupts, the generic timer and a framebuffer console at 720×1600.
- The historical probe40/46 line reached the iOS userland: HFSX root from `userdata`, `launchd`, SpringBoard, touch, battery and the power key.
- The current full-RAM branch (0168) is CI-green and passes QEMU 1/2/4 cores with `kmem claims=883a98000` and `placed=free0`; the 2-core device payload and boot image are built and checked.
- 0169/0170 add the HSI2C touch transport and the `sec_ts_write()` bound; CI is green. QEMU only reaches early boot, so this is not touch validation.
- The DW-MMC eMMC path reads CID, EXT_CSD, MBR (`0xAA55`) and the GPT header (`EFI PART`) using 64-bit FIFO elements.
- The kernel contains no ARMv8.1 LSE instructions; CI scans for them.

### What does not work yet

- **Current hardware test:** probe96/probe97 (0168/0170, 2 cores) have not run on the phone. The phone is unavailable; probe95 is invalid because of the old ADT.
- **SMP:** 2 cores are the next hardware target. Four cores are deferred until the probe70 waitq/turnstile corruption is understood; three cores are forbidden.
- **GUI on the current branch:** SpringBoard worked on probe40/46, but the full-RAM/2-core branch has not reached it on hardware yet.
- **GPU:** no Metal driver; composition is CPU copy + nearest-neighbour scale at roughly 1–2 fps. Panfrost/Mesa is the realistic acceleration path.
- **Audio, Wi-Fi, Bluetooth, cellular, camera, sensors:** no XNU drivers or firmware integration yet.
- **Power menu:** the power key can shut down the SoC; the iOS power menu/display wake path is still unverified.
- **Logs:** TWRP has no `/dev/mem`, so the DRAM panic buffer is not readable from recovery; boot logs come from the in-kernel ring on the next boot or from photos.

## How it boots

```
Samsung SBOOT (unlocked bootloader)
  -> boot partition: Android boot.img v1
     -> our shim: EL1, live FDT, copy XNU + ADT + boot_args
        -> XNU-8796 -> IOKit platform expert -> framebuffer console
           -> [M2] CPU startup, kperf, bsd_init
              -> [M3] HFS+ root in userdata -> launchd
                 -> [M4] backboardd + SpringBoard
```

Each probe is a self-contained TWRP ZIP. The installer backs up the current `boot` partition to `a10/backup/boot.before-probeNN.img`, writes the new image and keeps a log in `a10/probeNN.log`. `a10_restore_boot.zip` walks the backup chain and restores the newest known-good image.

## Building

The kernel is built by GitHub Actions on `macos-15` with [blacktop/darwin-xnu-build](https://github.com/blacktop/darwin-xnu-build): the workflow fetches xnu-8796.141.3, applies `xnu/patches/` in order and verifies A10 markers in the patched tree. A silently skipped patch fails the job.

```sh
gh workflow run xnu.yml -R Salomatin297/ios-a10
gh run download RUN_ID -R Salomatin297/ios-a10 -n xnu-kernel -D ci/xnu-kernel-RUN_ID
```

The downloaded `kernel.development.sweet` is packed into the boot image by the local bring-up scripts (`tools/mkadt-a10.py` for the A10 device tree, `tools/mkpayload.py` for the payload, and the A10 shim). The resulting image is wrapped into `a10_probeNN.zip` with the same TWRP installer used for the eMMC probes.

### Flash on the phone

The current unit has no microSD; use TWRP ADB. The ZIP installer writes only
the `boot` partition and backs up the old image first.

1. Boot TWRP, connect USB, check `adb devices`.
2. `adb push a10_probeNN.zip /tmp/` (or push `boot-a10-2core-*.img` and `dd`
   it to `/dev/block/by-name/boot` after the same backup).
3. TWRP → Install → select the ZIP → swipe. Do **not** enable ZIP signature
   verification.
4. Reboot and photograph the screen / pull `a10/probeNN.log`.
5. The previous boot image is in `a10/backup/boot.before-probeNN.img`.

Rollback: `a10_restore_boot.zip` searches for the newest
`boot.before-probeNN.img`, then the known probe backups, then the stock image.
A microSD card can still be used as a fallback if one is available.

## A10 patch series

The A10 platform layer is a continuation of the ios-sweet patch series:

| Patch | Content |
| --- | --- |
| `0084` | GIC-400 (GICv2) instead of GICv3; memory-mapped GICC/GICD; virtual timer INTID 27; no PAN |
| `0085` | Remove `__ARM_16K_PG__`; 4K pages for ARMv8.0 cores |
| `0086` | 4K user VA, `-mcpu=cortex-a53+crypto` (no LSE) |
| `0087` | Early framebuffer at `0xEC000000` |
| `0088` | Read-only DW-MMC probe |
| `0089` | Startup progress markers |
| `0090` | DW-MMC eMMC driver with 64-bit FIFO writes and block reads |
| `0091` | `emmcroot0` root selection and mount diagnostics |
| `0092` | `IOFindBSDRoot` hook for `emmcroot0` → `sweet_emmc_rootdev()` |
| `0093` | `SweetCPU` personality for `arm,cortex-a53`, CPU match logging, IOKit/startup traces |
| `0094` | Correct GICv2 `GICD_SGIR` self-SGI filter (`TargetListFilter` is bits `[25:24]`) and CPU-timeout diagnostics |
| `0167` | Harden the kmem claim loop, clamp `zsize`, check `vm_map_sizes` outputs and guard the zone submap |
| `0168` | Align the commpage text VA to a VM page, bound the slot retry, check commpage allocation/`pmap_enter_addr` |
| `0169` | Touch HSI2C transport (QCH/PCLK/USI0, polled auto mode) with bit-bang fallback |
| `0170` | Reject `sec_ts_write()` commands that overrun the four-byte register buffer |

CI checks a marker for every A10 patch, including the SGIR fix, so a patch that does not apply cleanly cannot produce a green build.

## Differences from ios-sweet

| | ios-sweet (Redmi Note 10 Pro) | ios-a10 (Galaxy A10) |
| --- | --- | --- |
| SoC | Qualcomm SM7150, 8 cores | Exynos 7884B, 2× A73 + 6× A53 |
| Interrupts | GICv3 | GIC-400, GICv2 |
| Page size | 16K | 4K hardware PTEs; 16K kernel VM pages when `memSize > 1 GiB` (mixed `PAGE_RATIO=4`) |
| CPU baseline | 6× A55 via PSCI | 4 exposed CPUs (2× A73 + 2× A53); boot MPIDR `0x100`; 2/4-core QEMU passed, 2-core hardware pending |
| Boot | `fastboot boot`, nothing flashed | TWRP ADB/ZIP writes the `boot` partition |
| Display | 1080×2400 panel presented as 1125×2436 | 720×1600 panel; iOS presented as 1125×2436@3 and fitted |
| Storage | UFS driver | DW-MMC eMMC driver |
| Status | iOS home screen | iOS userland/GUI reached on probe40/46; full-RAM 0168/0170 waiting for 2-core hardware test |

## Key hardware facts

- Boot CPU: the first Cortex-A53 of cluster 1, MPIDR `0x100` (not `0x0`).
- PSCI v0.1 through `smc`; `CPU_ON = 0xC4000003`. Patch `0065` starts the secondaries; 2-core hardware is still pending and the 4-core retry is deferred.
- GICv2 `GICD_SGIR`: SGI INTID `[3:0]`, `CPUTargetList` `[23:16]`, `TargetListFilter` `[25:24]`; `0b10` targets the requesting CPU interface.
- Full-RAM window: DRAM base `0x80000000`, `memSize=0x68F00000` (1679 MiB); panic log at `0xE8F00000`, framebuffer at `0xEC000000`.
- Current device boot arguments: `debug=0xc serial=3 cpus=2 keepsyms=1 -enable_kprintf_spam -noprogress wdt=-1 sweet_mem4g=1 nointr_consio=1`.

## Repository layout

| Path | Content |
| --- | --- |
| `xnu/patches/` | XNU patch series, applied in order by CI (A10 work starts at `0084`) |
| `.github/workflows/xnu.yml` | macOS kernel build, LSE scan and A10 marker verification |
| `tools/mkadt-a10.py` | Generates the A10 Apple Device Tree |
| `tools/mkpayload.py` | Packs kernel + ADT + boot arguments into the shim payload |
| `tools/verify_a10_patches.py` | Replays the CI patch sequence locally and fails on any skipped patch |
| `docs/QEMU_A10.md` | A10 QEMU runner: full-RAM host commit check, 1/2/4-core QEMU ADT, panic/sweetlog dumps |
| `shim/` | ios-sweet's original shim sources (the A10 shim is a separate local bring-up tree) |
| `NOTES.md` | Active engineering handoff: probe results, addresses, next actions |

Device dumps, partition backups, Apple firmware, IPSW files and generated root images are not in git.

## Credits

Built on Apple's open-source releases (XNU, IOHIDFamily, libpthread, HFS), [ios-sweet](https://github.com/dipa-studio/ios-sweet), [ios-viva / viva-gpu](https://github.com/Nik300/ios-viva), [Open Mapple](https://github.com/open-mapple) (kernel memory/framebuffer work and the Mali/Metal driver), the [ios-a30s](https://github.com/xJezykk/ios-a30s) Exynos 7904 port, [blacktop/darwin-xnu-build](https://github.com/blacktop/darwin-xnu-build), [ipsw](https://github.com/blacktop/ipsw), Samsung/Exynos kernel sources and TWRP. The licence terms and required attributions are in [NOTICE](NOTICE); the Mali/Metal driver is GPL-3.0-or-later with the viva-gpu attribution term. iOS itself is Apple's and is not distributed here.

This is an experimental port, not a usable phone OS. Apple's security model is largely disabled, and nothing personal should be stored on the device.
