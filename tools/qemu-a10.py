#!/usr/bin/env python3
"""Boot an A10 SWEETXNU payload in QEMU's virt board.

  qemu-a10.py PAYLOAD OUTDIR [--secs N] [--kernel KERNEL] [--live-serial]

The A10 port boots with phys_base 0x82000000 and the 0x66F00000 window
that ends at the unchanged panic log 0xE8F00000; QEMU virt RAM starts at
0x40000000, so 4 GiB covers the kernel, the log and the framebuffer at
0xEC000000.  The board
is GICv2 (distributor 0x08000000, CPU interface 0x08010000), the same
addresses the A10 ADT advertises after the 0x01000000 soc offset.

What this adds over the a5xelte runner:
  * 16K pages, because the full-RAM kernel selects PAGE_MAX_SHIFT when
    memSize > 1 GiB (osfmk/arm/arm_init.c).
  * the SWHOLES1 list the shim writes at ba_pa + 0x2000; without it
    sweet_mem4g_init() panics on all of DRAM.
  * the A10 panel geometry: 720x1600, stride 2880, 45x46 console cells.
  * QMP over TCP, since QEMU on Windows has no unix sockets.

After N seconds (or when the guest stops) it writes into OUTDIR:
  fb.png     the 720x1600 framebuffer
  regs.txt   QEMU's view of CPU state
  qemu.log   exceptions with ESR/FAR/ELR (-d int,guest_errors,unimp)
  serial.txt the (usually empty) PL011 output
  paniclog.bin  the 1 MiB embedded panic/debug log at 0xE8F00000
  paniclog.txt  its text; empty on a clean boot, panic text after a panic
  sweetlog.txt  the in-kernel 4 MiB console ring (with --kernel)

With --kernel KERNEL (the matching unstripped Mach-O), also decode the
framebuffer using its _iso_font into fb.txt and write result.json.
--fail-on-panic returns 2 when a panic is visible; absence of a panic
does not prove boot.
"""
import argparse, json, os, shutil, socket, struct, subprocess, sys, time, zlib

try:
    import adt as adtlib
except ImportError:
    adtlib = None

FB_BASE, FB_W, FB_H = 0xec000000, 720, 1600
FB_STRIDE = FB_W * 4
PRAM_BASE, PRAM_SIZE = 0xe8f00000, 0x100000
PAGE = 0x4000
STUB_PA = 0x40200000	# above the dtb QEMU places at RAM base
BOOT_LINE_LENGTH = 608
ROWS = (1520 - 32) // 32	# sweet_early.c: EARLY_HEIGHT 1520, 2x font
COLS = FB_W // 16
QEMU_FALLBACK = r'C:\Program Files\qemu\qemu-system-aarch64.exe'

# shim-a10/loader.c: fixed A10 reservations, already 16K aligned.
HOLES = [
    (0x89000000, 0x89d30000),	# Linux/TWRP initrd (not used by XNU)
    (0x8a000000, 0x8a030000),	# live FDT copy seen by Linux
    (0x90000000, 0x9001c000),	# ECT
    (0x91200000, 0x92408000),	# exynos-snapshot (18 MiB)
    (0xb8000000, 0xb8200000),	# TIMA
    (0xbd800000, 0xc0000000),	# bank 0/1 gap: no DRAM
    (0xc0000000, 0xc0080000),	# bank 1 seclog_mem
    (0xe0000000, 0xe0d00000),	# unknown Linux reservation
    (0xe4800000, 0xe8f00000),	# video_stream/wifibt/abox CMA
]


def find_qemu():
    for cand in ('qemu-system-aarch64', QEMU_FALLBACK):
        if os.path.isabs(cand):
            if os.path.isfile(cand):
                return cand
        else:
            p = shutil.which(cand)
            if p:
                return p
    return None


