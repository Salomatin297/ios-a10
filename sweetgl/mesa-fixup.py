#!/usr/bin/env python3
# Mesa 26.2.4 fixes for sweetgl (Mali-G71 / panfrost on iOS, no DRM).
#
#   python3 mesa-fixup.py MESA_DIR
#
# There is no DRM on iOS: sweet_drm_pan.c stands in for the panfrost DRM
# driver over the SweetMali IOKit client. These are the places where Mesa
# would call the kernel directly:
#
#   pan_kmod.h     bo mmap -> the SweetMali mapping (made at bo creation)
#   pan_kmod.c     bo import size: lseek on a prime fd -> the shim's size
#   pan_bo.c       never munmap a SweetMali mapping (the kernel keeps it)
#   pan_device.c   tiler heap 128 -> 32 MiB (fits the phone, still plenty)
#   panfrost_kmod.c perf thread: no sched_setscheduler()/SCHED_FIFO on Darwin
#
# Idempotent: a second run reports "already applied" and changes nothing.
import sys, pathlib

def patch(path, old, new, note, marker=None):
    p = pathlib.Path(path)
    text = p.read_text()
    if (marker or new) in text:
        print("already applied: %s (%s)" % (p, note))
        return
    n = text.count(old)
    if n != 1:
        sys.exit("mesa-fixup: %s: %d matches for %r" % (p, n, note))
    p.write_text(text.replace(old, new))
    print("patched: %s (%s)" % (p, note))

