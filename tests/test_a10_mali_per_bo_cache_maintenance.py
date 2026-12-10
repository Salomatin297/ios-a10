#!/usr/bin/env python3
"""Offline contract + boundary tests for scratch patch 0176 (no XNU/Mali needed)."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
XNU_PATCH = ROOT / "xnu" / "patches" / "0176-a10-mali-per-bo-cache-maintenance.patch"
SWEET_DRM_PAN = ROOT / "sweetgl" / "sweet_drm_pan.c"


def function_source(text, name, path=None):
    start = text.index(name + "(")
    # Find the opening brace after the parameter list, then match braces.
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


def mali_bos_retain_model(fBOs, scalar_handles, nbo):
    """Line-for-line boundary model of mali_bos_retain(); no CPU/Mali access."""
    if nbo == 0:
        return None
    assert fBOs is not None
    assert scalar_handles is not None
    bos = [None] * nbo                         # bzero(IOMallocData(...))
    fBO_count = len(fBOs)
    for i in range(nbo):
        raw_handle = scalar_handles[i]         # original uint64_t, no truncation
        if raw_handle == 0 or raw_handle > fBO_count:
            continue
        handle = int(raw_handle)               # safe only after range checks
        obj = fBOs[handle - 1]                 # handle - 1 only for valid handles
        if not isinstance(obj, BO):            # OSDynamicCast(SweetMaliBO, obj)
            continue
        obj.retain()
        bos[i] = obj
    return bos


def mali_release_bos_model(bos, nbo):
    """Release exactly retained slots, then release/free the pointer array itself."""
    if bos is None:
        return
    for i in range(nbo):
        if bos[i] is not None:
            bos[i].release()
    # IOFreeData(bos, nbo * sizeof(*bos)); no BO release for NULL slots.


class SourceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pan = SWEET_DRM_PAN.read_text(encoding="utf-8")
        cls.xnu = XNU_PATCH.read_text(encoding="utf-8")
        cls.submit_async = function_source(cls.pan, "submit_async", SWEET_DRM_PAN)
        cls.submit = function_source(cls.pan, "submit", SWEET_DRM_PAN)
        # function_source('submit') finds submit_async's name containing submit? It
        # starts at the first occurrence, which can be the submit_async call. Find
        # the actual definition immediately following the async function instead.
        async_end = cls.pan.index(cls.submit_async) + len(cls.submit_async)
        cls.submit = function_source(cls.pan[async_end:], "submit", SWEET_DRM_PAN)

    def test_submit_async_forwards_handles_as_structure(self):
        # 0177 moved the handle array out of the scalar stream: an
        # io_scalar_inband64_t holds only 16 entries, so 14+ BO jobs failed
        # with 0xfffffecd before reaching SweetMali.
        s = self.submit_async
        self.assertIn("uint32_t bo_handle_count = s->bo_handle_count;", s)
        self.assertIn("uint64_t in[3];", s)
        self.assertIn("uint64_t handles[SWEETGL_MAX_BOS];", s)
        self.assertIn("in[2] = bo_handle_count;", s)
        self.assertIn("handles[i] = h != NULL ? h[i] : 0;", s)
        self.assertIn("for (uint32_t i = 0; i < bo_handle_count; i++)", s)
        self.assertIn("IOConnectCallMethod(conn, SEL_SUBMIT_ASYNC, in, 3,", s)
        self.assertIn(
            "(size_t)bo_handle_count * sizeof(handles[0]), out, &n, NULL, NULL);", s)
        self.assertNotIn("malloc(", s)

    def test_sync_submit_forwards_handles_as_structure(self):
        s = self.submit
        self.assertIn("uint32_t bo_handle_count = s->bo_handle_count;", s)
        self.assertIn("uint64_t in[3];", s)
        self.assertIn("uint64_t handles[SWEETGL_MAX_BOS];", s)
        self.assertIn("in[2] = bo_handle_count;", s)
        self.assertIn("handles[i] = h != NULL ? h[i] : 0;", s)
        self.assertIn("for (uint32_t i = 0; i < bo_handle_count; i++)", s)
        self.assertIn("IOConnectCallMethod(conn, SEL_SUBMIT, in, 3,", s)
        self.assertIn(
            "(size_t)bo_handle_count * sizeof(handles[0]), out, &n, NULL, NULL);", s)
        self.assertNotIn("malloc(", s)

    def test_scalar_stream_layout_and_zero_count_shape(self):
        # [jc, requirements, bo_handle_count]; handles go through
        # structureInput, and zero BOs passes a NULL structure of size 0.
        for s in (self.submit_async, self.submit):
            self.assertIn("in[0] = s->jc;", s)
            self.assertIn("in[1] = s->requirements;", s)
            self.assertIn("in[2] = bo_handle_count;", s)
            self.assertIn("bo_handle_count != 0 ? handles : NULL,", s)

    def test_kernel_validates_before_getObject_and_dynamic_cast(self):
        s = self.xnu
        body = s[s.index("mali_bos_retain(OSArray *fBOs"):s.index("/* GPU-map md")]
        self.assertIn("if (nbo == 0)", body)
        self.assertIn("raw_handle == 0 || raw_handle > fBO_count", body)
        self.assertIn("OSDynamicCast(SweetMaliBO, obj)", body)
        self.assertIn("bo->retain();", body)
        self.assertIn("bos[i] = bo;", body)
        check_pos = body.index("if (raw_handle == 0 || raw_handle > fBO_count)")
        object_pos = body.index("fBOs->getObject(handle - 1)")
        cast_pos = body.index("OSDynamicCast(SweetMaliBO, obj)")
        retain_pos = body.index("bo->retain();")
        self.assertLess(check_pos, object_pos)
        self.assertLess(object_pos, cast_pos)
        self.assertLess(cast_pos, retain_pos)
        self.assertNotIn("+extern \"C\" void FlushPoC_Dcache(void);", s)
        self.assertNotIn("+FlushPoC_Dcache();", s)

    def test_per_bo_region_flush_before_and_after_js_command_next(self):
        s = self.xnu
        added = "\n".join(
            line[1:] for line in s.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )
        flush = "mali_flush_bos(bos, nbo);"
        trigger = "wr(g_gpu, JS(js, JS_COMMAND_NEXT), 1);"
        first_flush = added.index(flush)
        trigger_pos = added.index(trigger)
        second_flush = added.index(flush, first_flush + len(flush))
        self.assertLess(first_flush, trigger_pos)
        self.assertLess(trigger_pos, second_flush)
        self.assertNotIn("+FlushPoC_Dcache();", s)
        # Select the definition by its following opening brace, not the forward declaration.
        def_pos = added.index("mali_flush_bos(SweetMaliBO **bos, uint32_t nbo)\n{")
        helper = added[def_pos:added.index("mali_release_bos", def_pos)]
        self.assertIn("FlushPoC_DcacheRegion(va, (size_t)bo->size);", helper)
        self.assertIn("buffer->getBytesNoCopy();", helper)
        self.assertIn("map->getVirtualAddress();", helper)
        self.assertIn("bo->md->map(kIOMapWriteCombineCache);", helper)
        actual = "\n".join(line for line in helper.splitlines() if "/*" not in line)
        self.assertNotIn("bo->gpuVA", actual)

    def test_sync_async_and_queue_release_paths(self):
        s = self.xnu
        sync = s[s.index("case 13:"):s.index("case 17:")]
        async_job = s[s.index("case 17:"):]
        self.assertIn("mali_bos_retain(fBOs, in + 3, bo_handle_count);", sync)
        self.assertIn("mali_bos_retain(fBOs, in + 3, bo_handle_count);", async_job)
        self.assertIn("gpu_run(fVM, in[0], (uint32_t)in[1], &status, &us,", sync)
        self.assertIn("bos, bo_handle_count);", sync)
        self.assertIn("mali_release_bos(bos, bo_handle_count);", sync)
        self.assertIn("mali_queue_submit(fVM, in[0], (uint32_t)in[1], bos,", async_job)
        self.assertIn("bo_handle_count);", async_job)
        self.assertIn("mali_release_bos(bos, bo_handle_count);", async_job)  # seq==0 rollback
        self.assertIn("mali_release_bos(bos, nbo);", s)                  # worker completion
        self.assertIn("g_q[slot].bos = bos;", s)
        self.assertIn("g_q[slot].nbo = nbo;", s)


class BoundaryLifetimeTests(unittest.TestCase):
    def test_nbo_zero(self):
        a, b = BO("a"), BO("b")
        bos = mali_bos_retain_model([a, b], [1, 2], 0)
        mali_release_bos_model(bos, 0)
        self.assertIsNone(bos)
        self.assertEqual(a.retain_count, 0)
        self.assertEqual(b.retain_count, 0)
        self.assertEqual(a.released_total, 0)
        self.assertEqual(b.released_total, 0)

    def test_invalid_handle_zero(self):
        a = BO("a")
        bos = mali_bos_retain_model([a], [0], 1)
        mali_release_bos_model(bos, 1)
        self.assertEqual(bos, [None])
        self.assertEqual(a.retain_count, 0)
        self.assertEqual(a.retained_total, 0)
        self.assertEqual(a.released_total, 0)

    def test_out_of_range_handles_and_truncation_traps(self):
        a = BO("a")
        invalid = [
            2,                         # fBOs->getCount() + 1
            3, len([a]) + 1,
            0x100000001,               # would truncate to valid handle 1 in u32
            0x100000000,               # would truncate to invalid handle 0 in u32
            (1 << 32) - 1,             # UINT32_MAX, e.g. -1 read as unsigned u32
            (1 << 64) - 1,             # UINT64_MAX; never truncated to handle 1
        ]
        for handle in invalid:
            with self.subTest(handle=handle):
                bos = mali_bos_retain_model([a], [handle], 1)
                mali_release_bos_model(bos, 1)
                self.assertEqual(bos, [None])
        self.assertEqual(a.retain_count, 0)
        self.assertEqual(a.retained_total, 0)
        self.assertEqual(a.released_total, 0)

    def test_freed_slot_and_wrong_dynamic_cast_type(self):
        a = BO("a")
        for obj in (None, FreedSlot(), WrongType()):
            with self.subTest(obj=obj):
                bos = mali_bos_retain_model([obj], [1], 1)
                mali_release_bos_model(bos, 1)
                self.assertEqual(bos, [None])
        self.assertEqual(a.retain_count, 0)

    def test_mixed_invalid_and_valid_entries_balanced_retain_release(self):
        a, b = BO("a"), BO("b")
        fBOs = [a, None, WrongType(), b, FreedSlot()]
        handles = [0, 1, 1, 2, 3, 4, 4, 5, 6, len(fBOs) + 1, 0x100000001]
        nbo = len(handles)
        bos = mali_bos_retain_model(fBOs, handles, nbo)
        self.assertIsNotNone(bos)
        valid_occurrences = [a, a, b, b]   # a=1 twice; b=4 twice; duplicates retained separately
        self.assertEqual([x for x in bos if x is not None], valid_occurrences)
        self.assertEqual(a.retain_count, 2)
        self.assertEqual(b.retain_count, 2)
        mali_release_bos_model(bos, nbo)
        self.assertEqual(a.retain_count, 0)
        self.assertEqual(b.retain_count, 0)
        self.assertEqual(a.retained_total, a.released_total)
        self.assertEqual(b.retained_total, b.released_total)
        self.assertEqual(a.released_total, 2)
        self.assertEqual(b.released_total, 2)

    def test_queue_release_called_on_success_error_and_seq_zero(self):
        # Structural check supplements the model: actual GPU success/failure does
        # not change per-job retain/release ownership in SweetMaliQueue.
        patch = XNU_PATCH.read_text(encoding="utf-8")
        worker = patch[patch.index("mali_queue_worker"):patch.index("mali_queue_submit")]
        self.assertIn("mali_release_bos(bos, nbo);", worker)
        self.assertNotIn("if (r == kIOReturnSuccess)\n+\t\tmali_release_bos", worker)
        async_job = patch[patch.index("case 17:"):]
        self.assertIn("if (seq == 0) {\n+\t\t\tmali_release_bos(bos, bo_handle_count);", async_job)


if __name__ == "__main__":
    unittest.main(verbosity=2)