def host_commit_available():
    """Return Windows commit charge available in bytes, or None.

    QEMU's TCG allocates the guest RAM and a large JIT buffer up front.
    On a loaded Windows host the error is a misleading
    "cannot set up guest memory 'mach-virt.ram': Invalid argument", not a
    kernel failure.  GetPerformanceInfo() lets us warn before launching.
    """
    if os.name != 'nt':
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class PERFORMANCE_INFORMATION(ctypes.Structure):
            _fields_ = [
                ('cb', wintypes.DWORD),
                ('CommitTotal', ctypes.c_size_t),
                ('CommitLimit', ctypes.c_size_t),
                ('CommitPeak', ctypes.c_size_t),
                ('PhysicalTotal', ctypes.c_size_t),
                ('PhysicalAvailable', ctypes.c_size_t),
                ('SystemCache', ctypes.c_size_t),
                ('KernelTotal', ctypes.c_size_t),
                ('KernelPaged', ctypes.c_size_t),
                ('KernelNonpaged', ctypes.c_size_t),
                ('PageSize', ctypes.c_size_t),
                ('HandleCount', wintypes.DWORD),
                ('ProcessCount', wintypes.DWORD),
                ('ThreadCount', wintypes.DWORD),
            ]

        info = PERFORMANCE_INFORMATION()
        info.cb = ctypes.sizeof(info)
        psapi = ctypes.WinDLL('psapi', use_last_error=True)
        psapi.GetPerformanceInfo.argtypes = [ctypes.POINTER(PERFORMANCE_INFORMATION),
                                             wintypes.DWORD]
        psapi.GetPerformanceInfo.restype = wintypes.BOOL
        if not psapi.GetPerformanceInfo(ctypes.byref(info), info.cb):
            return None
        if info.CommitLimit <= info.CommitTotal:
            return 0
        return (info.CommitLimit - info.CommitTotal) * int(info.PageSize)
    except Exception:
        return None


def payload_cpu_count(payload):
    """Number of /cpus nodes in the payload's embedded ADT, or None."""
    if adtlib is None:
        return None
    try:
        adt_off, adt_size = struct.unpack_from('<QQ', payload, 0x20)
        root, _ = adtlib.parse(payload[adt_off:adt_off + adt_size])
        cpus = None

        def walk(n):
            nonlocal cpus
            if n.name == 'cpus':
                cpus = n
                return
            for c in n.children:
                walk(c)
        walk(root)
        if cpus is None:
            return None
        return len([c for c in cpus.children if c.name.startswith('cpu')])
    except Exception:
        return None


def macho_symbol(kernel_path, want):
    """Return the n_value of a symbol from LC_SYMTAB (no llvm-nm needed)."""
    buf = open(kernel_path, 'rb').read()
    magic, _, _, _, ncmds, _, _, _ = struct.unpack_from('<8I', buf, 0)
    if magic != 0xfeedfacf:
        raise SystemExit(f'{kernel_path}: not a 64-bit Mach-O')
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', buf, off)
        if cmd == 0x2:		# LC_SYMTAB
            symoff, nsyms, stroff, _ = struct.unpack_from('<4I', buf, off + 8)
            for i in range(nsyms):
                strx, _, _, _, nval = struct.unpack_from('<IBBHQ', buf, symoff + 16 * i)
                end = buf.index(b'\0', stroff + strx)
                if buf[stroff + strx:end].decode('latin1') == want:
                    return nval
        off += size
    raise SystemExit(f'{kernel_path}: symbol {want} not found')


def payload_data(payload, va, size):
    """Read initialized segment bytes by VA (the payload has no slide)."""
    nsegs = struct.unpack_from('<I', payload, 12)[0]
    for i in range(nsegs):
        vmaddr, _, foff, fsize = struct.unpack_from('<4Q', payload, 0x2a8 + 32 * i)
        if vmaddr <= va and va + size <= vmaddr + fsize:
            offset = foff + va - vmaddr
            return payload[offset:offset + size]
    raise ValueError(f'VA {va:#x}+{size:#x} not in initialized payload segments')