def main():
    if len(sys.argv) != 2:
        sys.exit("usage: mesa-fixup.py MESA_DIR")
    m = pathlib.Path(sys.argv[1])

    # 1. pan_kmod.h: the two shim entry points and the bo mapping.
    patch(m / "src/panfrost/lib/kmod/pan_kmod.h",
"""struct pan_kmod_bo *pan_kmod_bo_import(struct pan_kmod_dev *dev, int fd);
""",
"""struct pan_kmod_bo *pan_kmod_bo_import(struct pan_kmod_dev *dev, int fd);

/* sweetgl: no DRM on iOS, the SweetMali emulation owns mappings and sizes. */
void *sweet_drm_bo_map(int fd, uint64_t offset);
uint64_t sweet_drm_prime_size(int fd);
""",
          "shim declarations")

    patch(m / "src/panfrost/lib/kmod/pan_kmod.h",
"""   host_addr =
      os_mmap(host_addr, bo->size, prot, flags, bo->dev->fd, mmap_offset);
   if (host_addr == MAP_FAILED)
      mesa_loge("mmap(..., size=%" PRIu64 ", prot=%d, flags=0x%x) failed: %s",
                bo->size, prot, flags, strerror(errno));
""",
"""   /* sweetgl: SweetMali made this mapping when the bo was created; hand
    * back the kernel's address. pan_bo.c never munmaps it for the same
    * reason.
    */
   (void)prot;
   (void)flags;
   host_addr = sweet_drm_bo_map(bo->dev->fd, (uint64_t)mmap_offset);
   if (host_addr == MAP_FAILED)
      mesa_loge("sweet_drm_bo_map(..., size=%" PRIu64 ") failed", bo->size);
""",
          "bo mmap")

    # 2. pan_kmod.c: the prime fd is a dup of /dev/null, so lseek says 0.
    patch(m / "src/panfrost/lib/kmod/pan_kmod.c",
"""      size_t size = lseek(fd, 0, SEEK_END);
      if (size == 0 || size == (size_t)-1) {
""",
"""      /* sweetgl: the prime fd is a dup of /dev/null; the shim knows the
       * kernel bo behind it and its size.
       */
      size_t size = sweet_drm_prime_size(fd);
      if (size == 0 || size == (size_t)-1) {
""",
          "prime size")

    # 3. pan_bo.c: unmapping would leave the kernel's mapping stale.
    patch(m / "src/gallium/drivers/panfrost/pan_bo.c",
"""static void
panfrost_bo_munmap(struct panfrost_bo *bo)
{
   PAN_TRACE_FUNC(PAN_TRACE_GL_BO);

   if (!bo->ptr.cpu)
      return;

   if (os_munmap((void *)(uintptr_t)bo->ptr.cpu, panfrost_bo_size(bo))) {
      mesa_loge("munmap failed: %s", strerror(errno));
      abort();
   }

   bo->ptr.cpu = NULL;
}
""",
"""static void
panfrost_bo_munmap(struct panfrost_bo *bo)
{
   PAN_TRACE_FUNC(PAN_TRACE_GL_BO);

   if (!bo->ptr.cpu)
      return;

   /* sweetgl: this is the SweetMali kernel client's mapping
    * (createMappingInTask), not an mmap of a drm fd. Unmapping it here
    * would leave the kernel's mapping stale when the bo comes back from
    * the cache. Forget the pointer, keep the mapping.
    */
   bo->ptr.cpu = NULL;
}
""",
          "no munmap")

    # 4. pan_device.c: 128 MiB is more than the phone needs to keep around.
    patch(m / "src/gallium/drivers/panfrost/pan_device.c",
"""         dev, 128 * 1024 * 1024, PAN_BO_INVISIBLE | PAN_BO_GROWABLE, "Tiler heap");
""",
"""         dev, 32 * 1024 * 1024, PAN_BO_INVISIBLE | PAN_BO_GROWABLE, "Tiler heap");
""",
          "tiler heap 32 MiB")

    # 5. panfrost_kmod.c: Darwin has no sched_setscheduler()/SCHED_FIFO.
    patch(m / "src/panfrost/lib/kmod/panfrost_kmod.c",
"""   struct panfrost_kmod_perf_session *session = data;
   const struct sched_param rt_params = {
      /* Do not use max priority to avoid starving migration and watchdog
       * threads.
       */
      .sched_priority = sched_get_priority_max(SCHED_FIFO) - 1,
   };
   /* This is best effort. If we can't make the thread RT because we don't
    * have CAP_SYS_NICE, we keep going.
    */
   int ret = sched_setscheduler(0, SCHED_FIFO, &rt_params);
   if (ret)
      mesa_logw("Can't make the perfcnt thread RT (err=%d)", errno);
""",
"""   struct panfrost_kmod_perf_session *session = data;
   /* sweetgl: Darwin has no sched_setscheduler()/SCHED_FIFO, and this
    * thread is never reached anyway (timerfd_create() fails on iOS).
    */
   int ret = 0;
""",
          "perf thread scheduling",
          marker="sweetgl: Darwin has no sched_setscheduler")

    # 6. sweetgl panel output: IOSurface pixels are strictly linear BGRA.
    # Never pick tiles, AFBC/AFRC or another modifier for render targets or
    # imported IOSurfaces, even if the caller supplies one.
    patch(m / "src/gallium/drivers/panfrost/pan_resource.c",
"""   uint64_t mod = whandle->modifier == DRM_FORMAT_MOD_INVALID
                     ? DRM_FORMAT_MOD_LINEAR
                     : whandle->modifier;
""",
"""   /* sweetgl: imported IOSurfaces are linear, never tiled/AFBC. */
   uint64_t mod = DRM_FORMAT_MOD_LINEAR;
""",
          "force IOSurface imports linear")

    patch(m / "src/gallium/drivers/panfrost/pan_resource.c",
"""   uint64_t chosen_mod = modifier != DRM_FORMAT_MOD_INVALID
                            ? modifier
                            : panfrost_best_modifier(screen, pres, fmt);
""",
"""   /* sweetgl: no tiles/AFBC; match the linear IOSurface layout. */
   uint64_t chosen_mod = DRM_FORMAT_MOD_LINEAR;
""",
          "force render targets linear")

    # 7. Runtime diagnostics for the A10 surface corruption: log the exact
    # modifier/stride/layout of every import and of the render targets, plus
    # the values that go into the Mali render-target descriptor. The dylib's
    # DRM shim provides sweet_drm_log() -> IOLog("SWEETGL: ...").
    patch(m / "src/gallium/drivers/panfrost/pan_resource.c",
"""#include "pan_util.h"

static void
panfrost_clear_depth_stencil""",
"""#include "pan_util.h"

/* sweetgl: descriptor diagnostics; the symbol lives in the dylib's DRM shim. */
extern void sweet_drm_log(const char *fmt, ...);

static void
panfrost_clear_depth_stencil""",
          "sweetgl log declaration")

    patch(m / "src/gallium/drivers/panfrost/pan_resource.c",
"""   rsc->plane.base = rsc->bo->ptr.gpu;
   rsc->modifier_constant = true;

   BITSET_SET(rsc->valid.data, 0);
""",
"""   rsc->plane.base = rsc->bo->ptr.gpu;
   rsc->modifier_constant = true;

   /* sweetgl: record the descriptor inputs and the layout Mesa computed. */
   {
      const struct pan_image_plane *plane = rsc->image.planes[whandle->plane];
      const struct pan_image_slice_layout *sl =
         plane != NULL ? &plane->layout.slices[0] : NULL;

      sweet_drm_log(
         "sweetgl: mesa import %ux%u fmt %d reqmod %#llx mod %#llx wsi %u off %u row %u surf %llu base %#llx",
         templat->width0, templat->height0, (int)templat->format,
         (unsigned long long)whandle->modifier, (unsigned long long)mod,
         whandle->stride, (unsigned)whandle->offset,
         sl != NULL ? sl->tiled_or_linear.row_stride_B : 0,
         (unsigned long long)(sl != NULL ? sl->tiled_or_linear.surface_stride_B : 0),
         (unsigned long long)rsc->plane.base);
   }

   BITSET_SET(rsc->valid.data, 0);
""",
          "log import layout")

    patch(m / "src/gallium/drivers/panfrost/pan_resource.c",
"""   uint64_t chosen_mod = DRM_FORMAT_MOD_LINEAR;
   enum mali_texture_dimension dim =
""",
"""   uint64_t chosen_mod = DRM_FORMAT_MOD_LINEAR;
   {
      static unsigned logged;
      if (logged++ < 16) {
         sweet_drm_log("sweetgl: mesa create %ux%u fmt %d reqmod %#llx mod %#llx",
                       pres->base.width0, pres->base.height0, (int)fmt,
                       (unsigned long long)modifier,
                       (unsigned long long)chosen_mod);
      }
   }
   enum mali_texture_dimension dim =
""",
          "log create modifier")

    patch(m / "src/panfrost/lib/pan_desc.c",
"""#include "pan_util.h"

#define PAN_BIN_LEVEL_COUNT 12
""",
"""#include "pan_util.h"

/* sweetgl: descriptor diagnostics; the symbol lives in the dylib's DRM shim. */
extern void sweet_drm_log(const char *fmt, ...);

#define PAN_BIN_LEVEL_COUNT 12
""",
          "log declaration in pan_desc")

    patch(m / "src/panfrost/lib/pan_desc.c",
"""   struct mali_render_target_packed desc;
   mod_handler->emit_color_attachment(&att, &desc);

   /* Avoid mixing loads and stores on write-combined memory. */
   pan_merge(&desc, &common, RGB_RENDER_TARGET);
""",
"""   struct mali_render_target_packed desc;
   mod_handler->emit_color_attachment(&att, &desc);

   /* sweetgl: the values the chosen modifier handler put in the FBD. */
   {
      const struct pan_image *image = pref.image;
      const struct pan_image_plane *plane = image->planes[pref.plane_idx];
      const struct pan_image_slice_layout *sl =
         &plane->layout.slices[rt->first_level];
      static uint64_t last_mod, last_base;
      static uint32_t last_row, last_fmt, logged;

      if (logged < 32 &&
          (logged == 0 || last_mod != image->props.modifier ||
           last_base != sl->offset_B ||
           last_row != sl->tiled_or_linear.row_stride_B ||
           last_fmt != (uint32_t)rt->format)) {
         const char *name = image->props.modifier == DRM_FORMAT_MOD_LINEAR
                               ? "linear"
                               : "other";
         logged++;
         last_mod = image->props.modifier;
         last_base = sl->offset_B;
         last_row = sl->tiled_or_linear.row_stride_B;
         last_fmt = (uint32_t)rt->format;
         sweet_drm_log(
            "sweetgl: FBD rt %ux%u fmt %d %s mod %#llx off %llu row %u surf %llu base %#llx",
            image->props.extent_px.width, image->props.extent_px.height,
            (int)rt->format, name, (unsigned long long)image->props.modifier,
            (unsigned long long)sl->offset_B,
            sl->tiled_or_linear.row_stride_B,
            (unsigned long long)sl->tiled_or_linear.surface_stride_B,
            (unsigned long long)(plane->base + sl->offset_B));
      }
   }

   /* Avoid mixing loads and stores on write-combined memory. */
   pan_merge(&desc, &common, RGB_RENDER_TARGET);
""",
          "log FBD values")

if __name__ == "__main__":
    main()
