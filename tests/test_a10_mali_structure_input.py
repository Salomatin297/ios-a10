#!/usr/bin/env python3
"""Offline contract + boundary tests for scratch patch 0177.

0177 replaces the 3 + N scalar submit ABI (io_scalar_inband64_t holds 16
entries, so N >= 14 failed with 0xfffffecd) with:

  scalars:  [jc, requirements, bo_handle_count]
  struct:   uint64_t bo_handles[bo_handle_count]     (<= 256 entries)

It also caches the kernel IOMemoryMap in SweetMaliBO and waits for the Mali
job queue before AppleCLCD::present() copies a surface.
"""

from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
XNU_PATCH = ROOT / "xnu" / "patches" / \
    "0177-a10-mali-structure-input-present-sync.patch"
SWEET_DRM_PAN = ROOT / "sweetgl" / "sweet_drm_pan.c"

MAX_BOS = 256
SCALAR_COUNT = 3


def function_source(text, name, path=None):
    start = text.index(name + "(")
    brace = text.index("{", start)
    depth = 0
    for i in range(brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise AssertionError("unterminated function %s in %s" % (name, path or name))


def added_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def pack_submit(jc, requirements, handles):
    """Userland side of the 0177 ABI: 3 scalars plus an 8-byte handle array."""
    if len(handles) > MAX_BOS:
        raise ValueError("too many BOs")
    scalars = [jc, requirements, len(handles)]
    blob = b"".join(struct.pack("<Q", h) for h in handles)
    return scalars, blob


def parse_submit(scalars, blob, limit=MAX_BOS):
    """Kernel side of the 0177 ABI; None means kIOReturnBadArgument."""
    if len(scalars) < SCALAR_COUNT:
        return None
    count = scalars[2]
    if count > limit:
        return None
    need = count * 8
    if count == 0:
        return []
    if blob is None or len(blob) < need:
        return None
    return list(struct.unpack_from("<%dQ" % count, blob, 0))


class BO:
    def __init__(self, name):
        self.name = name
        self.retain_count = 0
        self.retained_total = 0
        self.released_total = 0

    def retain(self):
        self.retain_count += 1
        self.retained_total += 1

    def release(self):
        assert self.retain_count > 0, "release without retain: %s" % self.name
        self.retain_count -= 1
        self.released_total += 1

    def __repr__(self):
        return self.name


class FreedSlot:
    pass


class WrongType:
    pass


def mali_bos_retain_model(fBOs, handles, nbo):
    """Boundary model of mali_bos_retain() after 0177 (memcpy per entry)."""
    if nbo == 0:
        return None
    assert fBOs is not None
    assert handles is not None
    bos = [None] * nbo
    fBO_count = len(fBOs)
    for i in range(nbo):
        raw_handle = handles[i]
        if raw_handle == 0 or raw_handle > fBO_count:
            continue
        obj = fBOs[int(raw_handle) - 1]
        if not isinstance(obj, BO):
            continue
        obj.retain()
        bos[i] = obj
    return bos


def mali_release_bos_model(bos):
    if bos is None:
        return
    for bo in bos:
        if bo is not None:
            bo.release()


class UserlandABITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pan = SWEET_DRM_PAN.read_text(encoding="utf-8")
        cls.async_src = function_source(cls.pan, "submit_async", SWEET_DRM_PAN)
        async_end = cls.pan.index(cls.async_src) + len(cls.async_src)
        cls.submit_src = function_source(
            cls.pan[async_end:], "submit", SWEET_DRM_PAN)

    def test_submit_async_packs_handles_as_structure(self):
        s = self.async_src
        self.assertIn("uint64_t handles[SWEETGL_MAX_BOS];", s)
        self.assertIn("for (uint32_t i = 0; i < bo_handle_count; i++)", s)
        self.assertIn("handles[i] = h != NULL ? h[i] : 0;", s)
        self.assertIn("in[0] = s->jc;", s)
        self.assertIn("in[1] = s->requirements;", s)
        self.assertIn("in[2] = bo_handle_count;", s)
        self.assertIn(
            "IOConnectCallMethod(conn, SEL_SUBMIT_ASYNC, in, 3,", s)
        self.assertIn(
            "(size_t)bo_handle_count * sizeof(handles[0]), out, &n, NULL, NULL);",
            s)
        self.assertNotIn("IOConnectCallScalarMethod", s)
        self.assertNotIn("in[3 + i]", s)
        self.assertNotIn("nin = 3 + bo_handle_count", s)

    def test_sync_submit_packs_handles_as_structure(self):
        s = self.submit_src
        self.assertIn("uint64_t handles[SWEETGL_MAX_BOS];", s)
        self.assertIn("for (uint32_t i = 0; i < bo_handle_count; i++)", s)
        self.assertIn("handles[i] = h != NULL ? h[i] : 0;", s)
        self.assertIn("in[0] = s->jc;", s)
        self.assertIn("in[1] = s->requirements;", s)
        self.assertIn("in[2] = bo_handle_count;", s)
        self.assertIn("IOConnectCallMethod(conn, SEL_SUBMIT, in, 3,", s)
        self.assertIn(
            "(size_t)bo_handle_count * sizeof(handles[0]), out, &n, NULL, NULL);",
            s)
        self.assertNotIn("IOConnectCallScalarMethod", s)
        self.assertNotIn("in[3 + i]", s)
        self.assertNotIn("nin = 3 + bo_handle_count", s)

    def test_both_paths_reject_more_than_256_before_ioctl(self):
        for s in (self.async_src, self.submit_src):
            self.assertIn("SWEETGL_MAX_BOS", s)
            self.assertIn("return -EINVAL;", s)
            self.assertNotIn("malloc(", s)

    def test_limit_definition(self):
        self.assertIn("#define SWEETGL_MAX_BOS 256u", self.pan)
        self.assertEqual(MAX_BOS * 8, 2048)


class ABIValueTests(unittest.TestCase):
    def test_scalar_count_never_grows_with_bo_count(self):
        for count in (0, 1, 12, 13, 14, 15, 16, 17, 32, 64, 128, 256):
            scalars, blob = pack_submit(0x12340000, 1, list(range(count)))
            self.assertEqual(len(scalars), SCALAR_COUNT)
            self.assertEqual(len(blob), count * 8)
            self.assertEqual(parse_submit(scalars, blob), list(range(count)))
        # The old failure: 3 + 14 = 17 > io_scalar_inband64_t's 16 entries.
        self.assertGreater(3 + 14, 16)

    def test_32_and_64_handles_round_trip(self):
        for count in (32, 64):
            handles = [(i % 5) + 1 for i in range(count)]
            scalars, blob = pack_submit(0x80000000, 0, handles)
            self.assertEqual(parse_submit(scalars, blob), handles)
            self.assertLessEqual(len(blob), 2048)

    def test_257_rejected_by_userland_and_kernel(self):
        handles = list(range(257))
        with self.assertRaises(ValueError):
            pack_submit(0, 0, handles)
        scalars = [0, 0, 257]
        blob = b"\0" * (257 * 8)
        self.assertIsNone(parse_submit(scalars, blob))

    def test_short_or_missing_structure_rejected(self):
        handles = [1, 2, 3, 4]
        scalars, blob = pack_submit(0, 0, handles)
        self.assertIsNone(parse_submit(scalars, blob[:-1]))
        self.assertIsNone(parse_submit(scalars, None))
        self.assertEqual(parse_submit([0, 0, 0], None), [])

    def test_unaligned_structure_is_copied_before_use(self):
        handles = [1, 0, 3, 0x100000001, 2]
        scalars, blob = pack_submit(0, 0, handles)
        padded = b"\xaa" + blob
        raw = struct.unpack_from("<%dQ" % len(handles), padded, 1)
        self.assertEqual(list(raw), handles)
        self.assertEqual(parse_submit(scalars, padded[1:]), handles)


class KernelContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = XNU_PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)

    def test_kernel_max_matches_userland(self):
        self.assertIn("#define SWEET_MALI_MAX_BOS 256u", self.added)
        self.assertIn("in[2] > SWEET_MALI_MAX_BOS", self.added)
        self.assertNotIn("in[2] > (uint64_t)(nin - 3)", self.added)

    def test_kernel_reads_structure_input_and_descriptor(self):
        s = self.added
        self.assertIn("mali_submit_handles(IOExternalMethodArguments *args",
                       s)
        self.assertIn("args->structureInputSize < need", s)
        self.assertIn("args->structureInputDescriptor", s)
        self.assertIn("args->structureInputDescriptor->getLength() < need", s)
        self.assertIn("readBytes(0, copy, need)", s)
        self.assertIn("IOFreeData(hcopy", s)
        self.assertIn("mali_bos_retain(fBOs, handles,", s)
        self.assertNotIn("mali_bos_retain(fBOs, in + 3", s)

    def test_kernel_copies_unaligned_handles(self):
        s = self.added
        self.assertIn("mali_bos_retain(OSArray *fBOs, const void *handles", s)
        self.assertIn("memcpy(&raw_handle, (const uint8_t *)handles +", s)
        # The array pointer is no longer indexed as uint64_t; every entry is
        # copied into an aligned local first.
        self.assertNotIn("scalar_handles[i]", s)
        self.assertNotIn("mali_bos_retain(fBOs, in + 3", s)

    def test_32_and_64_handles_balanced_retain_release(self):
        for count in (32, 64):
            with self.subTest(count=count):
                fBOs = [BO("bo%d" % i) for i in range(count)]
                handles = [0] + list(range(1, count + 1))
                handles[3] = count + 1                 # out of range
                handles[5] = 0x100000001               # never truncates to 1
                nbo = len(handles)
                bos = mali_bos_retain_model(fBOs, handles, nbo)
                self.assertEqual(len(bos), nbo)
                valid = [bo for bo in bos if bo is not None]
                # Three slots are invalid on purpose: handle 0, count + 1
                # (out of range) and 0x100000001 (must not truncate to 1).
                self.assertEqual(len(valid), count - 2)
                self.assertNotIn(fBOs[2], valid)
                self.assertNotIn(fBOs[4], valid)
                for bo in fBOs:
                    if bo in valid:
                        self.assertEqual(bo.retain_count, 1)
                    else:
                        self.assertEqual(bo.retain_count, 0)
                mali_release_bos_model(bos)
                for bo in fBOs:
                    self.assertEqual(bo.retain_count, 0)
                    self.assertEqual(bo.retained_total, bo.released_total)

    def test_invalid_slots_are_not_retained(self):
        fBOs = [BO("a"), None, WrongType(), FreedSlot()]
        handles = [0, 1, 2, 3, 4, 5, 0x100000001]
        bos = mali_bos_retain_model(fBOs, handles, len(handles))
        self.assertEqual([b for b in bos if b is not None], [fBOs[0]])
        self.assertEqual(fBOs[0].retain_count, 1)
        mali_release_bos_model(bos)
        self.assertEqual(fBOs[0].retain_count, 0)


class MapCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = XNU_PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)

    def test_bo_has_cached_kernel_map(self):
        s = self.added
        self.assertIn("IOMemoryMap        *kernelMap;", s)
        self.assertIn("kernelMap = NULL", s)
        self.assertIn("OSSafeReleaseNULL(kernelMap)", s)
        self.assertIn("bo->kernelMap = md->map(kIOMapWriteCombineCache)", s)
        self.assertIn("bo->kernelMap->getVirtualAddress()", s)

    def test_flush_does_not_map_or_release_per_job(self):
        added = self.added
        self.assertIn("} else if (bo->kernelMap != NULL) {", added)
        self.assertIn(
            "va = (vm_offset_t)bo->kernelMap->getVirtualAddress();", added)
        self.assertNotIn("bo->md->map(", added)
        self.assertNotIn("map->release()", added)
        self.assertNotIn("IOMemoryMap *map = NULL", added)


class PresentSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = XNU_PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)

    def test_wait_idle_wrapper_exists_in_both_builds(self):
        s = self.added
        # One definition with a body for SWEET_GICV2 and one stub.
        self.assertEqual(s.count("sweet_mali_wait_idle(void)\n{"), 2)
        self.assertIn("if (g_ready && g_q_on)", s)
        # SweetFramebuffer.cpp declares it; the GICV2 build declares it too.
        self.assertEqual(
            s.count('extern "C" void sweet_mali_wait_idle(void);'), 2)

    def test_present_calls_wait_before_reading_surfaces(self):
        s = self.patch
        present = s[s.index("AppleCLCD::present(const uint8_t *rec)"):]
        wait = present.index("+\tsweet_mali_wait_idle();")
        # The frame logging is pre-existing context, so it has a leading
        # space, not '+'.
        frames = present.index(" \tif (sweet_fb_frames_logged < 8)")
        self.assertLess(wait, frames)

    def test_present_comment_names_the_race(self):
        s = self.added
        self.assertIn("half-drawn frame", s)
        self.assertIn("idle queue also makes the CPU copy coherent", s)


class EarlyFlushTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = XNU_PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)

    def test_early_framebuffer_flush_after_drawing(self):
        s = self.added
        self.assertIn("sweet_early_flush_px", s)
        self.assertIn("FlushPoC_DcacheRegion((vm_offset_t)start", s)
        self.assertIn("sweet_early_flush_px(EARLY_HEIGHT - 32, 32);", s)
        self.assertIn("sweet_early_flush(EARLY_ROWS - 2, 2);", s)
        self.assertIn("sweet_early_flush(0, EARLY_ROWS - 1);", s)
        self.assertIn("#include <arm/caches_internal.h>", s)

    def test_progress_blit_flushes_after_store(self):
        s = self.added
        self.assertIn("Boot-logo/progress rectangles", s)
        self.assertIn("FlushPoC_DcacheRegion((vm_offset_t)(vinfo.v_baseaddr +",
                       s)
        self.assertIn("(size_t)height * vinfo.v_rowbytes", s)

    def test_flush_is_after_marker_not_before(self):
        # The function signature is hunk-header context, so use the full
        # patch and check the added flush follows the drawn text.
        s = self.patch
        mark = s[s.index("sweet_early_mark(unsigned int stage"):]
        draw = mark.index(" \tsweet_early_putc('\\n');")
        flush = mark.index("+\tsweet_early_flush(0, EARLY_ROWS);")
        self.assertLess(draw, flush)


if __name__ == "__main__":
    unittest.main(verbosity=2)