def build_image(payload):
    """Return (phys_base, ram_image, boot_args_pa, entry_pa)."""
    magic, ver, nsegs = struct.unpack_from('<8sII', payload, 0)
    assert magic == b'SWEETXNU' and ver == 1, 'not a SWEETXNU v1 payload'
    virt_base, entry_va, adt_off, adt_size, kernel_end, phys_base, mem_size = \
        struct.unpack_from('<7Q', payload, 0x10)
    cmdline = payload[0x48:0x48 + BOOT_LINE_LENGTH]
    delta = phys_base - virt_base	# negative in Python, wraps in C
    adt_pa = kernel_end + delta
    ba_pa = (adt_pa + adt_size + PAGE - 1) & ~(PAGE - 1)
    top = ba_pa + PAGE
    img = bytearray(top - phys_base)
    for i in range(nsegs):
        vmaddr, vmsize, foff, fsize = struct.unpack_from('<4Q', payload, 0x2a8 + 32 * i)
        o = vmaddr + delta - phys_base
        img[o:o + fsize] = payload[foff:foff + fsize]
    img[adt_pa - phys_base:adt_pa - phys_base + adt_size] = payload[adt_off:adt_off + adt_size]
    ba = struct.pack('<HH4x4Q6QI4xQI', 2, 2, virt_base, phys_base, mem_size, top,
                     FB_BASE, 1, FB_STRIDE, FB_W, FB_H, 32, 0, adt_pa - delta, adt_size)
    ba += cmdline + b'\0' * 4 + struct.pack('<QQ', 0, mem_size)
    assert len(ba) == 736
    img[ba_pa - phys_base:ba_pa - phys_base + len(ba)] = ba

    # shim-a10/loader.c: write_sweet_holes(), read back by
    # arm_vm_init.c:sweet_mem4g_init() at topOfKernelData - 0x2000.
    ranges = [x for r in HOLES for x in r]
    holes = struct.pack('<8sII32Q', b'SWHOLES1', len(HOLES), 0,
                        *(ranges + [0] * (32 - len(ranges))))
    off = ba_pa - phys_base + 0x2000
    img[off:off + len(holes)] = holes
    return phys_base, bytes(img), ba_pa, entry_va + delta


def stub(ba_pa, entry_pa):
    # ldr x0, =ba ; ldr x1, =entry ; br x1 ; nop ; .quad ba ; .quad entry
    return struct.pack('<4I2Q', 0x58000080, 0x580000a1, 0xd61f0020, 0xd503201f,
                       ba_pa, entry_pa)


def write_png(path, raw):
    rows = []
    for y in range(FB_H):
        line = raw[y * FB_STRIDE:(y + 1) * FB_STRIDE]
        rgb = bytearray(FB_W * 3)	# a8r8g8b8 little endian = B G R A
        rgb[0::3], rgb[1::3], rgb[2::3] = line[2::4], line[1::4], line[0::4]
        rows.append(b'\0' + bytes(rgb))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', FB_W, FB_H, 8, 2, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress(b''.join(rows), 6)) + chunk(b'IEND', b'')
    open(path, 'wb').write(png)


def decode_screen(raw, font):
    """Exact glyph matching for sweet_early.c's 2x, white-on-black fbcon."""
    glyphs = {font[c * 16:(c + 1) * 16]: chr(c) for c in range(32, 127)}
    rows, unknown = [], 0
    for row in range(ROWS):
        chars = []
        for col in range(COLS):
            glyph = bytearray(16)
            for y in range(16):
                offset = (row * 32 + y * 2) * FB_STRIDE + col * 16 * 4
                for x in range(8):
                    if raw[offset + x * 8:offset + x * 8 + 4] == b'\xff' * 4:
                        glyph[y] |= 1 << x
            key = bytes(glyph)
            char = glyphs.get(key, '?')
            unknown += key not in glyphs
            chars.append(char)
        rows.append(''.join(chars).rstrip())
    return '\n'.join(rows).rstrip() + '\n', unknown


