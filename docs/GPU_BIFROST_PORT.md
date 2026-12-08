# Mali-G71 (Bifrost) GPU port plan

This document maps the reference job-manager driver architecture onto the
Samsung Exynos 7884B Mali-G71 MP2 in the Galaxy A10, and records which parts
may be reused and under which license. It is a plan for the kernel driver and
the userspace stack, not a description of a finished driver.

## Target

| Item | Value |
| --- | --- |
| GPU | Mali-G71 MP2 (Bifrost, job manager) |
| `GPU_ID` | `0x60a00002` |
| Shader cores | 2 (`SHADER_PRESENT 3`) |
| Tiler / L2 | 1 / 1 |
| Job slots | 3 (the driver uses 0 and 1) |
| Address spaces | 8 |
| `MMU_FEATURES` | `0x2830` (48-bit VA, 40-bit PA) |
| MMU tables | AArch64 4 KiB, 4 levels |
| Kernel page size | 4 KiB (`PAGE_RATIO == 1`) |

The GPU register block is at `0x11500000`; power, clock and reset sequences are
already implemented in `SweetMali.cpp` and are out of scope here.

## State at 0158 (superseded by 0172)

`SweetMali.cpp` (patch `0158`) is a working bring-up driver:

- one global L0 page table and one global GPU VA allocator for every client;
- one hardware address space (AS0) programmed at init;
- one global job queue, one job at a time, synchronous polling of
  `JOB_INT_RAWSTAT` and `MMU_INT_RAWSTAT`;
- any MMU fault or job error hard-stops the slot and resets the whole GPU;
- scalar user-client selectors 10-18, matching `sweetgl/sweet_drm_pan.c`.

This is enough to prove that the GPU executes Bifrost job chains, but it has
the failure modes that make a compositor unsafe:

1. A BO from one process can be unmapped while another client's job still
   references the same VA range; the global allocator and AS0 are shared.
2. Any fault, including a single bad descriptor, resets the GPU for every
   client and loses the queued work.
3. The async queue stores only `(jc, req)`: a client can close and free its VM
   and BOs while a queued job still points into them.
4. The faulted AS is not isolated; there is no per-AS state to recover.
5. Completion is polled synchronously; a hung job blocks the only worker.

## State at 0172 (stage 1)

Patch `0172` replaces the page-table, address-space and queue lifetime core;
the selector ABI and the single worker queue stay. Each `SweetMaliUserClient`
owns a `SweetMaliVM` with a private L0, private 4 KiB table pool and private VA
and exec-window allocators. BOs map into the owning VM and retain it; queued
jobs retain it too. `as_bind` gives a VM a free AS or evicts the least recently
used idle one. An MMU fault disables and unbinds only that VM's AS, clears and
masks its interrupt bits, and fails only the running job; there is still no IRQ
handler, so completion and faults are polled. A non-MMU job error keeps the
conservative hard-stop plus full reset, and the reset forgets all AS bindings.
Client close drains the queue, frees the BOs and only then destroys the VM.

## Reference architectures

### `MappleGPU` (Mali-G57, Valhall JM)

`xnu_kernel_mediatek_common/iokit/Kernel/arm/MappleGPU.cpp` is a job-manager
driver with the structure this port needs:

- one `MappleGPUVM` per user client: private 4 KiB AArch64 tables, private VA
  allocator, `asSlot`, `asFaulted`;
- `asProgram` / `asDisable` / `asBind`: bind an idle AS on demand, LRU eviction
  among idle VMs, `FLUSH_MEM` before reprogramming;
- slots 0/1 with per-slot FIFO queues, per-job fences and dependencies;
- the MMU interrupt handler disables only the faulting AS, masks its interrupt
  bits, marks the VM faulted and lets the next job reprogram it;
- full GPU reset only for bus faults and failures that are not MMU faults;
- an interrupt filter (fast path) that clears completion bits and starts the
  next chain without taking the work loop for every interrupt.

The VM/AS/slot/fence architecture maps to Bifrost G71 almost unchanged. The
Valhall job-descriptor encoding and ISA do not.

### `mapple_gpu_mali` (GPL-3.0-or-later)

- `driver/vmg_air.c` translates AIR to NIR and is generation-independent.
- `driver/isa` is the Valhall instruction encoder; it is not usable for
  Bifrost. Use Mesa's Bifrost compiler for the ISA.
- The Metal front end is useful as an interface description, not as code to
  link into the APSL kernel.

License: GPL-3.0-or-later plus a section 7(b) attribution requirement
(`viva-gpu by Nicola Leone Ciardi - https://github.com/Nik300/viva-gpu`).
Any file copied or derived from it must stay in a separate GPL directory and
carry that notice. It cannot be merged into the XNU source tree.

### Mesa Panfrost

The kernel ABI and the Bifrost compiler are MIT. The register map and the
job-manager behaviour in `panfrost_regs.h`, `panfrost_job.c`, `panfrost_mmu.c`
are the primary reference for Bifrost-specific details (job descriptor word 0,
`JS_CONFIG` low nibble selects the AS, MMU fault bits, tiler heap growth).

## Reuse boundaries

| Reference | Reuse | License | Location |
| --- | --- | --- | --- |
| XNU `SweetMali.cpp` | base hardware bring-up, selectors 10-18 | APSL-2.0 | `iokit/Kernel/arm` |
| `MappleGPU.cpp/.h` | VM/AS/slot/fence architecture, fault containment | Apple APSL-2.0, ios-sweet additions MIT | `iokit/Kernel/arm`, with attribution |
| `mapple_gpu_uapi.h` | selector/uapi contract as a model | same as above | `iokit/Kernel/arm` |
| `mapple_gpu_mali/driver/vmg_air.c` | AIR to NIR | GPL-3.0-or-later + 7(b) | separate `gpu/gpl` tree |
| `mapple_gpu_mali/driver/isa` | not reusable (Valhall) | GPL | not imported |
| Mesa Panfrost Bifrost | register map, compiler, job encoding | MIT | `sweetgl` / Mesa |
| ios-sapphire | facts only, no code | no license file | not imported |

The kernel driver stays APSL/MIT-compatible. GPL code linked into a userspace
Metal bundle is kept out of the kernel source and out of the kernel binary.

## Bifrost specifics to verify

- `JS_CONFIG` bits `[3:0]` select the address space; bits `[9:8]` and
  `[13:12]` are the start/end cache clean+invalidate, bit 10 is `START_MMU`,
  bits `[19:16]` are thread priority. The current driver writes
  `0x00003300 | AS` (`JS_CONFIG_VAL`), which already matches Panfrost's
  configuration apart from the optional `START_MMU`.
- Job type is encoded in the job descriptor header (word 0), not in
  `JS_CONFIG`; slot 0 is fragment, slot 1 vertex/tiler/compute.
- MMU registers are per-AS at `0x2400 + 0x40 * as`; the interrupt status has
  one fault bit and one bus-error bit per AS (`1 << as`, `1 << (16 + as)`).
- `AS_TRANSCFG = 0x02000006` (`ADRMODE_AARCH64_4K | PTW_MEMATTR_WB`) is the
  value probe81 proved. Panfrost also sets `PTW_RA`; it is not required for
  the first stages and should be changed only with a measurement.
- `AS_MEMATTR = 0x8d888f88` matches `mair_to_memattr` for write-back normal
  memory.
- Tiler heap growth on translation fault is a Bifrost feature. Stage 2 may add
  it, bounded and only for a recognized heap BO; it is not part of stage 1.

## Staged plan

### Stage 1: per-client VM, AS binding, fault containment (patch 0172)

Keep selectors 10-18 and the single worker queue. Internally:

- every `SweetMaliUserClient` owns a `SweetMaliVM`: private L0, private 4 KiB
  table pool, private VA and exec-window allocators;
- BOs are mapped into the owning VM; a BO retains its VM so the tables outlive
  the mapping;
- `asBind` picks a free AS, otherwise evicts the least recently used idle VM;
  it clears and masks that AS's MMU interrupt bits and programs the tables
  (completion is polled until stage 2 adds the interrupt filter);
- `JS_CONFIG_NEXT` carries the VM's AS in the low nibble;
- an MMU fault disables and unbinds only that AS, fails only the running job
  and leaves the GPU running; the next submit reprograms the AS;
- a job error that is not an MMU fault still takes the conservative path:
  hard stop, full reset, all VM bindings forgotten;
- queue entries retain their VM; client close drains the queue before
  unbinding and releasing the VM.

This removes the cross-client VA aliasing, the reset-on-every-fault behaviour
and the queued-job use-after-free in one change.

### Stage 2: two slots, FIFO, fences, interrupts (patch 0173)

- slot 0 for fragment chains, slot 1 for vertex/tiler/compute chains, one
  chain per slot on the hardware, FIFO per slot;
- per-job fence object; a chain starts when its input fences have signalled;
- `JOB_INT_MASK` plus an interrupt filter clears completion/error bits and
  starts the next chain; the work loop handles the slow path;
- bounded timeout per chain (3 s): hard stop, then reset only if the slot
  ignores the stop; a reset forgets all AS bindings;
- MMU faults keep the stage 1 containment, with the tiler-heap exception.

### Stage 3: uapi and userspace

- move the user client to the `vgpu` structure ABI (BO flags, syncobjs,
  submission arrays, completion page, IOSurface/userptr import);
- implement `vgpu` selectors 0-22 as a libdrm shim; keep selectors 10-18 as a
  compatibility path while `sweet_drm_pan.c` migrates;
- per-client `jm_ctx`, `submit_batch`, `surface_promise`;
- `sweetgl` continues to use Mesa's Panfrost Bifrost compiler.

### Stage 4: Metal

- AIR to NIR in a separate GPL directory, with the section 7(b) notice;
- NIR to Bifrost through Mesa's compiler;
- Metal bundle talks to the stage 3 uapi, not to kernel internals.

## Failure containment rules

- A fault may never panic the kernel, reset the GPU for another client, or
  free a page table that is still referenced by the hardware.
- A VM is unbound only when no job is running on its AS and the queue has
  drained.
- A page table is freed only after the VM has no BO mappings and no AS.
- A page-table write is visible before `FLUSH_PT`; binding a VM flushes the
  whole AS because the tables were written while unbound.
- A GPU reset invalidates every AS binding; all VMs are marked unbound.
- Every wait on `AS_STATUS` and every job completion has a bounded timeout.

## Validation

The driver remains opt-in (`sweetmali=1`) until it has run real Mesa work.
Stage 1 is expected to be behaviour-compatible with the current driver for a
single client, so the first checks are: kernel builds, the existing self-test
job still writes its value, Mesa opens the device, a triangle renders, and a
forced fault fails one submit without resetting the GPU or wedging the
compositor. Stage 2 adds concurrency checks (fragment and tiler chains in
flight together, client close during queued work).

## Attribution

Parts of the VM/AS/slot design are adapted from `MappleGPU` in
`xnu_kernel_mediatek_common` (Apple APSL-2.0; ios-sweet additions MIT).
Bifrost register and job-format facts come from Mesa Panfrost (MIT).
`mapple_gpu_mali` is GPL-3.0-or-later with the section 7(b) notice
`viva-gpu by Nicola Leone Ciardi - https://github.com/Nik300/viva-gpu`;
no GPL code is linked into the kernel.