def screen_result(screen, unknown):
    if 'panic(cpu ' in screen or 'SWEET EARLY PANIC:' in screen:
        status = 'panic'
    elif unknown:
        status = 'incomplete_decode'
    elif screen.strip():
        status = 'no_panic_observed'
    else:
        status = 'blank_screen'
    return {'status': status, 'unknown_glyphs': unknown, 'snapshot_only': True}


def qmp(port, *cmds, pmemsave=None):
    """Run QEMU human-monitor commands over QMP (TCP on every host)."""
    s = socket.create_connection(('127.0.0.1', port), timeout=10)
    f = s.makefile('rw')

    def call(execute, **args):
        f.write(json.dumps({'execute': execute, 'arguments': args}) + '\n')
        f.flush()
        while True:
            line = f.readline()
            if not line:
                raise RuntimeError('QMP closed')
            r = json.loads(line)
            if 'return' in r or 'error' in r:
                return r

    f.readline()		# greeting
    call('qmp_capabilities')
    out = []
    for c in cmds:
        r = call('human-monitor-command', **{'command-line': c})
        if 'error' in r:
            print(f'qmp {c!r}: {r["error"]}', file=sys.stderr)
        out.append(r.get('return', ''))
    saves = []
    if pmemsave:
        saves = pmemsave if isinstance(pmemsave, list) else [pmemsave]
    for val, size, filename in saves:
        r = call('pmemsave', val=val, size=size, filename=filename)
        if 'error' in r:
            print(f'qmp pmemsave {filename}: {r["error"]}', file=sys.stderr)
    s.close()
    return out


# struct embedded_panic_header: 4+4+4+8+6*4+8+32+32+37+8, __packed.
PANIC_HEADER_SIZE = 161
PANIC_MAGIC = 0x46554E4B	# 'FUNK'
PANIC_LOG_OFFSET = 20
PANIC_OTHER_OFFSET = 36


def extract_paniclog(bin_path, txt_path):
    """Turn the embedded panic buffer into text.

    On a clean boot the header stays zero: pe_init bzeroes the region and
    debug_log_init starts the panic buffer right after the header, but normal
    kprintf output goes to the console ring (sweetlog), not here.  After a
    panic the header carries FUNK plus explicit panic/other log offsets.
    """
    data = open(bin_path, 'rb').read()
    if len(data) < PANIC_HEADER_SIZE:
        return None
    magic, = struct.unpack_from('<I', data, 0)
    if magic == PANIC_MAGIC:
        off, ln = struct.unpack_from('<II', data, PANIC_LOG_OFFSET)
        ooff, oln = struct.unpack_from('<II', data, PANIC_OTHER_OFFSET)
        chunks = []
        if 0 < ln and off + ln <= len(data):
            chunks.append(data[off:off + ln])
        if 0 < oln and ooff + oln <= len(data):
            chunks.append(data[ooff:ooff + oln])
        text = b'\n'.join(chunks) if chunks else data[PANIC_HEADER_SIZE:]
    else:
        text = data[PANIC_HEADER_SIZE:]
    text = text.rstrip(b'\0')
    txt = text.decode('latin1').replace('\r\n', '\n')
    open(txt_path, 'w', encoding='latin1', newline='\n').write(txt)
    return txt


SWEETLOG_SIZE = 4 << 20


def extract_sweetlog(bin_path, pos_path, txt_path):
    """Reconstruct bsd/dev/sweet_ufs.c's 4 MiB console ring.

    The ring is indexed by a monotonic byte counter (sweet_log_total), so
    the valid text is [total % size, ...) when total exceeds the ring.
    A short pmemsave means the ring PA was not backed by guest RAM and the
    text would be nonsense, so reject it instead of reporting a partial log.
    """
    data = open(bin_path, 'rb').read()
    if len(data) != SWEETLOG_SIZE:
        print(f'sweetlog: short dump {len(data)} != {SWEETLOG_SIZE}',
              file=sys.stderr)
        return None
    total = 0
    if os.path.exists(pos_path):
        raw = open(pos_path, 'rb').read(8)
        if len(raw) == 8:
            total, = struct.unpack('<Q', raw)
    if total == 0 or total > (1 << 40):
        # Counter not initialized (or nonsense): fall back to the raw ring,
        # which still shows recent text after the leading zeros.
        text = data.rstrip(b'\0')
    elif total <= len(data):
        text = data[:total]
    else:
        start = total % len(data)
        text = data[start:] + data[:start]
    txt = text.decode('latin1').replace('\r\n', '\n')
    open(txt_path, 'w', encoding='latin1', newline='\n').write(txt)
    return txt


def stream_serial_file(serial_path, file_pos, out_stream=sys.stdout):
    if not os.path.exists(serial_path):
        return file_pos
    try:
        with open(serial_path, 'r', errors='replace') as f:
            f.seek(file_pos)
            data = f.read()
            if data:
                out_stream.write(data)
                out_stream.flush()
                return f.tell()
    except Exception:
        pass
    return file_pos


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main():
    ap = argparse.ArgumentParser(
        description="Boot an A10 SWEETXNU payload in QEMU's virt board.",
        epilog="Examples:\n"
               "  qemu-a10.py payload.bin out/ --kernel kernel.macho --live-serial\n"
               "  qemu-a10.py --check-env\n",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('payload', nargs='?')
    ap.add_argument('outdir', nargs='?')
    ap.add_argument('--secs', type=float, default=25)
    ap.add_argument('--gdb', action='store_true')
    ap.add_argument('--hmp', action='append', default=[])
    ap.add_argument('--cpu', default='cortex-a53')
    ap.add_argument('--smp', type=int, default=1)
    ap.add_argument('--tb-size', type=int, default=128,
                    help='TCG JIT buffer in MiB (default 128; QEMU\'s 888 MiB '
                         'default can exhaust host commit)')
    ap.add_argument('--share-ram', action='store_true',
                    help='use a share=on memory-backend-ram via -numa; on '
                         'Windows this can fit a larger guest when the default '
                         'anonymous RAM backend cannot be committed')
    ap.add_argument('--ram-mb', type=int,
                    help='override QEMU -m in MiB; the default rounds the '
                         'A10 window + framebuffer up to whole GiB, but the '
                         'minimum 2757M is enough and leaves more host commit')
    ap.add_argument('--force-low-mem', action='store_true',
                    help='run even when the host commit check says it will fail')
    ap.add_argument('--kernel')
    ap.add_argument('--fail-on-panic', action='store_true')
    ap.add_argument('--live-serial', action='store_true')
    ap.add_argument('--check-env', action='store_true')
    a = ap.parse_args()

    qemu = find_qemu()
    if a.check_env:
        print(f'qemu: {qemu or "NOT FOUND"}')
        if qemu:
            print(subprocess.check_output([qemu, '--version'], text=True).splitlines()[0])
        print(f'fb: {FB_W}x{FB_H} stride {FB_STRIDE}, rows {ROWS}, cols {COLS}')
        avail = host_commit_available()
        if avail is not None:
            print(f'host commit available: {avail / (1 << 30):.2f} GiB')
        return 0 if qemu else 1
    if not qemu:
        print('[!] qemu-system-aarch64 not found', file=sys.stderr)
        return 1
    if not a.payload or not a.outdir:
        ap.error('payload and outdir are required unless --check-env is specified')
    if a.fail_on_panic and not a.kernel:
        ap.error('--fail-on-panic requires --kernel')
    if a.tb_size < 8:
        ap.error('--tb-size must be at least 8 MiB')
    if a.smp < 1:
        ap.error('--smp must be at least 1')

    payload = open(a.payload, 'rb').read()
    cpu_count = payload_cpu_count(payload)
    if cpu_count is not None and a.smp > cpu_count:
        ap.error(f'--smp {a.smp} exceeds the {cpu_count} CPU nodes in the '
                 f'payload ADT')
    font = None
    if a.kernel:
        font_va = macho_symbol(a.kernel, '_iso_font')
        font = payload_data(payload, font_va, 256 * 16)
    os.makedirs(a.outdir, exist_ok=True)
    out = os.path.abspath(a.outdir).replace('\\', '/')

    phys_base, img, ba_pa, entry_pa = build_image(payload)

    # Cover kernel, panic log and framebuffer; the A10 window ends at
    # 0xEC465000, i.e. 2757 MiB above QEMU virt's 0x40000000 RAM base.
    end = max(phys_base + struct.unpack_from('<Q', payload, 0x40)[0],
              FB_BASE + FB_STRIDE * FB_H)
    need_mib = -(-(end - 0x40000000) // (1 << 20))
    ram_mib = a.ram_mb if a.ram_mb else max(3072, need_mib)
    if ram_mib < need_mib:
        ap.error(f'--ram-mb {ram_mib} does not cover the A10 window '
                 f'(need {need_mib} MiB)')

    need = ram_mib * (1 << 20) + a.tb_size * (1 << 20)
    avail = host_commit_available()
    if avail is not None:
        print(f'host commit: {avail / (1 << 30):.2f} GiB available, '
              f'need ~{need / (1 << 30):.2f} GiB '
              f'(guest {ram_mib}M + JIT {a.tb_size}M)', file=sys.stderr)
        if avail < need + (64 << 20) and not a.force_low_mem:
            print('[!] not enough host commit for full-RAM QEMU.  Free RAM or '
                  'enlarge the pagefile; do not shrink mem_size.', file=sys.stderr)
            print('    use --force-low-mem to try anyway.', file=sys.stderr)
            return 4

    open(f'{out}/ram.bin', 'wb').write(img)
    open(f'{out}/stub.bin', 'wb').write(stub(ba_pa, entry_pa))
    print(f'phys_base={phys_base:#x} boot_args={ba_pa:#x} entry={entry_pa:#x} '
          f'image={len(img):#x}', file=sys.stderr)

    saves = [
        (FB_BASE, FB_STRIDE * FB_H, f'{out}/fb.raw'),
        (PRAM_BASE, PRAM_SIZE, f'{out}/paniclog.bin'),
    ]
    have_sweetlog = False
    if a.kernel:
        # The in-kernel console ring is static BSS; its PA is the symbol VA
        # minus the kernel's fixed virt/phys offset (the payload has no slide).
        try:
            virt_base, = struct.unpack_from('<Q', payload, 0x10)
            ring_va = macho_symbol(a.kernel, '_sweet_log_ring')
            total_va = macho_symbol(a.kernel, '_sweet_log_total')
            saves.append((phys_base + ring_va - virt_base, SWEETLOG_SIZE,
                          f'{out}/sweetlog.bin'))
            saves.append((phys_base + total_va - virt_base, 8,
                          f'{out}/sweetlog.pos'))
            have_sweetlog = True
        except (Exception, SystemExit) as e:
            print(f'sweetlog dump unavailable: {e}', file=sys.stderr)

    port = free_port()
    cmd = [qemu, '-M', 'virt,gic-version=2', '-cpu', a.cpu, '-smp', str(a.smp),
           '-accel', f'tcg,tb-size={a.tb_size}',
           '-m', f'{ram_mib}M']
    if a.share_ram:
        # QEMU's default anonymous RAM backend can fail to commit on a
        # loaded Windows host even when a file-backed/shared mapping would
        # fit.  This keeps the guest size unchanged; it only changes how
        # QEMU asks the host for the pages.
        cmd += ['-object', f'memory-backend-ram,id=ram,size={ram_mib}M,'
                           f'share=on,prealloc=off',
                '-numa', 'node,memdev=ram']
    cmd += ['-nographic',
           '-serial', f'file:{out}/serial.txt',
           '-qmp', f'tcp:127.0.0.1:{port},server=on,wait=off',
           '-d', 'int,guest_errors,unimp', '-D', f'{out}/qemu.log', '-no-reboot',
           '-device', f'loader,file={out}/ram.bin,addr={phys_base:#x},force-raw=on',
           '-device', f'loader,file={out}/stub.bin,addr={STUB_PA:#x},force-raw=on',
           '-device', f'loader,addr={STUB_PA:#x},cpu-num=0']
    if a.gdb:
        cmd += ['-S', '-gdb', 'tcp::1234']

    p = None
    serial_file = f'{out}/serial.txt'
    serial_pos = 0
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
        if a.gdb:
            print('gdb stub on :1234', file=sys.stderr)
            p.wait()
            return 0

        t0 = time.time()
        while p.poll() is None and time.time() - t0 < a.secs:
            if a.live_serial:
                serial_pos = stream_serial_file(serial_file, serial_pos)
            time.sleep(0.2)
        if a.live_serial:
            stream_serial_file(serial_file, serial_pos)

        result = {'status': 'qemu_exited', 'qemu_returncode': p.returncode}
        if p.poll() is None:
            _, regs, *extra = qmp(port, 'stop', 'info registers', *a.hmp,
                                  pmemsave=saves)
            open(f'{out}/regs.txt', 'w').write(
                regs + ''.join(f'\n(qemu) {c}\n{r}' for c, r in zip(a.hmp, extra)))
            p.kill()
            p.wait()
            logtxt = extract_paniclog(f'{out}/paniclog.bin',
                                      f'{out}/paniclog.txt')
            ringtxt = None
            if have_sweetlog:
                ringtxt = extract_sweetlog(f'{out}/sweetlog.bin',
                                           f'{out}/sweetlog.pos',
                                           f'{out}/sweetlog.txt')
            raw = open(f'{out}/fb.raw', 'rb').read()
            expected_fb = FB_STRIDE * FB_H
            if len(raw) != expected_fb:
                result = {'status': 'dump_failed',
                          'dump_error': f'fb.raw {len(raw)} != {expected_fb}'}
                print(f'[!] short framebuffer dump: {len(raw)} != {expected_fb}',
                      file=sys.stderr)
            else:
                write_png(f'{out}/fb.png', raw)
                result = {'status': 'not_decoded'}
                if font is not None:
                    screen, unknown = decode_screen(raw, font)
                    open(f'{out}/fb.txt', 'w').write(screen)
                    result = screen_result(screen, unknown)
            if logtxt is not None:
                result['paniclog_lines'] = len(logtxt.splitlines())
            if ringtxt is not None:
                result['sweetlog_lines'] = len(ringtxt.splitlines())
                if 'Darwin Kernel' not in ringtxt:
                    print('sweetlog: kernel banner missing; check the ring PA',
                          file=sys.stderr)
                    result['sweetlog_banner'] = False
            elif have_sweetlog:
                result['sweetlog_error'] = True
            os.unlink(f'{out}/fb.raw')
        else:
            print(f'qemu exited early: {p.returncode}', file=sys.stderr)

        open(f'{out}/result.json', 'w').write(json.dumps(result, indent=2) + '\n')
        print(json.dumps(result), file=sys.stderr)
        print(f'{out}/fb.png  {out}/regs.txt  {out}/qemu.log', file=sys.stderr)
        print(f'{out}/paniclog.txt  {out}/sweetlog.txt', file=sys.stderr)
        if a.fail_on_panic and result['status'] == 'panic':
            return 2
        if a.fail_on_panic and result['status'] in ('incomplete_decode', 'blank_screen'):
            return 3
        if result['status'] == 'qemu_exited':
            return 1
        if result['status'] == 'dump_failed':
            return 1
        return 0
    except KeyboardInterrupt:
        print('\n[!] Interrupted, stopping QEMU...', file=sys.stderr)
        if p and p.poll() is None:
            p.kill()
            p.wait()
        return 130
    finally:
        ram_file = f'{out}/ram.bin'
        if os.path.exists(ram_file):
            try:
                os.unlink(ram_file)
            except Exception:
                pass


if __name__ == '__main__':
    sys.exit(main())
