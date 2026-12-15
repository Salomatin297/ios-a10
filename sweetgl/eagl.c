/*
 * EAGL on sweetgl: QuartzCore's GLES renderer (CA::OGL::GLESContext) on
 * Mesa instead of Apple's Metal-backed GLEngine.
 *
 * CA uses EAGLContext only through initWithAPI:properties:, API,
 * setParameter:to:, getMacroContextPrivate, texImageIOSurface:...,
 * attachImage:toCoreSurface:invertedRender:, +setCurrentContext: and
 * +currentContext; every GL call goes through the GLI dispatch table it gets
 * from getMacroContextPrivate ({rctx, disp[1036]}, layout from GLEngine,
 * table generated into out/dispatch.c). Those methods are replaced here for
 * contexts we create; the original EAGL code still runs for everything else.
 *
 * IOSurfaces become texture storage the EGL way: imported as a GEM bo
 * (SweetMali selector 12), wrapped in a pipe_resource through a prime fd
 * (panfrost imports fds), handed to glEGLImageTargetTexture2DOES through
 * the frontend's get_egl_image.
 */
#include <objc/NSObjCRuntime.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <IOSurface/IOSurfaceRef.h>
#include <mach-o/dyld.h>
#include <mach/vm_page_size.h>
#include <mach/mach_time.h>
#include <libkern/OSCacheControl.h>

#include "eagl.h"

#include "pipe/p_screen.h"
#include "pipe/p_state.h"
#include "frontend/api.h"
#include "frontend/winsys_handle.h"
#include "util/u_inlines.h"
#include "drm-uapi/drm_fourcc.h"

#include "sweet_drm.h"
#include "sweetgl.h"

/* not in the GL bridge (ES-only): Mesa's implementation */
void _mesa_EGLImageTargetTexture2DOES(GLenum target, GLeglImageOES image);

struct sgl_context {
	void *rctx;                     /* = this; CA reads {rctx, disp[]} from macro */
	void *disp[SGL_SLOTS];
	id eagl;
	unsigned api;
	struct sweetgl_ctx *ctx;
};

struct sgl_image {
	struct pipe_resource *res;
	enum pipe_format format;
	unsigned internalformat;
};

__thread void *sgl_current;
int sgl_check_errors;
static int trace_left;          /* SWEETGL_TRACE=1: this many trace lines */
static bool dump_shaders;       /* SWEETGL_TRACE=1: every shader source, no limit */
static unsigned draw_ring_n;    /* defined with the draw ring below */

#define TRACE(...) do { if (trace_left > 0) { trace_left--; sweet_drm_log("sweetgl: trace " __VA_ARGS__); } } while (0)

/*
 * SWEETGL_TRACE: draws are traced in windows, every draw of one (state,
 * uniforms, the scissor box before and after): WIN_DRAWS draws from a draw
 * into a WIN_TRIGGER-sized viewport (CC slider modules, App Library pods),
 * then none for WIN_SECS.
 */
#define WIN_SECS 30
#define WIN_DRAWS 500
#define WIN_TRIGGER(w, h) (((w) == 138 && (h) == 306) || ((w) == 296 && (h) == 296) || ((w) == 297 && (h) == 296))
static int win_left;
static time_t win_next;
#define WTRACE(...) do { if (win_left > 0) TRACE(__VA_ARGS__); } while (0)

/* ponytail: linear table of contexts; backboardd makes one or two */
#define MAX_CTX 32
static struct sgl_context *ctxs[MAX_CTX];
static pthread_mutex_t ctx_lock = PTHREAD_MUTEX_INITIALIZER;

static IMP orig_init, orig_dealloc, orig_api, orig_set_param, orig_macro, orig_tex_iosurface, orig_attach,
    orig_set_current, orig_current;

static struct sgl_context *
lookup(id eagl)
{
	struct sgl_context *c = NULL;
	pthread_mutex_lock(&ctx_lock);
	for (int i = 0; i < MAX_CTX && c == NULL && eagl != NULL; i++) {
		if (ctxs[i] && ctxs[i]->eagl == eagl) {
			c = ctxs[i];
		}
	}
	pthread_mutex_unlock(&ctx_lock);
	return c;
}

void
sgl_bind(void *rctx)
{
	struct sgl_context *c = rctx;
	sweetgl_make_current(c ? c->ctx : NULL);
	sgl_current = c;
}

void
sgl_unsupported(int slot, const char *name)
{
	static unsigned char seen[SGL_SLOTS];
	if (slot >= 0 && slot < SGL_SLOTS && !seen[slot]) {
		seen[slot] = 1;
		sweet_drm_log("sweetgl: unsupported GLI slot %d (%s)", slot, name);
	}
}

void
sgl_post(int slot)
{
	static unsigned char logged[SGL_SLOTS][8];     /* per slot and error, the first 3 */
	static bool used[SGL_SLOTS];
	if (!used[slot]) {
		used[slot] = true;
		sweet_drm_log("sweetgl: first call of slot %d %s", slot, sgl_slot_names[slot]);
	}
	GLenum e = glGetError();
	unsigned k = e - GL_INVALID_ENUM;
	if (e != GL_NO_ERROR && (k >= 8 || logged[slot][k] < 3)) {
		if (k < 8) {
			logged[slot][k]++;
		}
		sweet_drm_log("sweetgl: GL error %#x after slot %d %s", e, slot, sgl_slot_names[slot]);
	}
}

/* ---- hand-written slots ---- */

#define H(o) ((GLuint)(uintptr_t)(o))

void
sgl_DeleteObjectARB(void *rctx, GLhandleARB obj)
{
	SGL_CUR(rctx);
	if (glIsProgram(H(obj))) {
		glDeleteProgram(H(obj));
	} else {
		glDeleteShader(H(obj));
	}
}

void
sgl_GetObjectParameterivARB(void *rctx, GLhandleARB obj, GLenum pname, GLint *params)
{
	SGL_CUR(rctx);
	if (pname == GL_OBJECT_TYPE_ARB) {
		*params = glIsProgram(H(obj)) ? GL_PROGRAM_OBJECT_ARB : GL_SHADER_OBJECT_ARB;
	} else if (glIsProgram(H(obj))) {
		glGetProgramiv(H(obj), pname, params);
	} else {
		glGetShaderiv(H(obj), pname == GL_OBJECT_SUBTYPE_ARB ? GL_SHADER_TYPE : pname, params);
	}
}

void
sgl_GetInfoLogARB(void *rctx, GLhandleARB obj, GLsizei max, GLsizei *length, GLcharARB *log)
{
	SGL_CUR(rctx);
	if (glIsProgram(H(obj))) {
		glGetProgramInfoLog(H(obj), max, length, log);
	} else {
		glGetShaderInfoLog(H(obj), max, length, log);
	}
	if (log && max > 0 && log[0]) {
		sweet_drm_log("sweetgl: info log %u: %.300s", H(obj), log);
	}
}

void
sgl_GetAttachedObjectsARB(void *rctx, GLhandleARB prog, GLsizei max, GLsizei *count, GLhandleARB *obj)
{
	SGL_CUR(rctx);
	GLuint s[16];
	GLsizei n = 0;
	glGetAttachedShaders(H(prog), max < 16 ? max : 16, &n, s);
	for (GLsizei i = 0; i < n; i++) {
		obj[i] = (GLhandleARB)(uintptr_t)s[i];
	}
	if (count) {
		*count = n;
	}
}

GLhandleARB
sgl_GetHandleARB(void *rctx, GLenum pname)
{
	(void)rctx;
	(void)pname;
	return 0;
}

void
sgl_DiscardFramebufferEXT(void *rctx, GLenum target, GLsizei n, const GLenum *attachments)
{
	SGL_CUR(rctx);
	GLint fb = 0, vp[4] = {0};
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	glGetIntegerv(GL_VIEWPORT, vp);
	WTRACE("DiscardFramebuffer fb %d n %d first %#x", fb, n, n > 0 ? attachments[0] : 0);
	static int discard_logs;
	if (trace_left > 0 && vp[2] >= 1000 && vp[3] >= 1000 && discard_logs++ < 200) {
		TRACE("DiscardFramebuffer fb %d n %d first %#x vp %d,%d %dx%d", fb, n, n > 0 ? attachments[0] : 0, vp[0],
		    vp[1], vp[2], vp[3]);
	}
	glInvalidateFramebuffer(target, n, attachments);
}

void
sgl_GetShaderPrecisionFormatOES(void *rctx, GLenum shader, GLenum precision, GLint *range, GLint *prec)
{
	SGL_CUR(rctx);
	glGetShaderPrecisionFormat(shader, precision, range, prec);
}

void
sgl_ReleaseShaderCompilerOES(void *rctx)
{
	(void)rctx;
}

void
sgl_ShaderBinaryOES(void *rctx, GLsizei n, const GLuint *shaders, GLenum format, const void *binary,
    GLsizei length)
{
	SGL_CUR(rctx);
	glShaderBinary(n, shaders, format, binary, length);
}

void
sgl_GetIntegerIndexedv(void *rctx, GLenum pname, GLuint index, GLint *data)
{
	SGL_CUR(rctx);
	glGetIntegeri_v(pname, index, data);
}

const GLubyte *
sgl_GetString(void *rctx, GLenum name)
{
	SGL_CUR(rctx);
	const GLubyte *s = glGetString(name);
	/*
	 * Without framebuffer fetch CA's GL renderer drops every layer with a
	 * blend-mode compositing filter (plusD/plusL, colorDodge, multiply,
	 * overlay...: CC toggle circles, App Library plates, Reduce
	 * Transparency backgrounds). Emulated below (fbfetch_*).
	 */
	if (name == GL_EXTENSIONS && s != NULL) {
		static char *ext;
		if (ext == NULL && asprintf(&ext, "%s GL_EXT_shader_framebuffer_fetch", s) < 0) {
			ext = NULL;
		}
		return ext != NULL ? (const GLubyte *)ext : s;
	}
	if (s == NULL) {
		sweet_drm_log("sweetgl: glGetString(%#x) = NULL (error %#x)", name, glGetError());
	}
	return s;
}

/*
 * GL_TEXTURE_RECTANGLE (Apple's ES has it, Mesa's ES does not): such
 * textures are 2D ones (SGL_TGT), and shaders sampling them as
 * sampler2DRect get texel coordinates scaled by sgl_rect_scale, set before
 * each draw to 1/size of the texture on that sampler's unit.
 * ponytail: one rect sampler per shader (CA's), small fixed tables.
 */
#define RECT_MAX 64
static struct { GLuint shader; char sampler[32]; } rect_shaders[RECT_MAX];
static struct { GLuint program; GLint scale, sampler; } rect_programs[RECT_MAX];
static int n_rect_shaders, n_rect_programs;

/* level-0 sizes of 2D textures as created through us (rect scales without GL queries) */
#define TEXSZ_MAX 8192
static uint16_t tex_w[TEXSZ_MAX], tex_h[TEXSZ_MAX];

static void
tex_size_bound(GLenum target, GLint level, GLsizei w, GLsizei h)
{
	GLint tex = 0;
	if (level != 0 || (target != GL_TEXTURE_2D && target != 0x84F5)) {
		return;
	}
	glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex);
	if (tex > 0 && tex < TEXSZ_MAX) {
		tex_w[tex] = (uint16_t)w;
		tex_h[tex] = (uint16_t)h;
	}
}

/*
 * GL_EXT_shader_framebuffer_fetch on a GPU without it: gl_LastFragData[0]
 * becomes a read of a copy of the framebuffer at the fragment, bound to
 * FBFETCH_UNIT before each draw.  The framebuffer's own texture must not be
 * sampled: it is the active render target, a feedback loop that Mali
 * returns black for (the full-screen 0x3d noise pass erased the lock
 * screen).  The copy is taken before the draw, so reads see the framebuffer
 * as it was then, not earlier primitives of the same draw. ponytail: CA's
 * draws are quads that do not overlap themselves, so one copy per draw.
 */
#define FBFETCH_UNIT 15
#define FBFETCH_MAX 512
static GLuint fbfetch_shaders[FBFETCH_MAX];
static int n_fbfetch_shaders;
/* probe132: shaders carrying the injected sgl_nop()/sgl_vblur() helpers */
#define TEXFN_SHADERS_MAX 512
static GLuint nop_shaders[TEXFN_SHADERS_MAX];
static int n_nop_shaders;
static GLuint vblur_shaders[TEXFN_SHADERS_MAX];
static int n_vblur_shaders;
static const char fbfetch_decl[] =
    "uniform lowp sampler2D sgl_fb;\n"
    "uniform highp vec2 sgl_fb_scale;\n";
static const char fbfetch_read[] = "texture2D(sgl_fb, gl_FragCoord.xy * sgl_fb_scale)";

/* src without the extension, sgl_fb declared after the directives, reads replaced (src is freed) */
static char *
fbfetch_rewrite(char *src)
{
	char *ext = strstr(src, "#extension GL_EXT_shader_framebuffer_fetch");
	for (char *e = ext; e != NULL && *e != '\n' && *e != 0; e++) {
		*e = ' ';
	}
	/* after the leading preprocessor lines */
	size_t at = 0;
	while (src[at] == '#' || src[at] == ' ' || src[at] == '\n') {
		char *nl = strchr(src + at, '\n');
		if (nl == NULL) {
			break;
		}
		at = (size_t)(nl - src + 1);
	}
	size_t reads = 0;
	for (char *r = strstr(src, "gl_LastFragData[0]"); r != NULL; r = strstr(r + 1, "gl_LastFragData[0]")) {
		reads++;
	}
	size_t n = strlen(src);
	char *out = malloc(n + sizeof(fbfetch_decl) + reads * sizeof(fbfetch_read) + 1), *o = out;
	memcpy(o, src, at);
	o += at;
	memcpy(o, fbfetch_decl, sizeof(fbfetch_decl) - 1);
	o += sizeof(fbfetch_decl) - 1;
	for (const char *p = src + at; *p != 0;) {
		if (strncmp(p, "gl_LastFragData[0]", 18) == 0) {
			memcpy(o, fbfetch_read, sizeof(fbfetch_read) - 1);
			o += sizeof(fbfetch_read) - 1;
			p += 18;
		} else {
			*o++ = *p++;
		}
	}
	*o = 0;
	free(src);
	return out;
}

/*
 * Texture functions CA's GL renderer has no tex_fragment_shaders entry for
 * (create_shader fails, the draw is dropped); sgl_install_texfns() points
 * the entries at these calls and the functions are added here. Both use
 * color_matrix[0..3] (input r, g, b, a columns) + [4] (bias).
 * 0x2d (render_vibrant_color_matrix: Control Center off circles, App
 * Library plates): the SW renderer's tex_vibrant_color_matrix, i.e. the
 * destination through the matrix (unpremultiplied) mixed in by the
 * source's alpha.
 * 0x14 (color_matrix_function for a matrix filter without its premultiply
 * flag, next to 0x13 colorMatrix4x4Bias): the matrix on the premultiplied
 * colour as is (CA asks for the full rect then: the bias lights up
 * transparent pixels). SW has neither (no-op there).
 */
static const char vcm_func[] =
    "lowp vec4 sgl_vcm(lowp vec4 s) {\n"
    "  lowp vec4 d = gl_LastFragData[0];\n"
    "  lowp vec4 u = vec4(d.rgb / max(d.a, .005), d.a);\n"
    "  u = clamp(u.r * color_matrix[0] + u.g * color_matrix[1] + u.b * color_matrix[2]\n"
    "    + u.a * color_matrix[3] + color_matrix[4], 0., 1.);\n"
    "  u.rgb *= u.a;\n"
    "  return mix(d, d.a > 0. ? u : vec4(0.), s.a);\n"
    "}\n";
static const char cm4_func[] =
    "lowp vec4 sgl_cm4(lowp vec4 s) {\n"
    "  lowp vec4 u = clamp(s.r * color_matrix[0] + s.g * color_matrix[1] + s.b * color_matrix[2]\n"
    "    + s.a * color_matrix[3] + color_matrix[4], 0., 1.);\n"
    "  return vec4(min(u.rgb, u.a), u.a);\n"
    "}\n";

/*
 * 0x26/0x27 (Context::variable_masked_blur_surface, CAFilter variableBlur):
 * CA copies the source into a surface S, renders a mip chain of S with
 * 0x26 passes and blurs by sampling S's mips per the mask in 0x27. GLES
 * surfaces have one level (set_surface attaches level 0), so each 0x26
 * pass would draw a half-size copy into S itself: they draw nothing here
 * (sgl_nop) and probe132 skips those draws entirely. 0x27 blurs S in one
 * pass instead: an 8-tap golden-angle disc (probe131 used 24 taps),
 * Gaussian weighted, radius = mask alpha (1 - alpha if minmax_dir.y, the
 * BlurParams 0x10 flag) times minmax_dir.x (BlurParams radius * 2.6, in
 * pixels) / 2, capped at 16 px, tap spacing from the texcoord derivatives
 * (S is about destination sized). ponytail: one pass, cost grows with
 * radius only via texture cache misses; a downsampled pre-pass if large
 * blurs get slow.
 */
static const char nop_func[] =
    "lowp vec4 sgl_nop() {\n"
    "  discard;\n"
    "  return vec4(0.);\n"
    "}\n";
static const char vblur_func[] =
    "uniform highp vec4 minmax_dir;\n"
    "lowp vec4 sgl_vblur(lowp vec4 m) {\n"
    "  highp vec2 tc = texcoord0_0;\n"
    "  highp vec2 px = vec2(length(vec2(dFdx(tc.x), dFdy(tc.x))), length(vec2(dFdx(tc.y), dFdy(tc.y))));\n"
    "  mediump float r = (minmax_dir.y > .5 ? 1. - m.a : m.a) * minmax_dir.x * .5;\n"
    "  mediump vec4 acc = texture2D(texture0, tc);\n"
    "  if (r < .5) {\n"
    "    return acc;\n"
    "  }\n"
    "  r = min(r, 16.);\n"
    "  mediump float wsum = 1.;\n"
    "  for (int i = 1; i <= 8; i++) {\n"
    "    mediump float f = float(i) / 8.;\n"
    "    mediump float ang = float(i) * 2.3999632;\n"
    "    mediump float w = exp(-2. * f);\n"
    "    acc += w * texture2D(texture0, tc + vec2(cos(ang), sin(ang)) * (sqrt(f) * r) * px);\n"
    "    wsum += w;\n"
    "  }\n"
    "  return acc / wsum;\n"
    "}\n";

/*
 * The sgl_ texture functions src calls (and color_matrix if undeclared)
 * before main, extension directives after the leading ones (src is freed).
 */
static char *
texfn_rewrite(char *src)
{
	char *at = strstr(src, "void main");
	if (at == NULL) {
		return src;
	}
	bool cm = strstr(src, "sgl_vcm(") || strstr(src, "sgl_cm4(");
	const char *ext = strstr(src, "sgl_vblur(") ? "#extension GL_OES_standard_derivatives : enable\n" : "";
	const char *parts[5] = {
	    cm && !strstr(src, " color_matrix[5];") ? "uniform lowp vec4 color_matrix[5];\n" : "",
	    strstr(src, "sgl_vcm(") ? vcm_func : "", strstr(src, "sgl_cm4(") ? cm4_func : "",
	    strstr(src, "sgl_nop(") ? nop_func : "", strstr(src, "sgl_vblur(") ? vblur_func : ""};
	/* after the leading preprocessor lines */
	size_t top = 0;
	while (src[top] == '#' || src[top] == ' ' || src[top] == '\n') {
		char *nl = strchr(src + top, '\n');
		if (nl == NULL) {
			break;
		}
		top = (size_t)(nl - src + 1);
	}
	size_t n = strlen(src), pre = (size_t)(at - src), add = strlen(ext);
	for (int i = 0; i < 5; i++) {
		add += strlen(parts[i]);
	}
	char *out = malloc(n + add + 1), *o = out;
	memcpy(o, src, top);
	o += top;
	memcpy(o, ext, strlen(ext));
	o += strlen(ext);
	memcpy(o, src + top, pre - top);
	o += pre - top;
	for (int i = 0; i < 5; i++) {
		memcpy(o, parts[i], strlen(parts[i]));
		o += strlen(parts[i]);
	}
	memcpy(o, at, n - pre + 1);
	free(src);
	return out;
}

static const char rect_prelude[] =
    "#define sampler2DRect sampler2D\n"
    "#define texture2DRect(s, c) texture2D(s, (c) * sgl_rect_scale)\n"
    "uniform highp vec2 sgl_rect_scale;\n";

void
sgl_ShaderSourceARB(void *rctx, GLhandleARB shader, GLsizei count, const GLcharARB **string, const GLint *length)
{
	SGL_CUR(rctx);
	size_t n = 0;
	for (GLsizei i = 0; i < count; i++) {
		n += length && length[i] >= 0 ? (size_t)length[i] : strlen(string[i]);
	}
	char *src = malloc(n + sizeof(rect_prelude) + 1), *p = src;
	for (GLsizei i = 0; i < count; i++) {
		size_t l = length && length[i] >= 0 ? (size_t)length[i] : strlen(string[i]);
		memcpy(p, string[i], l);
		p += l;
	}
	*p = 0;
	/*
	 * CA's inverted-mask shader uses coord_arg (clamp bounds) without
	 * declaring it; Apple's compiler takes that, Mesa's does not.
	 */
	const char *extra = strstr(src, "coord_arg") && !strstr(src, "vec4 coord_arg") ?
	    "uniform highp vec4 coord_arg;\n" : "";
	size_t extra_len = strlen(extra);
	if (extra_len) {
		src = realloc(src, n + sizeof(rect_prelude) + extra_len + 1);
		size_t at = strncmp(src, "#version", 8) == 0 && strchr(src, '\n') ? (size_t)(strchr(src, '\n') - src + 1) : 0;
		memmove(src + at + extra_len, src + at, n - at + 1);
		memcpy(src + at, extra, extra_len);
		n += extra_len;
	}
	const char *rect = strstr(src, "sampler2DRect");
	if (rect != NULL && n_rect_shaders < RECT_MAX) {
		const char *name = rect + strlen("sampler2DRect");
		while (*name == ' ' || *name == '\t') {
			name++;
		}
		size_t l = strspn(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_");
		rect_shaders[n_rect_shaders].shader = H(shader);
		snprintf(rect_shaders[n_rect_shaders].sampler, sizeof(rect_shaders[0].sampler), "%.*s", (int)l, name);
		n_rect_shaders++;
		/* after a leading #version line, if any */
		size_t at = strncmp(src, "#version", 8) == 0 && strchr(src, '\n') ? (size_t)(strchr(src, '\n') - src + 1) : 0;
		memmove(src + at + sizeof(rect_prelude) - 1, src + at, n - at + 1);
		memcpy(src + at, rect_prelude, sizeof(rect_prelude) - 1);
	}
	if (strstr(src, "sgl_vcm(") != NULL || strstr(src, "sgl_cm4(") != NULL || strstr(src, "sgl_nop(") != NULL ||
	    strstr(src, "sgl_vblur(") != NULL) {
		src = texfn_rewrite(src);
	}
	if (strstr(src, "sgl_nop(") != NULL && n_nop_shaders < TEXFN_SHADERS_MAX) {
		nop_shaders[n_nop_shaders++] = H(shader);
	}
	if (strstr(src, "sgl_vblur(") != NULL && n_vblur_shaders < TEXFN_SHADERS_MAX) {
		vblur_shaders[n_vblur_shaders++] = H(shader);
	}
	if (strstr(src, "GL_EXT_shader_framebuffer_fetch") != NULL || strstr(src, "gl_LastFragData") != NULL) {
		src = fbfetch_rewrite(src);
		if (n_fbfetch_shaders < FBFETCH_MAX) {
			fbfetch_shaders[n_fbfetch_shaders++] = H(shader);
		}
	}
	if (dump_shaders) {
		/*
		 * Whole source.  sweet_drm_log keeps 240 bytes; the kernel
		 * prefixes "SWEETGL: sweetgl: ", so 400-byte pieces lose the
		 * middle of every piece.  160 bytes stay complete.
		 */
		sweet_drm_log("sweetgl: shader %u source (%zu bytes):", H(shader), strlen(src));
		for (size_t i = 0, l = strlen(src); i < l; i += 160) {
			sweet_drm_log("sweetgl:   | %.160s", src + i);
		}
	}
	const GLchar *one = src;
	glShaderSource(H(shader), 1, &one, NULL);
	free(src);
}

static void
rect_link(GLuint program)
{
	GLuint attached[8];
	GLsizei na = 0;
	glGetAttachedShaders(program, 8, &na, attached);
	for (GLsizei a = 0; a < na; a++) {
		for (int i = 0; i < n_rect_shaders; i++) {
			if (rect_shaders[i].shader == attached[a] && n_rect_programs < RECT_MAX) {
				rect_programs[n_rect_programs].program = program;
				rect_programs[n_rect_programs].scale = glGetUniformLocation(program, "sgl_rect_scale");
				rect_programs[n_rect_programs].sampler = glGetUniformLocation(program, rect_shaders[i].sampler);
				n_rect_programs++;
				return;
			}
		}
	}
}

/* per unit: the 2D and rect bindings CA made, and the one GL holds */
#define UNITS 16
static GLuint unit_2d[UNITS], unit_rect[UNITS], unit_held[UNITS];

static int
active_unit(void)
{
	GLint active = GL_TEXTURE0;
	glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
	return (active - GL_TEXTURE0) & (UNITS - 1);
}

GLenum
sgl_tgt(GLenum target)
{
	int u = active_unit();
	GLuint want = target == GL_TEXTURE_2D ? unit_2d[u] : unit_rect[u];
	if (unit_held[u] != want) {
		glBindTexture(GL_TEXTURE_2D, want);
		unit_held[u] = want;
	}
	return GL_TEXTURE_2D;
}

/*
 * Textures holding a copy of a surface (copy_surface): copied again before
 * a draw when the surface's seed moved (its writer unlocked it since).
 * ponytail: one copy per texture name below TEXSZ_MAX.
 */
struct copied {
	IOSurfaceRef surface;
	uint32_t seed;
	GLenum format, type;
	GLint ifmt;             /* internal format of the allocated texture */
	GLsizei alloc_w, alloc_h;
	uint32_t empty;         /* every sampled word was zero at the last copy */
	uint32_t empty_tries;   /* forced refreshes since the seed last moved */
	uint64_t empty_ms;      /* CLOCK_MONOTONIC ms of the last forced refresh */
	uint8_t render_target;  /* the copied texture was attached to an FBO */
};
static struct copied copies[TEXSZ_MAX];
/* texture swizzle of the bound texture: identity, or A,B,G,R bytes read as RGBA */
static uint8_t tex_argb[TEXSZ_MAX];
static bool copy_surface(IOSurfaceRef s, GLenum target, GLenum format, GLenum type, size_t w, size_t h,
    size_t pitch, const char *why);
static void set_swizzle(GLenum target, bool argb);

#define EMPTY_REFRESH_MS 250
#define EMPTY_REFRESH_MAX 24

static uint64_t
sweetgl_now_ms(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint64_t)ts.tv_sec * 1000 + (uint64_t)ts.tv_nsec / 1000000;
}

/*
 * probe130: icon surfaces are copied once while backboardd has not written
 * their contents yet, and their seed never moves afterwards, so
 * copy_refresh never re-reads them.  Sample the surface; while every
 * sampled word is zero, re-copy it periodically (capped) until content
 * appears.
 */
static bool
surface_is_empty(const uint8_t *base, size_t pitch, size_t h)
{
	if (base == NULL || pitch < 4 || h == 0) {
		return true;
	}
	size_t words = pitch * h / 4;
	if (words == 0) {
		return true;
	}
	const uint32_t *p = (const uint32_t *)base;
	size_t step = words / 4096 + 1;
	for (size_t i = 0; i < words; i += step) {
		if (p[i] != 0) {
			return false;
		}
	}
	return true;
}

static void
copy_forget(GLuint tex)
{
	if (tex < TEXSZ_MAX && copies[tex].surface != NULL) {
		CFRelease(copies[tex].surface);
		memset(&copies[tex], 0, sizeof(copies[tex]));
	}
}

/*
 * probe133: the six home-screen icon surfaces (backboardd, 180x180) are
 * imported as EGLImage textures and then never show content.  copies[] only
 * tracks CPU-fed textures; remember the imported ones separately so an
 * upload, an FBO attachment or the first sampling draw can be logged for
 * each.  A texture name is one surface in the single backboardd context.
 */
struct surf_tex {
	uint32_t id;
	uint16_t w, h;
	uint8_t attached, sampled, drawn, cleared, uploads;
	IOSurfaceRef surface;   /* probe134: re-read the CPU mapping after import */
	uint64_t import_ms;
	uint8_t reread15, reread60;
};
static struct surf_tex surf_tex[TEXSZ_MAX];
struct surf_fbo {
	GLint fb;
	GLuint tex;
};
static struct surf_fbo surf_fbos[256];
static GLuint probe133_fbo;

static void
surf_tex_forget(GLuint tex)
{
	if (tex < TEXSZ_MAX) {
		if (surf_tex[tex].surface != NULL) {
			CFRelease(surf_tex[tex].surface);
		}
		memset(&surf_tex[tex], 0, sizeof(surf_tex[tex]));
	}
}

static void
surf_tex_note(GLuint tex, IOSurfaceRef s, GLsizei w, GLsizei h)
{
	if (tex == 0 || tex >= TEXSZ_MAX) {
		return;
	}
	struct surf_tex *st = &surf_tex[tex];
	uint32_t id = IOSurfaceGetID(s);
	if (st->id != id || st->w != (uint16_t)w || st->h != (uint16_t)h) {
		if (st->surface != NULL) {
			CFRelease(st->surface);
		}
		memset(st, 0, sizeof(*st));
		st->id = id;
		st->w = (uint16_t)w;
		st->h = (uint16_t)h;
		st->surface = (IOSurfaceRef)CFRetain(s);
		st->import_ms = sweetgl_now_ms();
	}
}

static void
surf_tex_cpu_center(IOSurfaceRef s, size_t w, size_t h, size_t pitch, uint8_t out[4])
{
	const uint8_t *base = IOSurfaceGetBaseAddress(s);
	memset(out, 0, 4);
	if (base != NULL && w > 0 && h > 0) {
		memcpy(out, base + (h / 2) * pitch + (w / 2) * IOSurfaceGetBytesPerElement(s), 4);
	}
}

/*
 * probe134: count non-zero words across a surface's CPU mapping, the same
 * sampling density the kernel probe134 census uses.
 */
static void
surf_tex_cpu_census(IOSurfaceRef s, uint32_t *nzOut, uint32_t *nsampOut, uint32_t *firstOut)
{
	const uint8_t *base = s != NULL ? IOSurfaceGetBaseAddress(s) : NULL;
	size_t pitch = s != NULL ? IOSurfaceGetBytesPerRow(s) : 0;
	size_t h = s != NULL ? IOSurfaceGetHeight(s) : 0;
	uint32_t nz = 0, nsamp = 0, first = 0;

	*nzOut = 0;
	*nsampOut = 0;
	*firstOut = 0;
	if (base == NULL || pitch < 4 || h == 0) {
		return;
	}
	size_t words = pitch * h / 4;
	size_t step = words / 1024 + 1;
	const uint32_t *p = (const uint32_t *)base;
	for (size_t i = 0; i < words; i += step) {
		uint32_t v = p[i];
		nsamp++;
		if (v != 0) {
			nz++;
			if (first == 0) {
				first = v;
			}
		}
	}
	*nzOut = nz;
	*nsampOut = nsamp;
	*firstOut = first;
}

/*
 * Read a 16x16 block from the centre of an imported surface texture the
 * first time a draw samples it.  Sampled through a scratch FBO unless the
 * texture is the current draw target, where glReadPixels reads it directly.
 * probe134 re-reads an already sampled surface when force is set.
 */
static void
surf_tex_read(GLuint tex, const char *why, int unit, GLint prog, const char *tag, int force)
{
	if (tex == 0 || tex >= TEXSZ_MAX || surf_tex[tex].id == 0 ||
	    (!force && surf_tex[tex].sampled)) {
		return;
	}
	struct surf_tex *st = &surf_tex[tex];
	if (!force) {
		st->sampled = 1;
	}
	GLsizei rw = st->w < 16 ? st->w : 16;
	GLsizei rh = st->h < 16 ? st->h : 16;
	if (rw == 0 || rh == 0) {
		return;
	}
	GLint fb = 0, prev_active = GL_TEXTURE0;
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	glGetIntegerv(GL_ACTIVE_TEXTURE, &prev_active);
	uint8_t px[16 * 16 * 4] = {0};
	GLenum status = GL_FRAMEBUFFER_COMPLETE;
	const char *where = "fbo";
	struct surf_fbo *fs = &surf_fbos[(uint32_t)fb & 255];
	if (fs->fb == fb && fs->tex == tex) {
		where = "current";
		status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
		if (status == GL_FRAMEBUFFER_COMPLETE) {
			glReadPixels((st->w - rw) / 2, (st->h - rh) / 2, rw, rh, GL_RGBA, GL_UNSIGNED_BYTE, px);
		}
	} else {
		if (probe133_fbo == 0) {
			glGenFramebuffers(1, &probe133_fbo);
		}
		glBindFramebuffer(GL_FRAMEBUFFER, probe133_fbo);
		glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
		status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
		if (status == GL_FRAMEBUFFER_COMPLETE) {
			glReadPixels((st->w - rw) / 2, (st->h - rh) / 2, rw, rh, GL_RGBA, GL_UNSIGNED_BYTE, px);
		}
		glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, 0, 0);
		glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)fb);
	}
	GLenum err = glGetError();
	glActiveTexture((GLenum)prev_active);
	size_t lit = 0;
	for (size_t i = 0; i < sizeof(px); i += 4) {
		lit += px[i] != 0 || px[i + 1] != 0 || px[i + 2] != 0 || px[i + 3] != 0;
	}
	sweet_drm_log("sweetgl: %s %s tex %u surf %u %ux%u u%d prog %d %s status %#x "
	    "lit %zu/%zu px %02x%02x%02x%02x %02x%02x%02x%02x err %#x", tag, why, tex, st->id, st->w, st->h,
	    unit, prog, where, status, lit, sizeof(px) / 4, px[0], px[1], px[2], px[3], px[4], px[5],
	    px[6], px[7], err);
}

/*
 * probe134: probe133 sampled the six icon textures once and found all-zero
 * pixels.  Re-read them 1.5 s and 6 s after import to tell a late producer
 * (CPU census or GPU readback turns non-zero) from none at all.
 */
static void
probe134_reread(GLuint tex, uint64_t age)
{
	struct surf_tex *st = &surf_tex[tex];
	uint32_t nz = 0, nsamp = 0, first = 0;

	surf_tex_cpu_census(st->surface, &nz, &nsamp, &first);
	sweet_drm_log("sweetgl: probe134 re-read %llums surf %u tex %u %ux%u cpu nz %u/%u "
	    "first %08x", (unsigned long long)age, st->id, tex, st->w, st->h, nz, nsamp, first);
	surf_tex_read(tex, "reread", -1, -1, "probe134 sample", 1);
}

static void
probe134_reread_tick(void)
{
	uint64_t now = sweetgl_now_ms();
	for (GLuint tex = 1; tex < TEXSZ_MAX; tex++) {
		struct surf_tex *st = &surf_tex[tex];
		if (st->id == 0 || st->surface == NULL || st->w != 180 || st->h != 180) {
			continue;
		}
		uint64_t age = now - st->import_ms;
		if (!st->reread15 && age >= 1500) {
			st->reread15 = 1;
			probe134_reread(tex, age);
		}
		if (!st->reread60 && age >= 6000) {
			st->reread60 = 1;
			probe134_reread(tex, age);
		}
	}
}

static void
probe133_draw_surfaces(GLint prog)
{
	probe134_reread_tick();
	GLint fb = 0;
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	struct surf_fbo *fs = &surf_fbos[(uint32_t)fb & 255];
	if (fs->fb == fb && fs->tex > 0 && fs->tex < TEXSZ_MAX && surf_tex[fs->tex].id != 0 &&
	    !surf_tex[fs->tex].drawn) {
		surf_tex[fs->tex].drawn = 1;
		sweet_drm_log("sweetgl: probe133 draw surface tex %u surf %u fb %d prog %d", fs->tex,
		    surf_tex[fs->tex].id, fb, prog);
	}
	for (int u = 0; u < UNITS; u++) {
		GLuint tex = unit_held[u];
		if (tex > 0 && tex < TEXSZ_MAX && surf_tex[tex].id != 0) {
			surf_tex_read(tex, "draw", u, prog, "probe133 sample", 0);
		}
	}
}

static void
copy_refresh(int u, int *active)
{
	GLuint tex = unit_held[u];
	struct copied *c = tex < TEXSZ_MAX ? &copies[tex] : NULL;
	if (c == NULL || c->surface == NULL) {
		return;
	}
	uint32_t seed = IOSurfaceGetSeed(c->surface);
	bool periodic = false;
	if (seed == c->seed) {
		if (!c->empty || c->empty_tries >= EMPTY_REFRESH_MAX) {
			return;
		}
		uint64_t now = sweetgl_now_ms();
		if (c->empty_ms != 0 && now - c->empty_ms < EMPTY_REFRESH_MS) {
			return;
		}
		c->empty_ms = now;
		periodic = true;
	} else {
		c->empty_tries = 0;
		c->empty_ms = 0;
	}
	/*
	 * probe132: a surface CA rendered into holds those pixels in the
	 * texture, not in the CPU mapping: copy_surface() uploaded the rows
	 * before the GPU drew, and the IOSurface unlock bumps the seed without
	 * writing the (still zero) CPU bytes.  Re-copying here would erase the
	 * just-rendered icons.  Keep the texture while its CPU side is empty;
	 * a real CPU writer shows up as non-zero rows and is copied normally.
	 */
	if (c->render_target && c->empty) {
		const uint8_t *base = IOSurfaceGetBaseAddress(c->surface);
		size_t pitch = IOSurfaceGetBytesPerRow(c->surface);
		size_t h = IOSurfaceGetHeight(c->surface);
		if (surface_is_empty(base, pitch, h)) {
			static unsigned kept_logged;
			if (seed != c->seed && kept_logged++ < 12) {
				sweet_drm_log("sweetgl: keep GPU content surf %u tex %u %zux%zu seed %u "
				    "(render target, CPU rows empty)", IOSurfaceGetID(c->surface), tex,
				    IOSurfaceGetWidth(c->surface), h, seed);
			}
			c->seed = seed;
			c->empty_tries = 0;
			c->empty_ms = 0;
			return;
		}
	}
	if (*active < 0) {
		*active = active_unit();
	}
	glActiveTexture(GL_TEXTURE0 + u);
	IOSurfaceRef s = c->surface;
	bool was_empty = c->empty != 0;
	uint32_t tried = periodic ? ++c->empty_tries : 0;
	bool ok = copy_surface(s, GL_TEXTURE_2D, c->format, c->type, IOSurfaceGetWidth(s),
	    IOSurfaceGetHeight(s), IOSurfaceGetBytesPerRow(s), "refresh");
	if (periodic && ok && was_empty && !c->empty) {
		static unsigned late_logged;
		if (late_logged++ < 24) {
			sweet_drm_log("sweetgl: late content surf %u tex %u %zux%zu after %u empty refresh%s "
			    "(seed %u)", IOSurfaceGetID(s), tex, IOSurfaceGetWidth(s),
			    IOSurfaceGetHeight(s), tried, tried == 1 ? "" : "es", seed);
		}
	} else if (periodic && ok && c->empty && tried <= 3) {
		static unsigned still_logged;
		if (still_logged++ < 12) {
			sweet_drm_log("sweetgl: empty refresh surf %u tex %u %zux%zu try %u (seed %u)",
			    IOSurfaceGetID(s), tex, IOSurfaceGetWidth(s), IOSurfaceGetHeight(s),
			    tried, seed);
		}
	}
}

/*
 * SWEETGL_TRACE: samplers of the current program whose texture has no level
 * 0 (unbound or never filled), once per program/unit/texture.
 */
static void
trace_empty_samplers(GLint prog)
{
	static uint32_t seen[4096];
	GLint n = 0;
	glGetProgramiv(prog, GL_ACTIVE_UNIFORMS, &n);
	for (GLint i = 0; i < n; i++) {
		char name[64];
		GLint size = 0;
		GLenum type = 0;
		glGetActiveUniform(prog, i, sizeof(name), NULL, &size, &type, name);
		if (type != GL_SAMPLER_2D) {
			continue;
		}
		GLint unit = 0, tex = 0, w = 0, active = GL_TEXTURE0;
		glGetUniformiv(prog, glGetUniformLocation(prog, name), &unit);
		glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
		glActiveTexture(GL_TEXTURE0 + unit);
		glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex);
		glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_WIDTH, &w);
		glActiveTexture(active);
		uint32_t key = (uint32_t)prog << 20 ^ (uint32_t)unit << 16 ^ (uint32_t)tex;
		if (w > 0 || seen[key % 4096] == key + 1) {
			continue;
		}
		seen[key % 4096] = key + 1;
		TRACE("empty sampler: program %d %s unit %d tex %d", prog, name, unit, tex);
	}
}

/*
 * CA reads the destination by sampling the texture it is rendering into
 * (Apple's GPUs return what memory held when the pass began). A flush
 * first makes the earlier draws visible to the sampler; without it the
 * read came back empty (App Library pods, CC tiles, vibrant glyphs).
 * panfrost has no texture barrier, so this is glFlush (end of batch).
 * ponytail: sampler units per program read once (CA sets them at link).
 */
#define PROG_MAX 4096
static uint16_t prog_units[PROG_MAX];   /* bit u: a sampler reads unit u; bit 15: known */
static uint8_t nop_programs[PROG_MAX];   /* fragment shader has the injected sgl_nop() */
static uint8_t vblur_programs[PROG_MAX]; /* fragment shader has the injected sgl_vblur() */

static void
feedback_barrier(GLint prog)
{
	GLint fb = 0, att = 0, type = 0;
	if (prog <= 0 || prog >= PROG_MAX) {
		return;
	}
	if (!(prog_units[prog] & 0x8000)) {
		uint16_t m = 0x8000;
		GLint n = 0;
		glGetProgramiv(prog, GL_ACTIVE_UNIFORMS, &n);
		for (GLint i = 0; i < n; i++) {
			char name[64];
			GLint size = 0, unit = 0;
			GLenum t = 0;
			glGetActiveUniform(prog, i, sizeof(name), NULL, &size, &t, name);
			if (t == GL_SAMPLER_2D) {
				glGetUniformiv(prog, glGetUniformLocation(prog, name), &unit);
				m |= unit >= 0 && unit < 15 ? 1u << unit : 0;
			}
		}
		prog_units[prog] = m;
	}
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	if (fb == 0) {
		return;
	}
	glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
	    GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &type);
	if (type != GL_TEXTURE) {
		return;
	}
	glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
	    GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &att);
	for (int u = 0; u < 15; u++) {
		if ((prog_units[prog] & 1u << u) && unit_held[u] == (GLuint)att) {
			WTRACE("feedback: prog %d samples fb %d's texture %d on unit %d: barrier", prog, fb, att, u);
			glFlush();
			return;
		}
	}
}

/* SWEETGL_TRACE: whether this draw is in a window (opens one when due) */
static bool
window_draw(void)
{
	struct timespec t;
	GLint vp[4] = {0};
	if (trace_left <= 0) {
		return false;
	}
	if (win_left > 0 && --win_left > 0) {
		return true;
	}
	glGetIntegerv(GL_VIEWPORT, vp);
	if (!WIN_TRIGGER(vp[2], vp[3])) {
		return false;
	}
	clock_gettime(CLOCK_MONOTONIC, &t);
	if (t.tv_sec < win_next) {
		return false;
	}
	win_next = t.tv_sec + WIN_SECS;
	win_left = WIN_DRAWS;
	TRACE("window at %lds (%dx%d draw): next %d draws", (long)t.tv_sec, vp[2], vp[3], WIN_DRAWS);
	return true;
}

/* SWEETGL_TRACE: the draw's state and the program's non-sampler uniforms */
static void
trace_draw_state(GLint prog, GLenum mode, GLsizei count)
{
	GLint v[16] = {0};
	GLboolean m[4] = {0};
	v[0] = glIsEnabled(GL_BLEND);
	glGetIntegerv(GL_BLEND_SRC_RGB, &v[1]);
	glGetIntegerv(GL_BLEND_DST_RGB, &v[2]);
	glGetIntegerv(GL_BLEND_SRC_ALPHA, &v[3]);
	glGetIntegerv(GL_BLEND_DST_ALPHA, &v[4]);
	v[10] = glIsEnabled(GL_SCISSOR_TEST);
	glGetBooleanv(GL_COLOR_WRITEMASK, m);
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &v[11]);
	GLint vp[4] = {0}, sc[4] = {0};
	glGetIntegerv(GL_VIEWPORT, vp);
	glGetIntegerv(GL_SCISSOR_BOX, sc);
	char samp[64] = "";
	for (int u = 0, k = 0; u < 15 && prog < PROG_MAX && k < 56; u++) {
		if (prog_units[prog] & 1u << u) {
			k += snprintf(samp + k, sizeof(samp) - (size_t)k, " u%d=%u", u, unit_held[u]);
		}
	}
	GLint fbtex = 0;
	if (v[11] != 0) {
		glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
		    GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &fbtex);
	}
	TRACE("draw prog %d samples%s into %d tex %u %u %u mode %#x n %d fb %d vp %d,%d %dx%d blend %d %#x/%#x %#x/%#x scissor %d %d,%d %dx%d "
	    "mask %d%d%d%d", prog, samp, fbtex, unit_held[0], unit_held[1], unit_held[2], mode, count, v[11], vp[0], vp[1], vp[2], vp[3],
	    v[0], v[1], v[2], v[3], v[4], v[10], sc[0], sc[1], sc[2], sc[3], m[0], m[1], m[2], m[3]);
	char line[400];
	size_t len = 0;
	GLint n = 0;
	glGetProgramiv(prog, GL_ACTIVE_UNIFORMS, &n);
	for (GLint i = 0; i < n && len < sizeof(line) - 80; i++) {
		char name[64];
		GLint size = 0;
		GLenum type = 0;
		glGetActiveUniform(prog, i, sizeof(name), NULL, &size, &type, name);
		int k = type == GL_FLOAT ? 1 : type == GL_FLOAT_VEC2 ? 2 : type == GL_FLOAT_VEC3 ? 3 :
		    type == GL_FLOAT_VEC4 ? 4 : type == GL_FLOAT_MAT4 ? 16 : 0;
		if (k == 0 || strncmp(name, "texmat", 6) == 0 || strcmp(name, "mvp") == 0) {
			continue;
		}
		char *br = strchr(name, '[');
		if (br != NULL) {
			*br = 0;
		}
		len += (size_t)snprintf(line + len, sizeof(line) - len, " %s=", name);
		for (GLint e = 0; e < size && e < 8; e++) {
			char el[80];
			GLfloat f[16] = {0};
			snprintf(el, sizeof(el), size > 1 ? "%s[%d]" : "%s", name, e);
			glGetUniformfv(prog, glGetUniformLocation(prog, el), f);
			for (int j = 0; j < k && len < sizeof(line) - 12; j++) {
				len += (size_t)snprintf(line + len, sizeof(line) - len, "%s%.3g", j ? "," : e ? ";" : "", f[j]);
			}
		}
	}
	if (len > 0) {
		TRACE("  uniforms%s", line);
	}
}

/* SWEETGL_TRACE: mean RGBA, max RGB and a 24x4 luma thumbnail of a read-back block */
static unsigned
print_region(const char *when, GLint x, GLint y, GLsizei w, GLsizei h, const uint8_t *px)
{
	size_t n = (size_t)w * (size_t)h, stride = (size_t)w * 4;
	uint64_t sum[4] = {0};
	unsigned maxrgb = 0;
	for (size_t i = 0; i < n; i++) {
		const uint8_t *q = px + i * 4;
		for (int c = 0; c < 4; c++) {
			sum[c] += q[c];
		}
		unsigned m = q[0] > q[1] ? q[0] : q[1];
		m = m > q[2] ? m : q[2];
		maxrgb = m > maxrgb ? m : maxrgb;
	}
	char thumb[4 * 25 + 1];
	for (int cy = 0; cy < 4; cy++) {
		for (int cx = 0; cx < 24; cx++) {
			size_t x0 = (size_t)w * cx / 24, x1 = (size_t)w * (cx + 1) / 24;
			size_t y0 = (size_t)h * (3 - cy) / 4, y1 = (size_t)h * (4 - cy) / 4;
			uint64_t a = 0, l = 0, cnt = 0;
			for (size_t yy = y0; yy < y1; yy++) {
				for (size_t xx = x0; xx < x1; xx++) {
					const uint8_t *q = px + yy * stride + xx * 4;
					a += q[3];
					l += (q[0] * 54u + q[1] * 183u + q[2] * 19u) >> 8;
					cnt++;
				}
			}
			thumb[cy * 25 + cx] = cnt == 0 || a == 0 ? ' ' : (char)('0' + l * 9 / (cnt * 255));
		}
		thumb[cy * 25 + 24] = '/';
	}
	thumb[4 * 25 - 1] = 0;
	TRACE("  %s %d,%d %dx%d mean %02x%02x%02x%02x max %02x |%s|", when, x, y, w, h, (unsigned)(sum[0] / n),
	    (unsigned)(sum[1] / n), (unsigned)(sum[2] / n), (unsigned)(sum[3] / n), maxrgb, thumb);
	return maxrgb;
}

/* SWEETGL_TRACE: mean/thumbnail of the scissor box (or viewport); returns max RGB (0: not read) */
static unsigned
trace_region(const char *when)
{
	GLint vp[4] = {0}, r[4];
	glGetIntegerv(GL_VIEWPORT, vp);
	memcpy(r, vp, sizeof(r));
	if (glIsEnabled(GL_SCISSOR_TEST)) {
		GLint sc[4] = {0};
		glGetIntegerv(GL_SCISSOR_BOX, sc);
		GLint x0 = sc[0] > vp[0] ? sc[0] : vp[0], y0 = sc[1] > vp[1] ? sc[1] : vp[1];
		GLint x1 = sc[0] + sc[2] < vp[0] + vp[2] ? sc[0] + sc[2] : vp[0] + vp[2];
		GLint y1 = sc[1] + sc[3] < vp[1] + vp[3] ? sc[1] + sc[3] : vp[1] + vp[3];
		r[0] = x0, r[1] = y0, r[2] = x1 - x0, r[3] = y1 - y0;
	}
	if (r[2] <= 0 || r[3] <= 0) {
		TRACE("  %s %d,%d %dx%d", when, r[0], r[1], r[2], r[3]);
		return 0;
	}
	uint8_t *px = malloc((size_t)r[2] * (size_t)r[3] * 4);
	if (px == NULL) {
		TRACE("  %s %d,%d %dx%d (no memory)", when, r[0], r[1], r[2], r[3]);
		return 0;
	}
	glReadPixels(r[0], r[1], r[2], r[3], GL_RGBA, GL_UNSIGNED_BYTE, px);
	unsigned maxrgb = print_region(when, r[0], r[1], r[2], r[3], px);
	free(px);
	return maxrgb;
}

/* SWEETGL_TRACE: read an RGBA8 texture back through a scratch FBO */
static bool
read_texture_rgba(GLuint tex, GLint x, GLint y, GLsizei w, GLsizei h, uint8_t *px)
{
	GLint fb = 0;
	GLuint tmp = 0;
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	glGenFramebuffers(1, &tmp);
	glBindFramebuffer(GL_FRAMEBUFFER, tmp);
	glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
	bool ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
	if (ok) {
		glReadPixels(x, y, w, h, GL_RGBA, GL_UNSIGNED_BYTE, px);
	}
	glBindFramebuffer(GL_FRAMEBUFFER, fb);
	glDeleteFramebuffers(1, &tmp);
	return ok;
}

/* after a new draw state (trace): what the viewport now holds */
static void
trace_draw_result(GLint prog)
{
	(void)prog;
	trace_region("after");
}

/* SWEETGL_TRACE: an attribute of the draw's first vertices (client arrays) or its constant value */
static void
trace_attrib(GLint prog, const char *name, GLenum itype, const void *indices, GLint first)
{
	GLint loc = glGetAttribLocation(prog, name), on = 0;
	if (loc < 0) {
		return;
	}
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_ENABLED, &on);
	if (!on) {
		GLfloat f[4] = {0};
		glGetVertexAttribfv(loc, GL_CURRENT_VERTEX_ATTRIB, f);
		TRACE("  %s constant %.3g,%.3g,%.3g,%.3g", name, f[0], f[1], f[2], f[3]);
		return;
	}
	GLint size = 0, type = 0, stride = 0, norm = 0, buf = 0;
	void *ptr = NULL;
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_SIZE, &size);
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_TYPE, &type);
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_STRIDE, &stride);
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_NORMALIZED, &norm);
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING, &buf);
	glGetVertexAttribPointerv(loc, GL_VERTEX_ATTRIB_ARRAY_POINTER, &ptr);
	char line[480];
	size_t len = (size_t)snprintf(line, sizeof(line), "  %s size %d type %#x norm %d stride %d buf %d ptr %p:", name, size,
	    type, norm, stride, buf, ptr);
	for (int v = 0; v < 8 && ptr != NULL && buf == 0; v++) {
		GLint idx = first + v;
		if (indices != NULL) {
			idx = itype == GL_UNSIGNED_SHORT ? ((const GLushort *)indices)[v] :
			      itype == GL_UNSIGNED_BYTE ? ((const GLubyte *)indices)[v] : (GLint)((const GLuint *)indices)[v];
		}
		int esz = type == GL_FLOAT ? 4 : type == GL_UNSIGNED_SHORT || type == GL_SHORT || type == GL_HALF_FLOAT ? 2 : 1;
		const uint8_t *e = (const uint8_t *)ptr + (size_t)idx * (size_t)(stride ? stride : size * esz);
		len += (size_t)snprintf(line + len, sizeof(line) - len, " [%d]", idx);
		for (int c = 0; c < size && len < sizeof(line) - 16; c++) {
			if (type == GL_FLOAT) {
				len += (size_t)snprintf(line + len, sizeof(line) - len, " %.4g", ((const float *)e)[c]);
			} else if (type == GL_HALF_FLOAT) {
				__fp16 h;
				memcpy(&h, e + 2 * c, 2);
				len += (size_t)snprintf(line + len, sizeof(line) - len, " %.4g", (double)h);
			} else if (esz == 2) {
				len += (size_t)snprintf(line + len, sizeof(line) - len, " %04x", ((const uint16_t *)e)[c]);
			} else {
				len += (size_t)snprintf(line + len, sizeof(line) - len, " %02x", e[c]);
			}
		}
	}
	TRACE("%s", line);
}

static void
trace_vertex_color(GLint prog, GLenum itype, const void *indices, GLint first)
{
	trace_attrib(prog, "vertex_position", itype, indices, first);
	trace_attrib(prog, "vertex_color", itype, indices, first);
	trace_attrib(prog, "vertex_texcoord0", itype, indices, first);
	GLfloat t[4] = {0};
	GLint loc = glGetUniformLocation(prog, "texmat0");
	if (loc >= 0) {
		glGetUniformfv(prog, loc, t);
		TRACE("  texmat0 %.4g,%.4g,%.4g,%.4g", t[0], t[1], t[2], t[3]);
	}
}

static unsigned trace_region(const char *when);
static void trace_draw_state(GLint prog, GLenum mode, GLsizei count);

/* size of the texture attached to the current framebuffer, without leaving it bound */
static void
attach_size(GLint tex, GLint *w, GLint *h)
{
	GLint active = GL_TEXTURE0, prev = 0;
	if (tex <= 0) {
		return;
	}
	if (tex < TEXSZ_MAX && tex_w[tex] > 0) {
		*w = tex_w[tex];
		*h = tex_h[tex];
		return;
	}
	glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
	glActiveTexture(GL_TEXTURE0 + 14);
	glGetIntegerv(GL_TEXTURE_BINDING_2D, &prev);
	glBindTexture(GL_TEXTURE_2D, (GLuint)tex);
	glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_WIDTH, w);
	glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_HEIGHT, h);
	glBindTexture(GL_TEXTURE_2D, (GLuint)prev);
	glActiveTexture((GLenum)active);
}

/*
 * SWEETGL_TRACE: the first full-width draws in detail, wherever they happen.
 * The first frame is drawn before any trace window opens, and that frame
 * already has the half-screen diagonal: log the real primitive, the vertex
 * data, the cull state and the render target, not the fbfetch path's 0/0.
 */
static void
trace_first_draw(const char *call, GLenum mode, GLsizei count, GLint first, GLenum itype, const void *indices, GLint ebuf)
{
	static int shown;
	GLint vp[4] = {0};
	if (shown >= 48 || trace_left <= 0) {
		return;
	}
	glGetIntegerv(GL_VIEWPORT, vp);
	if (vp[2] < 1000) {
		return;
	}
	shown++;
	GLint prog = 0, fb = 0, cull = 0, cmode = 0, front = 0, atttype = 0, attname = 0, attw = 0, atth = 0;
	glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	cull = glIsEnabled(GL_CULL_FACE);
	glGetIntegerv(GL_CULL_FACE_MODE, &cmode);
	glGetIntegerv(GL_FRONT_FACE, &front);
	if (fb != 0) {
		glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
		    GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &atttype);
		if (atttype == GL_TEXTURE) {
			glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
			    GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &attname);
			attach_size(attname, &attw, &atth);
		}
	}
	TRACE("detail %d %s mode %#x count %d first %d type %#x ebuf %d prog %d fb %d att %d %dx%d vp %d,%d %dx%d "
	    "cull %d/%#x front %#x", shown, call, mode, count, first, itype, ebuf, prog, fb, attname, attw, atth,
	    vp[0], vp[1], vp[2], vp[3], cull, cmode, front);
	if (ebuf == 0 && indices != NULL) {
		char line[160];
		size_t len = (size_t)snprintf(line, sizeof(line), "  indices:");
		for (GLsizei i = 0; i < count && i < 12 && len < sizeof(line) - 12; i++) {
			GLuint ix = itype == GL_UNSIGNED_SHORT ? ((const GLushort *)indices)[i] :
			    itype == GL_UNSIGNED_BYTE ? ((const GLubyte *)indices)[i] : ((const GLuint *)indices)[i];
			len += (size_t)snprintf(line + len, sizeof(line) - len, " %u", ix);
		}
		TRACE("%s", line);
	}
	if (prog != 0) {
		trace_draw_state(prog, mode, count);
		trace_attrib(prog, "vertex_position", itype, ebuf == 0 ? indices : NULL, first);
		trace_attrib(prog, "vertex_texcoord0", itype, ebuf == 0 ? indices : NULL, first);
		trace_attrib(prog, "vertex_color", itype, ebuf == 0 ? indices : NULL, first);
		for (int m = 0; m < 3; m++) {
			char name[16];
			GLfloat t[4] = {0};
			snprintf(name, sizeof(name), "texmat%d", m);
			GLint loc = glGetUniformLocation(prog, name);
			if (loc >= 0) {
				glGetUniformfv(prog, loc, t);
				TRACE("  %s %.4g,%.4g,%.4g,%.4g", name, t[0], t[1], t[2], t[3]);
			}
		}
	}
}

/* sampler and scale locations + 1 of programs with an fbfetch shader (0: none) */
static GLint fbfetch_sampler[PROG_MAX], fbfetch_scale[PROG_MAX];
static bool fbfetch_pending;    /* trace the region after this draw */
/*
 * Copies of the destination sampled by fbfetch draws (never the live render
 * target).  CA alternates between destination sizes within a frame, so one
 * texture per size avoids reallocating 11 MB between draws.
 */
#define FBFETCH_COPIES 4
static struct fbfetch_copy {
	GLuint tex;
	GLint w, h;
} fbfetch_copies[FBFETCH_COPIES];
static int n_fbfetch_copies;

static void
fbfetch_link(GLuint program)
{
	GLuint attached[8];
	GLsizei na = 0;
	if (program >= PROG_MAX) {
		return;
	}
	fbfetch_sampler[program] = fbfetch_scale[program] = 0;
	glGetAttachedShaders(program, 8, &na, attached);
	for (GLsizei a = 0; a < na; a++) {
		for (int i = 0; i < n_fbfetch_shaders; i++) {
			if (fbfetch_shaders[i] == attached[a]) {
				fbfetch_sampler[program] = glGetUniformLocation(program, "sgl_fb") + 1;
				fbfetch_scale[program] = glGetUniformLocation(program, "sgl_fb_scale") + 1;
				return;
			}
		}
	}
}

/* probe132: mark programs built from a shader with an injected helper */
static void
texfn_link(GLuint program, const GLuint *shaders, int n, uint8_t *out)
{
	if (program <= 0 || program >= PROG_MAX) {
		return;
	}
	out[program] = 0;
	GLuint attached[8];
	GLsizei na = 0;
	glGetAttachedShaders(program, 8, &na, attached);
	for (GLsizei a = 0; a < na; a++) {
		for (int i = 0; i < n; i++) {
			if (shaders[i] == attached[a]) {
				out[program] = 1;
				return;
			}
		}
	}
}

/*
 * Copy the current framebuffer's colour into a texture of the attachment's
 * size, bind it to the active unit and return it (0: failure).  RGBA8
 * regardless of the attachment's format, so sampling it returns the same
 * logical colour gl_LastFragData would.  glCopyTexSubImage2D reads the
 * framebuffer bound for drawing, so the destination must still be bound.
 * Only the scissored region is copied: fragments outside it are never
 * shaded, and the texture keeps the destination's absolute texel
 * coordinates.
 */
static GLuint
fbfetch_copy_target(GLint w, GLint h, GLint x, GLint y, GLint cw, GLint ch)
{
	if (w <= 0 || h <= 0 || cw <= 0 || ch <= 0) {
		return 0;
	}
	int i;
	for (i = 0; i < n_fbfetch_copies; i++) {
		if (fbfetch_copies[i].w == w && fbfetch_copies[i].h == h) {
			break;
		}
	}
	if (i == n_fbfetch_copies) {
		i = n_fbfetch_copies < FBFETCH_COPIES ? n_fbfetch_copies++ : 0;
		struct fbfetch_copy *c = &fbfetch_copies[i];
		if (c->tex == 0) {
			glGenTextures(1, &c->tex);
		}
		glBindTexture(GL_TEXTURE_2D, c->tex);
		glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
		glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
		c->w = w;
		c->h = h;
	}
	glBindTexture(GL_TEXTURE_2D, fbfetch_copies[i].tex);
	glCopyTexSubImage2D(GL_TEXTURE_2D, 0, x, y, x, y, cw, ch);
	return fbfetch_copies[i].tex;
}

void sweetgl_draw_ring_dump(void);

/* before a draw of an fbfetch program: a copy of the framebuffer on FBFETCH_UNIT, flushed */
static void
fbfetch_bind(GLint prog, GLenum mode, GLsizei count)
{
	GLint fb = 0, type = 0, att = 0, w = 0, h = 0, active = GL_TEXTURE0;
	GLint x = 0, y = 0, cw = 0, ch = 0;
	if (prog <= 0 || prog >= PROG_MAX || fbfetch_sampler[prog] == 0) {
		return;
	}
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	if (fb == 0) {
		return;
	}
	glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
	    GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, &type);
	glGetFramebufferAttachmentParameteriv(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0,
	    GL_FRAMEBUFFER_ATTACHMENT_OBJECT_NAME, &att);
	if (type != GL_TEXTURE || att <= 0) {
		return;
	}
	glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
	if (att < TEXSZ_MAX && tex_w[att] > 0) {
		w = tex_w[att];
		h = tex_h[att];
	} else {
		glActiveTexture(GL_TEXTURE0 + FBFETCH_UNIT);
		glBindTexture(GL_TEXTURE_2D, (GLuint)att);
		glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_WIDTH, &w);
		glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_HEIGHT, &h);
	}
	x = 0;
	y = 0;
	cw = w;
	ch = h;
	if (glIsEnabled(GL_SCISSOR_TEST)) {
		GLint sc[4] = {0};
		glGetIntegerv(GL_SCISSOR_BOX, sc);
		GLint x1 = sc[0] < 0 ? 0 : sc[0] > w ? w : sc[0];
		GLint y1 = sc[1] < 0 ? 0 : sc[1] > h ? h : sc[1];
		GLint x2 = sc[0] + sc[2] > w ? w : sc[0] + sc[2] < 0 ? 0 : sc[0] + sc[2];
		GLint y2 = sc[1] + sc[3] > h ? h : sc[1] + sc[3] < 0 ? 0 : sc[1] + sc[3];
		if (x2 > x1 && y2 > y1) {
			x = x1;
			y = y1;
			cw = x2 - x1;
			ch = y2 - y1;
		}
	}
	glActiveTexture(GL_TEXTURE0 + FBFETCH_UNIT);
	GLuint sample = (GLuint)att;
	GLuint copy = fbfetch_copy_target(w, h, x, y, cw, ch);
	if (copy != 0) {
		sample = copy;
	} else {
		glBindTexture(GL_TEXTURE_2D, (GLuint)att);
	}
	unit_held[FBFETCH_UNIT] = sample;
	glActiveTexture((GLenum)active);
	glUniform1i(fbfetch_sampler[prog] - 1, FBFETCH_UNIT);
	if (fbfetch_scale[prog] > 0) {
		glUniform2f(fbfetch_scale[prog] - 1, w > 0 ? 1.0f / (GLfloat)w : 1.0f, h > 0 ? 1.0f / (GLfloat)h : 1.0f);
	}
	glFlush();
	/* SWEETGL_TRACE: the first draws of each fbfetch program, wherever they happen */
	static uint8_t traced[PROG_MAX];
	if (trace_left > 0 && win_left == 0 && traced[prog] < 12) {
		traced[prog]++;
		TRACE("fbfetch draw %d of prog %d: fb %d texture %d %dx%d copy %u %d,%d %dx%d", traced[prog], prog, fb, att,
		    w, h, copy, x, y, cw, ch);
		trace_draw_state(prog, mode, count);
		static unsigned bright_draw; /* draw count at the last pass with real content */
		unsigned maxrgb = trace_region("before");
		if (maxrgb >= 0x60) {
			bright_draw = draw_ring_n;
		}
		if (copy != 0) {
			/* what the shader will actually sample, next to the destination above */
			size_t n = (size_t)cw * (size_t)ch;
			uint8_t *px = malloc(n * 4);
			if (px != NULL) {
				if (read_texture_rgba(copy, x, y, cw, ch, px)) {
					print_region("copy", x, y, cw, ch, px);
				}
				free(px);
			}
		}
		/* full-screen fbfetch pass over a black destination after real content:
		 * dump the draws that erased it (the early all-black frames are noise) */
		static int dark_dumps;
		if (bright_draw != 0 && dark_dumps < 8 && (size_t)cw * (size_t)ch > 1000000 && maxrgb < 8) {
			dark_dumps++;
			TRACE("  destination is black (max %02x) after bright at draw %u, now %u, last draws:", maxrgb,
			    bright_draw, draw_ring_n);
			sweetgl_draw_ring_dump();
		}
		fbfetch_pending = true;
	}
}

/* before a draw: each unit holds what the program samples there, rect scale set */
static bool
draw_prep(GLenum mode, GLsizei count)
{
	GLint prog = 0, unit = -1, w = 0, h = 0, scale = -1;
	bool fresh = false;
	glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
	for (int i = 0; i < n_rect_programs; i++) {
		if (rect_programs[i].program == (GLuint)prog) {
			scale = rect_programs[i].scale;
			unit = 0;
			if (rect_programs[i].sampler >= 0) {
				glGetUniformiv(prog, rect_programs[i].sampler, &unit);
			}
			break;
		}
	}
	int active = -1;
	for (int u = 0; u < UNITS; u++) {
		GLuint want = u == unit ? unit_rect[u] : unit_2d[u];
		if (unit_held[u] != want) {
			if (active < 0) {
				active = active_unit();
			}
			glActiveTexture(GL_TEXTURE0 + u);
			glBindTexture(GL_TEXTURE_2D, want);
			unit_held[u] = want;
		}
		if (want != 0) {
			copy_refresh(u, &active);
		}
	}
	probe133_draw_surfaces(prog);
	if (unit >= 0 && unit < UNITS && scale >= 0) {
		GLuint tex = unit_rect[unit];
		if (tex < TEXSZ_MAX) {
			w = tex_w[tex];
			h = tex_h[tex];
		}
		if (w <= 0 || h <= 0) {
			if (active < 0) {
				active = active_unit();
			}
			glActiveTexture(GL_TEXTURE0 + unit);
			glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_WIDTH, &w);
			glGetTexLevelParameteriv(GL_TEXTURE_2D, 0, GL_TEXTURE_HEIGHT, &h);
		}
		glUniform2f(scale, w > 0 ? 1.0f / w : 1.0f, h > 0 ? 1.0f / h : 1.0f);
	}
	if (active >= 0) {
		glActiveTexture(GL_TEXTURE0 + active);
	}
	fbfetch_bind(prog, mode, count);
	feedback_barrier(prog);
	if (prog != 0 && window_draw()) {
		trace_empty_samplers(prog);
		trace_draw_state(prog, mode, count);
		trace_region("before");
		fresh = true;
	}
	return fresh;
}

void
sgl_BindTexture(void *rctx, GLenum target, GLuint texture)
{
	SGL_CUR(rctx);
	if (target == GL_TEXTURE_2D || target == 0x84F5) {
		int u = active_unit();
		*(target == GL_TEXTURE_2D ? &unit_2d[u] : &unit_rect[u]) = texture;
		unit_held[u] = texture;
		glBindTexture(GL_TEXTURE_2D, texture);
	} else {
		glBindTexture(target, texture);
	}
	SGL_POST(5);
}

/* GL unbinds deleted textures everywhere: so do the shadows */
void
sgl_DeleteTextures(void *rctx, GLsizei n, const GLuint *textures)
{
	SGL_CUR(rctx);
	for (GLsizei i = 0; i < n; i++) {
		copy_forget(textures[i]);
		surf_tex_forget(textures[i]);
		if (textures[i] < TEXSZ_MAX) {
			tex_argb[textures[i]] = 0;      /* a reused name starts unswizzled */
		}
		for (int u = 0; u < UNITS; u++) {
			if (unit_2d[u] == textures[i]) {
				unit_2d[u] = 0;
			}
			if (unit_rect[u] == textures[i]) {
				unit_rect[u] = 0;
			}
			if (unit_held[u] == textures[i]) {
				unit_held[u] = 0;
			}
		}
	}
	glDeleteTextures(n, textures);
	SGL_POST(59);
}

void
sgl_PixelStorei(void *rctx, GLenum pname, GLint param)
{
	SGL_CUR(rctx);
	(void)0;
	glPixelStorei(pname, param);
	SGL_POST(195);
}

/*
 * The last draws, so a failed submit (sweet_drm_pan.c) can say what was in
 * flight: mode, vertex count, program, the bound framebuffer and texture 0.
 */
#define DRAW_RING 256
static struct {
	GLenum mode;
	GLsizei count;
	GLuint prog;
	GLint fb;
	GLuint tex0;
	GLint scissor_on;
	GLint scissor[4];
} draw_ring[DRAW_RING];

static void
draw_ring_add(GLenum mode, GLsizei count)
{
	GLint prog = 0, fb = 0;
	glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	typeof(draw_ring[0]) *d = &draw_ring[draw_ring_n++ % DRAW_RING];
	d->mode = mode;
	d->count = count;
	d->prog = (GLuint)prog;
	d->fb = fb;
	d->tex0 = unit_2d[0];
	d->scissor_on = glIsEnabled(GL_SCISSOR_TEST);
	glGetIntegerv(GL_SCISSOR_BOX, d->scissor);
}

void
sweetgl_draw_ring_dump(void)
{
	unsigned n = draw_ring_n < DRAW_RING ? draw_ring_n : DRAW_RING;
	sweet_drm_log("sweetgl: draw ring: last %u of %u draws", n, draw_ring_n);
	for (unsigned i = 0; i < n; i++) {
		typeof(draw_ring[0]) *d = &draw_ring[(draw_ring_n - n + i) % DRAW_RING];
		sweet_drm_log("sweetgl:   draw %u mode %#x count %d prog %u fb %d tex0 %u scissor %d %d,%d %dx%d",
		    draw_ring_n - n + i, d->mode, d->count, d->prog, d->fb, d->tex0, d->scissor_on,
		    d->scissor[0], d->scissor[1], d->scissor[2], d->scissor[3]);
	}
}

/*
 * probe132: QuartzCore's variable-blur mip chain (texture function 0x26)
 * becomes sgl_nop(), so its draws write nothing, but each one still
 * rasterizes a full surface.  probe131's log showed ~26 such fragment jobs
 * per blur pass.  Recognise the linked programs and skip their draws.
 */
static bool
skip_nop_program(void)
{
	GLint prog = 0;
	glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
	if (prog <= 0 || prog >= PROG_MAX || !nop_programs[prog]) {
		return false;
	}
	static unsigned skipped;
	if (skipped < 8) {
		skipped++;
		sweet_drm_log("sweetgl: skip 0x26 nop draw %u prog %d", draw_ring_n - 1, prog);
	}
	return true;
}

/* probe132: one-shot radius of each variable-blur program, for the log */
static void
note_vblur_program(void)
{
	GLint prog = 0;
	glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
	if (prog <= 0 || prog >= PROG_MAX || !vblur_programs[prog]) {
		return;
	}
	static uint8_t shown[PROG_MAX];
	if (shown[prog]) {
		return;
	}
	shown[prog] = 1;
	GLint loc = glGetUniformLocation(prog, "minmax_dir");
	GLfloat v[4] = {0, 0, 0, 0};
	if (loc >= 0) {
		glGetUniformfv(prog, loc, v);
	}
	sweet_drm_log("sweetgl: vblur prog %d minmax_dir %.2f,%.2f,%.2f,%.2f", prog, v[0], v[1], v[2], v[3]);
}

/*
 * probe131: the draw's extent is in its vertex positions, not in the
 * scissor.  CA leaves the scissor disabled for the icon masks and limits
 * them to 150x150 through vertex_position; probe130's scissor gate skipped
 * exactly those draws.  Return the bounding box of the bound client-side
 * vertex_position array for count vertices.  Fails (returns false) for a
 * VBO or a type we cannot read, and the caller then keeps the draw.
 */
static bool
prog7_position_bbox(GLint prog, GLenum itype, const void *indices, GLint first,
    GLsizei count, GLfloat bb[4])
{
	GLint loc = glGetAttribLocation(prog, "vertex_position");
	if (loc < 0) {
		return false;
	}
	GLint enabled = 0, size = 0, type = 0, stride = 0, buf = 0;
	void *ptr = NULL;
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_ENABLED, &enabled);
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_SIZE, &size);
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_TYPE, &type);
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_STRIDE, &stride);
	glGetVertexAttribiv(loc, GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING, &buf);
	glGetVertexAttribPointerv(loc, GL_VERTEX_ATTRIB_ARRAY_POINTER, &ptr);
	if (!enabled || size < 2 || type != GL_FLOAT || ptr == NULL || buf != 0 ||
	    count <= 0) {
		return false;
	}
	if (stride == 0) {
		stride = size * (GLint)sizeof(GLfloat);
	}
	const uint8_t *base = (const uint8_t *)ptr;
	bool have = false;
	GLfloat minx = 0, miny = 0, maxx = 0, maxy = 0;
	for (GLsizei i = 0; i < count; i++) {
		GLint idx = first + i;
		if (indices != NULL) {
			idx = itype == GL_UNSIGNED_SHORT ?
			    (GLint)((const GLushort *)indices)[i] :
			    (GLint)((const GLubyte *)indices)[i];
		}
		const GLfloat *p = (const GLfloat *)(base + (size_t)idx * (size_t)stride);
		GLfloat x = p[0], y = p[1];
		if (!have) {
			minx = maxx = x;
			miny = maxy = y;
			have = true;
		} else {
			if (x < minx) minx = x;
			if (x > maxx) maxx = x;
			if (y < miny) miny = y;
			if (y > maxy) maxy = y;
		}
	}
	if (!have) {
		return false;
	}
	bb[0] = minx;
	bb[1] = miny;
	bb[2] = maxx;
	bb[3] = maxy;
	return true;
}

/*
 * probe126: program 7 is CA's no-OpenGL-shader path (fragment function
 * 0x42, one of the MISSING table entries we approximated with "s0").
 * When its sampler unit has no texture, "s0" reads an incomplete texture
 * and writes opaque black; CA's other ports leave such whole-surface
 * no-texture draws drawing nothing.  The extra program-7 draw after the
 * clock pass is exactly that and erased the lock screen (probe125 draws
 * 160 -> 182 -> 183).
 *
 * probe131: keep every draw whose vertex bounding box does not cover the
 * viewport (the 150x150 icon masks), and skip only true full-surface
 * draws.  Check the sampler's real texture binding, not cached bind state.
 */
static bool
skip_untextured_prog7(GLenum mode, GLsizei count, GLenum itype, const void *indices, GLint first)
{
	GLint prog = 0;
	glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
	if (prog != 7) {
		return false;
	}
	/* Sampler unit of program 7's first 2D sampler (CA calls it s0). */
	static GLint prog7_unit = -1;
	if (prog7_unit < 0) {
		GLint n = 0;
		prog7_unit = 0;
		glGetProgramiv(prog, GL_ACTIVE_UNIFORMS, &n);
		for (GLint i = 0; i < n; i++) {
			char name[64];
			GLint size = 0;
			GLenum type = 0;
			glGetActiveUniform(prog, i, sizeof(name), NULL, &size, &type, name);
			if (type == GL_SAMPLER_2D) {
				glGetUniformiv(prog, glGetUniformLocation(prog, name), &prog7_unit);
				break;
			}
		}
	}
	GLint active = GL_TEXTURE0, tex = 0;
	glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
	glActiveTexture(GL_TEXTURE0 + prog7_unit);
	glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex);
	glActiveTexture(active);
	if (tex != 0) {
		return false;
	}
	GLint vp[4] = { 0, 0, 0, 0 }, sc[4] = { 0, 0, 0, 0 };
	bool scissor_on = glIsEnabled(GL_SCISSOR_TEST);
	glGetIntegerv(GL_VIEWPORT, vp);
	glGetIntegerv(GL_SCISSOR_BOX, sc);
	GLfloat bb[4] = { 0, 0, 0, 0 };
	bool bbox_known = prog7_position_bbox(prog, itype, indices, first, count, bb);
	/* CA's vertex_position is in surface pixels; allow 0.5 px rounding. */
	const GLfloat eps = 0.5f;
	bool full = bbox_known &&
	    bb[0] <= (GLfloat)vp[0] + eps &&
	    bb[1] <= (GLfloat)vp[1] + eps &&
	    bb[2] >= (GLfloat)(vp[0] + vp[2]) - eps &&
	    bb[3] >= (GLfloat)(vp[1] + vp[3]) - eps;
	if (!full) {
		/*
		 * probe137: with the scissor test off, a known bbox larger
		 * than CA's 150x150 icon mask cannot be one of those masked
		 * draws; skip it instead of running another large pass.
		 */
		if (!scissor_on && bbox_known &&
		    (bb[2] - bb[0] > 160.0f || bb[3] - bb[1] > 160.0f)) {
			static unsigned skipped_large;
			if (skipped_large < 8) {
				skipped_large++;
				sweet_drm_log("sweetgl: skip prog 7 untextured large draw %u "
				    "bbox %.1f,%.1f %.1fx%.1f scissor %d %d,%d %dx%d vp %d,%d %dx%d",
				    draw_ring_n - 1, bb[0], bb[1], bb[2] - bb[0],
				    bb[3] - bb[1], scissor_on, sc[0], sc[1], sc[2], sc[3],
				    vp[0], vp[1], vp[2], vp[3]);
			}
			return true;
		}
		static unsigned kept;
		if (kept < 8) {
			kept++;
			if (bbox_known) {
				sweet_drm_log("sweetgl: keep prog 7 untextured draw %u bbox %.1f,%.1f %.1fx%.1f "
				    "scissor %d %d,%d %dx%d vp %d,%d %dx%d",
				    draw_ring_n - 1, bb[0], bb[1], bb[2] - bb[0],
				    bb[3] - bb[1], scissor_on, sc[0], sc[1], sc[2], sc[3],
				    vp[0], vp[1], vp[2], vp[3]);
			} else {
				sweet_drm_log("sweetgl: keep prog 7 untextured draw %u bbox ? "
				    "scissor %d %d,%d %dx%d vp %d,%d %dx%d",
				    draw_ring_n - 1, scissor_on, sc[0], sc[1], sc[2], sc[3],
				    vp[0], vp[1], vp[2], vp[3]);
			}
		}
		return false;
	}
	static unsigned skipped;
	if (skipped < 8) {
		skipped++;
		sweet_drm_log("sweetgl: skip prog 7 untextured full-surface draw %u "
		    "bbox %.1f,%.1f %.1fx%.1f scissor %d %d,%d %dx%d vp %d,%d %dx%d",
		    draw_ring_n - 1, bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1],
		    scissor_on, sc[0], sc[1], sc[2], sc[3],
		    vp[0], vp[1], vp[2], vp[3]);
	}
	static unsigned shown;
	if (shown < 12 && trace_left > 0) {
		shown++;
		GLint fb = 0;
		glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
		TRACE("skip prog 7 untextured draw %u mode %#x n %d fb %d", draw_ring_n - 1, mode, count, fb);
		trace_draw_state(prog, mode, count);
		trace_attrib(prog, "vertex_position", itype, indices, first);
		trace_attrib(prog, "vertex_color", itype, indices, first);
		/* the destination before the skip: the clock must still be there */
		static unsigned region_shown;
		if (region_shown < 2) {
			region_shown++;
			trace_region("before skip");
		}
	}
	return true;
}

void
sgl_DrawArrays(void *rctx, GLenum mode, GLint first, GLsizei count)
{
	SGL_CUR(rctx);
	draw_ring_add(mode, count);
	if (skip_nop_program()) {
		SGL_POST(65);
		return;
	}
	if (skip_untextured_prog7(mode, count, 0, NULL, first)) {
		SGL_POST(65);
		return;
	}
	bool fresh = draw_prep(mode, count);
	trace_first_draw("DrawArrays", mode, count, first, 0, NULL, 0);
	if (fresh) {
		GLint prog = 0;
		glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
		trace_vertex_color(prog, 0, NULL, first);
	}
	note_vblur_program();
	glDrawArrays(mode, first, count);
	if (fbfetch_pending) {
		fbfetch_pending = false;
		trace_region("after");
	}
	if (fresh) {
		GLint prog = 0;
		glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
		trace_draw_result(prog);
	}
	SGL_POST(65);
}

void
sgl_DrawElements(void *rctx, GLenum mode, GLsizei count, GLenum type, const void *indices)
{
	SGL_CUR(rctx);
	draw_ring_add(mode, count);
	GLint ebuf_now = 0;
	glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &ebuf_now);
	if (skip_nop_program()) {
		SGL_POST(67);
		return;
	}
	if (skip_untextured_prog7(mode, count, type, ebuf_now == 0 ? indices : NULL, 0)) {
		SGL_POST(67);
		return;
	}
	bool fresh = draw_prep(mode, count);
	trace_first_draw("DrawElements", mode, count, 0, type, indices, ebuf_now);
	if (fresh) {
		GLint prog = 0, ebuf = 0;
		glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
		glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &ebuf);
		trace_vertex_color(prog, type, ebuf == 0 ? indices : NULL, 0);
	}
	note_vblur_program();
	glDrawElements(mode, count, type, indices);
	if (fbfetch_pending) {
		fbfetch_pending = false;
		trace_region("after");
	}
	if (fresh) {
		GLint prog = 0;
		glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
		trace_draw_result(prog);
	}
	SGL_POST(67);
}

/* failures logged with the info log and source: CA does not ask for them */
void
sgl_CompileShaderARB(void *rctx, GLhandleARB shader)
{
	SGL_CUR(rctx);
	glCompileShader(H(shader));
	GLint ok = 0;
	glGetShaderiv(H(shader), GL_COMPILE_STATUS, &ok);
	if (!ok) {
		static char log[1024], src[4096];
		glGetShaderInfoLog(H(shader), sizeof(log), NULL, log);
		glGetShaderSource(H(shader), sizeof(src), NULL, src);
		sweet_drm_log("sweetgl: shader %u compile failed: %.200s", H(shader), log);
		for (size_t i = 0, n = strlen(src); i < n; i += 160) {
			sweet_drm_log("sweetgl:   src %.160s", src + i);
		}
	}
}

void
sgl_LinkProgramARB(void *rctx, GLhandleARB program)
{
	SGL_CUR(rctx);
	glLinkProgram(H(program));
	GLint ok = 0;
	glGetProgramiv(H(program), GL_LINK_STATUS, &ok);
	if (ok) {
		rect_link(H(program));
		fbfetch_link(H(program));
		texfn_link(H(program), nop_shaders, n_nop_shaders, nop_programs);
		texfn_link(H(program), vblur_shaders, n_vblur_shaders, vblur_programs);
	}
	if (dump_shaders) {
		GLuint sh[4] = {0};
		GLsizei n = 0;
		glGetAttachedShaders(H(program), 4, &n, sh);
		sweet_drm_log("sweetgl: program %u = shaders %u %u", H(program), sh[0], sh[1]);
	}
	if (!ok) {
		static char log[1024];
		glGetProgramInfoLog(H(program), sizeof(log), NULL, log);
		sweet_drm_log("sweetgl: program %u link failed: %.400s", H(program), log);
	}
}

void
sgl_FramebufferTexture2DEXT(void *rctx, GLenum target, GLenum attachment, GLenum textarget, GLuint texture, GLint level)
{
	SGL_CUR(rctx);
	GLint fb = 0;
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	TRACE("FramebufferTexture2D fb %d attachment %#x tex %u", fb, attachment, texture);
	glFramebufferTexture2D(target, attachment, textarget == 0x84F5 ? GL_TEXTURE_2D : textarget, texture, level);
	/* probe132: remember which copied surfaces CA renders into (see copy_refresh) */
	if (attachment == GL_COLOR_ATTACHMENT0 && texture > 0 && texture < TEXSZ_MAX &&
	    copies[texture].surface != NULL) {
		copies[texture].render_target = 1;
	}
	/* probe133: log the first FBO attachment of an imported surface */
	if (attachment == GL_COLOR_ATTACHMENT0) {
		struct surf_fbo *fs = &surf_fbos[(uint32_t)fb & 255];
		if (texture > 0 && texture < TEXSZ_MAX && surf_tex[texture].id != 0) {
			GLenum status = glCheckFramebufferStatus(target);
			fs->fb = fb;
			fs->tex = texture;
			if (!surf_tex[texture].attached) {
				surf_tex[texture].attached = 1;
				sweet_drm_log("sweetgl: probe133 FBO attach tex %u surf %u fb %d attachment %#x "
				    "status %#x", texture, surf_tex[texture].id, fb, attachment, status);
			}
		} else if (fs->fb == fb) {
			fs->tex = 0;
		}
	}
	SGL_POST(677);
}

void
sgl_TexParameteri(void *rctx, GLenum target, GLenum pname, GLint param)
{
	SGL_CUR(rctx);
	target = SGL_TGT(target);
	if (pname >= 0x8E42 && pname <= 0x8E46) {
		TRACE("TexParameteri tex %u swizzle %#x = %#x", unit_held[active_unit()], pname, param);
	}
	glTexParameteri(target, pname, param);
	SGL_POST(304);
}

void
sgl_Clear(void *rctx, GLbitfield mask)
{
	SGL_CUR(rctx);
	GLint fb = 0;
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	GLfloat cc[4] = {0};
	GLint sc[4] = {0};
	glGetFloatv(GL_COLOR_CLEAR_VALUE, cc);
	glGetIntegerv(GL_SCISSOR_BOX, sc);
	if ((mask & GL_COLOR_BUFFER_BIT) && fb > 0) {
		struct surf_fbo *fs = &surf_fbos[(uint32_t)fb & 255];
		if (fs->fb == fb && fs->tex > 0 && fs->tex < TEXSZ_MAX && surf_tex[fs->tex].id != 0 &&
		    !surf_tex[fs->tex].cleared) {
			surf_tex[fs->tex].cleared = 1;
			sweet_drm_log("sweetgl: probe133 clear surface tex %u surf %u fb %d color "
			    "%.3g,%.3g,%.3g,%.3g scissor %d %d,%d %dx%d", fs->tex,
			    surf_tex[fs->tex].id, fb, cc[0], cc[1], cc[2], cc[3],
			    glIsEnabled(GL_SCISSOR_TEST), sc[0], sc[1], sc[2], sc[3]);
		}
	}
	if ((mask & GL_COLOR_BUFFER_BIT) && trace_left > 0) {
		draw_ring_add(0, -1);   /* a clear in the draw ring (count -1) */
		/* main-surface clears are rare and can erase a composed frame: log them */
		static int clear_logs;
		GLint vp[4] = {0};
		glGetIntegerv(GL_VIEWPORT, vp);
		if (vp[2] >= 1000 && vp[3] >= 1000 && clear_logs++ < 400) {
			TRACE("clear fb %d color %.3g,%.3g,%.3g,%.3g scissor %d %d,%d %dx%d vp %d,%d %dx%d", fb, cc[0], cc[1],
			    cc[2], cc[3], glIsEnabled(GL_SCISSOR_TEST), sc[0], sc[1], sc[2], sc[3], vp[0], vp[1], vp[2],
			    vp[3]);
		}
	}
	WTRACE("Clear fb %d mask %#x color %.3g,%.3g,%.3g,%.3g scissor %d %d,%d %dx%d", fb, mask, cc[0], cc[1], cc[2], cc[3],
	    glIsEnabled(GL_SCISSOR_TEST), sc[0], sc[1], sc[2], sc[3]);
	glClear(mask);
	SGL_POST(10);
}

void
sgl_BindFramebufferEXT(void *rctx, GLenum target, GLuint framebuffer)
{
	SGL_CUR(rctx);
	WTRACE("BindFramebuffer %u", framebuffer);
	glBindFramebuffer(target, framebuffer);
	SGL_POST(672);
}

static GLint
unpack_row(void)
{
	GLint row = 0;
	glGetIntegerv(GL_UNPACK_ROW_LENGTH, &row);
	return row;
}

void
sgl_TexSubImage2D(void *rctx, GLenum target, GLint level, GLint x, GLint y, GLsizei width, GLsizei height,
    GLenum format, GLenum type, const void *pixels)
{
	SGL_CUR(rctx);
	target = SGL_TGT(target);
	GLuint tex = unit_held[active_unit()];
	struct surf_tex *st = tex < TEXSZ_MAX ? &surf_tex[tex] : NULL;
	bool surf = st != NULL && st->id != 0;
	bool icon = tex < TEXSZ_MAX && tex_w[tex] == 180 && tex_h[tex] == 180;
	unsigned stale = 0;
	if (surf || icon) {
		while (glGetError() != GL_NO_ERROR) {
			stale++;
		}
	}
	TRACE("TexSubImage2D tex %u level %d at %d,%d %dx%d fmt %#x type %#x row %d", tex,
	    level, x, y, width, height, format, type, unpack_row());
	glTexSubImage2D(target, level, x, y, width, height, format, type, pixels);
	if (surf || icon) {
		GLenum e = glGetError();
		uint32_t src = 0;
		if (pixels != NULL) {
			memcpy(&src, pixels, 4);
		}
		static unsigned logged;
		if (logged++ < 32) {
			sweet_drm_log("sweetgl: probe133 upload tex %u surf %u %dx%d at %d,%d %dx%d "
			    "fmt %#x/%#x src %08x stale %u err %#x", tex, surf ? st->id : 0,
			    tex < TEXSZ_MAX ? tex_w[tex] : 0, tex < TEXSZ_MAX ? tex_h[tex] : 0, x, y,
			    width, height, format, type, src, stale, e);
		}
		if (surf) {
			st->uploads++;
		}
	}
	SGL_POST(307);
}

/* Apple's ES takes internalformat GL_RGBA with format GL_BGRA; Mesa wants GL_BGRA for both */
void
sgl_TexImage2D(void *rctx, GLenum target, GLint level, GLint internalformat, GLsizei width,
    GLsizei height, GLint border, GLenum format, GLenum type, const void *pixels)
{
	SGL_CUR(rctx);
	GLenum asked = target;
	target = SGL_TGT(target);
	GLuint tex = unit_held[active_unit()];
	bool was_surf = tex < TEXSZ_MAX && surf_tex[tex].id != 0;
	bool icon = tex < TEXSZ_MAX && width == 180 && height == 180;
	TRACE("TexImage2D target %#x unit %d tex %u level %d ifmt %#x %dx%d fmt %#x type %#x row %d", asked,
	    active_unit(), tex, level, internalformat, width, height, format, type, unpack_row());
	copy_forget(tex);
	set_swizzle(target, false);
	if (format == GL_BGRA_EXT && (internalformat == GL_RGBA || internalformat == GL_RGBA8)) {
		internalformat = GL_BGRA_EXT;
	}
	glTexImage2D(target, level, internalformat, width, height, border, format, type, pixels);
	if (was_surf || icon) {
		GLenum e = glGetError();
		uint32_t src = 0;
		if (pixels != NULL) {
			memcpy(&src, pixels, 4);
		}
		static unsigned logged;
		if (logged++ < 24) {
			sweet_drm_log("sweetgl: probe133 teximage tex %u surf %u level %d %dx%d ifmt %#x "
			    "fmt %#x/%#x src %08x err %#x", tex, was_surf ? surf_tex[tex].id : 0, level,
			    width, height, internalformat, format, type, src, e);
		}
		if (was_surf && e == GL_NO_ERROR) {
			surf_tex_forget(tex);
		}
	}
	SGL_POST(301);
	tex_size_bound(target, level, width, height);
}

/*
 * probe136: flush is glFlush, not glFinish.  The panel copy already waits
 * for exactly the jobs queued before the swap (SweetFramebuffer captures
 * fPendingSeq at swap time and calls sweet_mali_wait_seq), so a full GPU
 * round trip here only blocked CA's render thread for 100+ ms per frame.
 */
/*
 * Frame timing, logged every 10 s: flushes, time in glFlush and the CPU
 * time between one flush's return and the next.
 */
static void
flush_stats(uint64_t t0, uint64_t t1)
{
	static uint64_t last, window, n, wait, wait_max, cpu;
	static mach_timebase_info_data_t tb;
	if (tb.denom == 0) {
		mach_timebase_info(&tb);
	}
	if (last != 0) {
		cpu += t0 - last;
	}
	wait += t1 - t0;
	wait_max = t1 - t0 > wait_max ? t1 - t0 : wait_max;
	n++;
	last = t1;
	if (window == 0) {
		window = t1;
	}
	uint64_t span = (t1 - window) * tb.numer / tb.denom;
	if (span >= 10000000000ull) {
		sweet_drm_log("sweetgl: %.1f flushes/s, flush avg %llu us max %llu us, between %llu us",
		    n * 1e9 / span, wait * tb.numer / tb.denom / 1000 / n, wait_max * tb.numer / tb.denom / 1000,
		    cpu * tb.numer / tb.denom / 1000 / n);
		window = t1;
		n = wait = wait_max = cpu = 0;
	}
}

void
sgl_Flush(void *rctx)
{
	SGL_CUR(rctx);
	uint64_t t0 = mach_absolute_time();
	glFlush();
	flush_stats(t0, mach_absolute_time());
}

void
sgl_FinishObjectAPPLE(void *rctx, GLenum object, GLint name)
{
	(void)object;
	(void)name;
	SGL_CUR(rctx);
	glFinish();
}

GLboolean
sgl_TestObjectAPPLE(void *rctx, GLenum object, GLuint name)
{
	(void)object;
	(void)name;
	SGL_CUR(rctx);
	glFinish();
	return GL_TRUE;
}

/* ---- IOSurfaces as textures ---- */

static bool
get_egl_image(struct pipe_frontend_screen *fscreen, void *image, struct st_egl_image *out)
{
	(void)fscreen;
	struct sgl_image *img = image;
	pipe_resource_reference(&out->texture, img->res);
	out->format = img->format;
	out->level = 0;
	out->layer = 0;
	out->internalformat = img->internalformat;
	return true;
}

static bool
validate_egl_image(struct pipe_frontend_screen *fscreen, void *image)
{
	(void)fscreen;
	return image != NULL;
}

void
sweetgl_image_hooks(struct pipe_frontend_screen *fscreen)
{
	fscreen->get_egl_image = get_egl_image;
	fscreen->validate_egl_image = validate_egl_image;
}

static enum pipe_format
gl_format(GLenum format, GLenum type, unsigned *internalformat)
{
	bool half = type == GL_HALF_FLOAT || type == 0x8D61 /* GL_HALF_FLOAT_OES */;
	switch (format) {
	case GL_BGRA_EXT:
		*internalformat = GL_RGBA8;
		return PIPE_FORMAT_B8G8R8A8_UNORM;
	case GL_RGBA:
		*internalformat = half ? GL_RGBA16F : GL_RGBA8;
		return half ? PIPE_FORMAT_R16G16B16A16_FLOAT : PIPE_FORMAT_R8G8B8A8_UNORM;
	case GL_LUMINANCE_ALPHA:
		*internalformat = GL_LUMINANCE_ALPHA;
		return PIPE_FORMAT_L8A8_UNORM;
	case GL_LUMINANCE:
		*internalformat = GL_LUMINANCE;
		return PIPE_FORMAT_L8_UNORM;
	case GL_ALPHA:
		*internalformat = GL_ALPHA;
		return PIPE_FORMAT_A8_UNORM;
	case GL_RED:
		*internalformat = half ? GL_R16F : GL_R8;
		return half ? PIPE_FORMAT_R16_FLOAT : PIPE_FORMAT_R8_UNORM;
	case GL_RG:
		*internalformat = half ? GL_RG16F : GL_RG8;
		return half ? PIPE_FORMAT_R16G16_FLOAT : PIPE_FORMAT_R8G8_UNORM;
	case GL_RGB10_A2:
		/* probe132: 'w30r' surfaces (30-bit RGB, 2 unused bits) */
		*internalformat = GL_RGB10_A2;
		return PIPE_FORMAT_B10G10R10A2_UNORM;
	default:
		return PIPE_FORMAT_NONE;
	}
}

static enum pipe_format
surface_format(uint32_t fourcc, size_t bpe, unsigned *internalformat)
{
	switch (fourcc) {
	case 0:                 /* CA's own render surfaces carry no format */
		return bpe == 4 ? gl_format(GL_BGRA_EXT, GL_UNSIGNED_BYTE, internalformat) :
		       bpe == 8 ? gl_format(GL_RGBA, GL_HALF_FLOAT, internalformat) :
		       bpe == 1 ? gl_format(GL_RED, GL_UNSIGNED_BYTE, internalformat) : PIPE_FORMAT_NONE;
	case 'LA08':
		return gl_format(GL_LUMINANCE_ALPHA, GL_UNSIGNED_BYTE, internalformat);
	case 'A008':
		return gl_format(GL_ALPHA, GL_UNSIGNED_BYTE, internalformat);
	case 'BGRA':
		*internalformat = GL_RGBA8;
		return PIPE_FORMAT_B8G8R8A8_UNORM;
	case 'RGBA':
		*internalformat = GL_RGBA8;
		return PIPE_FORMAT_R8G8B8A8_UNORM;
	case 'RGhA':
		*internalformat = GL_RGBA16F;
		return PIPE_FORMAT_R16G16B16A16_FLOAT;
	case 'L008':
		*internalformat = GL_R8;
		return PIPE_FORMAT_R8_UNORM;
	case 'L016':
		*internalformat = GL_RG8;
		return PIPE_FORMAT_R8G8_UNORM;
	case 'w30r':
		/* probe132: 30-bit RGB (10 bits per component, 2 unused) */
		return gl_format(GL_RGB10_A2, GL_UNSIGNED_INT_2_10_10_10_REV, internalformat);
	default:
		return PIPE_FORMAT_NONE;
	}
}

/* fourcc as 4 printable characters ('.' for the rest) */
#define FCC_C(c) ((c) >= 0x20 && (c) < 0x7f ? (c) : '.')
#define FCC(f) FCC_C((f) >> 24), FCC_C(((f) >> 16) & 0xff), FCC_C(((f) >> 8) & 0xff), FCC_C((f) & 0xff)

/*
 * One Mesa resource per surface (and format): CA renders into a surface
 * through one texture (attachImage) and samples it through another
 * (texImageIOSurface); as separate resources Mesa could run the reading
 * batch before the writing one (App Library pods, CC tiles, vibrant glyphs).
 * ponytail: 32 entries, least recently used dropped; a dropped entry keeps
 * nothing alive, a freed surface's pages stay imported until then.
 */
struct surf_res {
	uint32_t id, w, h, pitch;
	enum pipe_format format;
	uintptr_t base;
	struct pipe_resource *res;
	uint64_t used;
};
#define SURF_RES_MAX 32
static struct surf_res surf_res[SURF_RES_MAX];
static uint64_t surf_res_clock;

static bool
surf_res_same(const struct surf_res *a, const struct surf_res *b)
{
	return a->id == b->id && a->format == b->format && a->w == b->w && a->h == b->h && a->pitch == b->pitch &&
	       a->base == b->base;
}

/* a new reference to the cached resource, or NULL */
static struct pipe_resource *
surf_res_get(const struct surf_res *key)
{
	for (int i = 0; i < SURF_RES_MAX; i++) {
		if (surf_res[i].res != NULL && surf_res_same(&surf_res[i], key)) {
			struct pipe_resource *res = NULL;
			surf_res[i].used = ++surf_res_clock;
			pipe_resource_reference(&res, surf_res[i].res);
			return res;
		}
	}
	return NULL;
}

static void
surf_res_put(const struct surf_res *key, struct pipe_resource *res)
{
	if (res == NULL) {
		return;
	}
	int victim = 0;
	for (int i = 1; i < SURF_RES_MAX; i++) {
		if (surf_res[i].used < surf_res[victim].used) {
			victim = i;
		}
	}
	pipe_resource_reference(&surf_res[victim].res, NULL);
	surf_res[victim] = *key;
	surf_res[victim].used = ++surf_res_clock;
	pipe_resource_reference(&surf_res[victim].res, res);
}


static void
set_swizzle(GLenum target, bool argb)
{
	GLuint tex = unit_held[active_unit()];
	if (tex >= TEXSZ_MAX || tex_argb[tex] == argb) {
		return;
	}
	tex_argb[tex] = argb;
	glTexParameteri(target, GL_TEXTURE_SWIZZLE_R, argb ? GL_ALPHA : GL_RED);
	glTexParameteri(target, GL_TEXTURE_SWIZZLE_G, argb ? GL_BLUE : GL_GREEN);
	glTexParameteri(target, GL_TEXTURE_SWIZZLE_B, argb ? GL_GREEN : GL_BLUE);
	glTexParameteri(target, GL_TEXTURE_SWIZZLE_A, argb ? GL_RED : GL_ALPHA);
}

/* GL upload format/type of a surface CA gave none for (as surface_format) */
static void
upload_format(uint32_t fourcc, size_t bpe, GLenum *format, GLenum *type)
{
	*type = GL_UNSIGNED_BYTE;
	switch (fourcc) {
	case 0:
		*format = bpe == 4 ? GL_BGRA_EXT : bpe == 8 ? GL_RGBA : bpe == 1 ? GL_RED : 0;
		*type = bpe == 8 ? GL_HALF_FLOAT : GL_UNSIGNED_BYTE;
		break;
	case 'LA08': *format = GL_LUMINANCE_ALPHA; break;
	case 'A008': *format = GL_ALPHA; break;
	case 'BGRA': *format = GL_BGRA_EXT; break;
	case 'RGBA': *format = GL_RGBA; break;
	case 'RGhA': *format = GL_RGBA; *type = GL_HALF_FLOAT; break;
	case 'L008': *format = GL_RED; break;
	case 'L016': *format = GL_RG; break;
	case 'w30r': *format = GL_RGBA; *type = GL_UNSIGNED_INT_2_10_10_10_REV; break;
	default: *format = 0;
	}
}

/*
 * Rows the GPU cannot sample in place (A5xx pitch is 64-byte aligned; CA's
 * own bitmaps are not): copied into the texture instead.
 * ponytail: a snapshot, later CPU writes to the surface are not seen (CA's
 * images are immutable).
 */
static bool
copy_surface(IOSurfaceRef s, GLenum target, GLenum format, GLenum type, size_t w, size_t h, size_t pitch,
    const char *why)
{
	size_t bpe = IOSurfaceGetBytesPerElement(s);
	const void *base = IOSurfaceGetBaseAddress(s);
	if (base == NULL || bpe == 0 || pitch % bpe != 0) {
		sweet_drm_log("sweetgl: %s: surface %u %zux%zu pitch %zu: cannot copy", why, IOSurfaceGetID(s), w, h, pitch);
		return false;
	}
	GLuint tex = unit_held[active_unit()];
	struct copied *cp = tex < TEXSZ_MAX ? &copies[tex] : NULL;
	/*
	 * probe132: a failed attachImage (probe131's surface 19, 'w30r') leaves
	 * GL_INVALID_FRAMEBUFFER_OPERATION pending from the draws to the
	 * incomplete FBO; the single glGetError() below then blamed the next,
	 * successful upload.  Drain first and report only this copy's error.
	 */
	unsigned stale = 0;
	while (glGetError() != GL_NO_ERROR) {
		stale++;
	}
	if (stale != 0) {
		static unsigned stale_logged;
		if (stale_logged++ < 8) {
			sweet_drm_log("sweetgl: %s: drained %u stale GL error%s before surface %u copy",
			    why, stale, stale == 1 ? "" : "s", IOSurfaceGetID(s));
		}
	}
	GLint row = 0, align = 4, skip_rows = 0, skip_pixels = 0;
	uint32_t seed = IOSurfaceGetSeed(s);
	glGetIntegerv(GL_UNPACK_ROW_LENGTH, &row);
	glGetIntegerv(GL_UNPACK_ALIGNMENT, &align);
	glGetIntegerv(GL_UNPACK_SKIP_ROWS, &skip_rows);
	glGetIntegerv(GL_UNPACK_SKIP_PIXELS, &skip_pixels);
	glPixelStorei(GL_UNPACK_ROW_LENGTH, (GLint)(pitch / bpe));
	glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
	glPixelStorei(GL_UNPACK_SKIP_ROWS, 0);
	glPixelStorei(GL_UNPACK_SKIP_PIXELS, 0);
	GLint ifmt = format == GL_RED ? GL_R8 : format == GL_RG ? GL_RG8 :
	    type == GL_HALF_FLOAT ? GL_RGBA16F : (GLint)format;
	/*
	 * probe132: refresh the same surface's texture in place.  The old
	 * glTexImage2D reallocated the storage on every refresh, which also
	 * detached the texture from any FBO CA had bound to it.
	 */
	bool in_place = cp != NULL && cp->surface == s && cp->alloc_w == (GLsizei)w &&
	    cp->alloc_h == (GLsizei)h && cp->ifmt == ifmt && cp->format == format && cp->type == type;
	if (in_place) {
		glTexSubImage2D(target, 0, 0, 0, (GLsizei)w, (GLsizei)h, format, type, base);
	} else {
		glTexImage2D(target, 0, ifmt, (GLsizei)w, (GLsizei)h, 0, format, type, base);
	}
	GLenum e = glGetError();
	glPixelStorei(GL_UNPACK_ROW_LENGTH, row);
	glPixelStorei(GL_UNPACK_ALIGNMENT, align);
	glPixelStorei(GL_UNPACK_SKIP_ROWS, skip_rows);
	glPixelStorei(GL_UNPACK_SKIP_PIXELS, skip_pixels);
	tex_size_bound(target, 0, (GLsizei)w, (GLsizei)h);
	surf_tex_forget(tex);
	bool empty = surface_is_empty((const uint8_t *)base, pitch, h);
	if (tex < TEXSZ_MAX) {
		struct copied *c = &copies[tex];
		if (c->surface != s) {
			CFRetain(s);
			copy_forget(tex);
			c->surface = s;
			c->empty_tries = 0;
			c->empty_ms = 0;
		}
		c->seed = seed;
		c->format = format;
		c->type = type;
		c->ifmt = ifmt;
		c->alloc_w = (GLsizei)w;
		c->alloc_h = (GLsizei)h;
		c->empty = empty ? 1 : 0;
	}
	/*
	 * probe130: the first copy of every surface is logged without
	 * SWEETGL_TRACE, so icons that are copied empty are visible in the
	 * boot log.
	 */
	static unsigned copy_logged;
	if (why != NULL && strcmp(why, "refresh") != 0 && copy_logged < 32) {
		copy_logged++;
		sweet_drm_log("sweetgl: copy surf %u tex %u %zux%zu pitch %zu fmt %#x/%#x seed %u empty %d (%s)",
		    IOSurfaceGetID(s), tex, w, h, pitch, format, type, seed, empty, why);
	}
	size_t lit = 0, any = 0;
	const uint8_t *b8 = base, *mid = b8 + (h / 2) * pitch;
	for (size_t i = 0; trace_left > 0 && i < pitch * h; i++) {
		lit += i % bpe == bpe - 1 && b8[i] != 0;
		any += b8[i] != 0;
	}
	TRACE("%s surf %u tex %u %zux%zu pitch %zu fmt %#x/%#x copied (seed %u, %zu of %zu last bytes set, %zu bytes set, "
	    "mid row %02x%02x%02x%02x %02x%02x%02x%02x %02x%02x%02x%02x %02x%02x%02x%02x), err %#x",
	    why, IOSurfaceGetID(s), tex, w, h, pitch, format, type, seed, lit, pitch * h / bpe, any,
	    mid[0], mid[1], mid[2], mid[3], mid[4], mid[5], mid[6], mid[7], mid[8], mid[9], mid[10], mid[11],
	    mid[12], mid[13], mid[14], mid[15], e);
	if (e != GL_NO_ERROR) {
		sweet_drm_log("sweetgl: %s: surface %u %zux%zu pitch %zu fmt %#x/%#x: copy error %#x", why,
		    IOSurfaceGetID(s), w, h, pitch, format, type, e);
	}
	return e == GL_NO_ERROR;
}

/*
 * probe135: every home-screen icon is a 180x180 format-0 surface that CA
 * creates in backboardd, clears, imports and samples, but never gives any
 * content (probe134: CPU and GPU reads are all zero 1.5 s and 6 s after
 * import, no producer, no port handoff).  Until the icon image path is
 * fixed, paint a visible per-surface placeholder into the blank surface
 * before the EGLImage import.  IOSurfaceLock/Unlock is what flushes the
 * CPU writes to the GPU (the same dc civac loop CA's own unlock uses), so
 * do not fill without it.  A surface someone else already filled is left
 * alone; the scan fails at the first non-zero pixel.
 *
 * probe135 first boot: CA passes a GL format for these surfaces, so the
 * old argb-only gate never fired.  Gate on the geometry and write the
 * byte order the texture actually uses (BGRA when CA names a format,
 * A,B,G,R for CA's format-less images).  The first boot is also why the
 * incoming format is logged once per filled surface.
 */
static bool
icon_placeholder_fill(IOSurfaceRef s, size_t w, size_t h, size_t pitch, uint32_t fourcc,
    bool argb, GLenum gl_format_in, GLenum gl_type_in)
{
	static uint32_t filled[64];
	static unsigned nfilled;
	/* final RGB order; written B,G,R,A or A,B,G,R below */
	static const uint8_t colors[8][3] = {
		{ 0x2f, 0x7c, 0xf6 },   /* blue */
		{ 0x34, 0xc7, 0x59 },   /* green */
		{ 0xff, 0x3b, 0x30 },   /* red */
		{ 0xff, 0x95, 0x00 },   /* orange */
		{ 0xaf, 0x52, 0xde },   /* purple */
		{ 0x30, 0xb0, 0xc7 },   /* teal */
		{ 0xff, 0x2d, 0x55 },   /* pink */
		{ 0xff, 0xcc, 0x00 },   /* yellow */
	};
	if (w != 180 || h != 180 || fourcc != 0 || pitch < w * 4) {
		return false;
	}
	uint32_t id = IOSurfaceGetID(s);
	for (unsigned i = 0; i < nfilled; i++) {
		if (filled[i] == id) {
			return false;
		}
	}
	uint8_t *base = IOSurfaceGetBaseAddress(s);
	if (base == NULL) {
		return false;
	}
	const uint32_t *words = (const uint32_t *)base;
	size_t pixels = w * h, px;
	for (px = 0; px < pixels; px++) {
		if (words[px] != 0) {
			break;
		}
	}
	if (px < pixels) {
		return false;
	}
	if (IOSurfaceLock(s, 0, NULL) != 0) {
		sweet_drm_log("sweetgl: probe135 cannot lock blank icon surf %u", id);
		return false;
	}
	/* recheck for content after taking the lock */
	for (px = 0; px < pixels; px++) {
		if (words[px] != 0) {
			break;
		}
	}
	if (px < pixels) {
		IOSurfaceUnlock(s, 0, NULL);
		return false;
	}
	const uint8_t *c = colors[id & 7];
	/*
	 * The byte order is the one CA's shader samples: GL_RGBA is R,G,B,A,
	 * GL_BGRA_EXT is B,G,R,A and the unlabelled format-0 images are
	 * A,B,G,R in memory.  CA passes GL_RGBA for the icon surfaces.
	 */
	enum { BYTE_RGBA, BYTE_BGRA, BYTE_ABGR } order =
	    argb ? BYTE_ABGR : gl_format_in == GL_BGRA_EXT ? BYTE_BGRA : BYTE_RGBA;
	unsigned cr = c[0], cg = c[1], cb = c[2];
	size_t margin = 6, radius = 30;
	size_t ring_in = 36, ring_out = 44;
	for (size_t y = 0; y < h; y++) {
		uint8_t *row = base + y * pitch;
		/* lighter towards the top, full colour at the bottom */
		unsigned mixw = (unsigned)(h - 1 - y) * 128 / (h - 1);
		unsigned dim = 168 + (unsigned)y * 87 / (h - 1);
		unsigned gr = cr * dim / 255, gg = cg * dim / 255, gb = cb * dim / 255;
		gr += (255 - gr) * mixw / 255;
		gg += (255 - gg) * mixw / 255;
		gb += (255 - gb) * mixw / 255;
		for (size_t x = 0; x < w; x++) {
			uint8_t *p = row + x * 4;
			int dx = 0, dy = 0;
			if (x < margin + radius) {
				dx = (int)(margin + radius - x);
			} else if (x > w - 1 - margin - radius) {
				dx = (int)(x - (w - 1 - margin - radius));
			}
			if (y < margin + radius) {
				dy = (int)(margin + radius - y);
			} else if (y > h - 1 - margin - radius) {
				dy = (int)(y - (h - 1 - margin - radius));
			}
			if (x < margin || x >= w - margin || y < margin || y >= h - margin ||
			    dx * dx + dy * dy > (int)(radius * radius)) {
				p[0] = p[1] = p[2] = p[3] = 0;
				continue;
			}
			unsigned r = gr, g = gg, b = gb;
			/* white ring so the placeholder is unmistakable */
			int rx = (int)x - (int)(w / 2), ry = (int)y - (int)(h / 2);
			unsigned d2 = (unsigned)(rx * rx + ry * ry);
			if (d2 >= ring_in * ring_in && d2 <= ring_out * ring_out) {
				r = g = b = 250;
			}
			if (order == BYTE_ABGR) {
				p[0] = 255;     /* A */
				p[1] = (uint8_t)b;
				p[2] = (uint8_t)g;
				p[3] = (uint8_t)r;
			} else if (order == BYTE_BGRA) {
				p[0] = (uint8_t)b;
				p[1] = (uint8_t)g;
				p[2] = (uint8_t)r;
				p[3] = 255;     /* A */
			} else {
				p[0] = (uint8_t)r;
				p[1] = (uint8_t)g;
				p[2] = (uint8_t)b;
				p[3] = 255;     /* A */
			}
		}
	}
	IOSurfaceUnlock(s, 0, NULL);
	if (nfilled < 64) {
		filled[nfilled++] = id;
	}
	sweet_drm_log("sweetgl: probe135 filled blank icon surf %u %zux%zu pitch %zu gl %#x/%#x argb %d color %u",
	    id, w, h, pitch, gl_format_in, gl_type_in, argb, id & 7);
	return true;
}

/* The surface's pages as the storage of the texture bound to target. */
static bool
bind_surface(IOSurfaceRef s, GLenum target, GLenum format, GLenum type, uint32_t plane, const char *why)
{
	static int logged;
	uint32_t fourcc = IOSurfaceGetPixelFormat(s);
	size_t w = IOSurfaceGetWidthOfPlane(s, plane), h = IOSurfaceGetHeightOfPlane(s, plane);
	size_t pitch = IOSurfaceGetBytesPerRowOfPlane(s, plane);
	struct sgl_image img = {0};
	bool multi = IOSurfaceGetPlaneCount(s) > 1 || plane != 0;   /* ponytail: YUV surfaces not yet */
	img.format = format && !multi ? gl_format(format, type, &img.internalformat) : PIPE_FORMAT_NONE;
	if (img.format == PIPE_FORMAT_NONE && !multi) {
		img.format = surface_format(fourcc, IOSurfaceGetBytesPerElementOfPlane(s, plane), &img.internalformat);
	}
	/*
	 * CA's own 32-bit images without an IOSurface format (attached, no GL
	 * format) are A,B,G,R in memory (the Settings "+" circle, systemBlue:
	 * fc fc 79 00) and sampled as RGBA by its shaders.
	 */
	bool argb = format == 0 && fourcc == 0 && !multi && IOSurfaceGetBytesPerElement(s) == 4;
	GLenum in_format = format, in_type = type;
	if (argb) {
		format = GL_RGBA;
		type = GL_UNSIGNED_BYTE;
		img.format = gl_format(format, type, &img.internalformat);
	}
	/* probe135: the blank 180x180 home-screen icons get a visible fallback */
	icon_placeholder_fill(s, w, h, pitch, fourcc, argb, in_format, in_type);
	set_swizzle(target, argb);
	/*
	 * probe132: the old gate copied every surface whose pitch was not a
	 * multiple of 64.  Bifrost (arch 6) linear rows only need pixel
	 * alignment, and the icon surfaces (180x180, pitch 720) are exactly
	 * the ones whose GPU renders must land in the IOSurface rather than in
	 * a private CPU-fed texture.  Import first for every single-plane
	 * surface; keep the CPU copy as the fallback when Mesa rejects the
	 * layout or the format has no GL/PIPE mapping.
	 */
	bool can_copy = !multi;
	GLenum copy_format = format, copy_type = type;
	if (can_copy && copy_format == 0) {
		upload_format(fourcc, IOSurfaceGetBytesPerElement(s), &copy_format, &copy_type);
	}
	uint32_t handle = 0;
	uint64_t size = 0;
	const char *step = img.format == PIPE_FORMAT_NONE ? "format" : "kernel import";
	struct surf_res key = {
		.id = IOSurfaceGetID(s),
		.format = img.format,
		.w = (uint32_t)w,
		.h = (uint32_t)h,
		.pitch = (uint32_t)pitch,
		.base = (uintptr_t)IOSurfaceGetBaseAddressOfPlane(s, plane),
	};
	img.res = img.format != PIPE_FORMAT_NONE ? surf_res_get(&key) : NULL;
	if (img.res == NULL && img.format != PIPE_FORMAT_NONE &&
	    sweet_drm_import_iosurface(IOSurfaceGetID(s), (uint64_t)(uintptr_t)IOSurfaceGetBaseAddress(s),
	    &handle, &size) == 0) {
		int prime = sweet_drm_handle_to_fd(handle);
		if (prime < 0) {
			sweet_drm_close_handle(handle);
			step = "prime fd";
		} else {
			struct pipe_screen *screen = sweetgl_screen();
			struct pipe_resource templ = {
				.target = PIPE_TEXTURE_2D,
				.format = img.format,
				.width0 = (uint32_t)w,
				.height0 = (uint16_t)h,
				.depth0 = 1,
				.array_size = 1,
				.bind = PIPE_BIND_SAMPLER_VIEW | PIPE_BIND_RENDER_TARGET | PIPE_BIND_SHARED,
			};
			struct winsys_handle wh = {
				/* panfrost imports by fd only: the prime stands for the kernel bo */
				.type = WINSYS_HANDLE_TYPE_FD,
				.handle = (unsigned)prime,
				.stride = (unsigned)pitch,
				/* client-memory surfaces start inside their first page (kernel 0157) */
				.offset = (unsigned)((uintptr_t)IOSurfaceGetBaseAddressOfPlane(s, plane) & vm_page_mask),
				.format = img.format,
				.modifier = DRM_FORMAT_MOD_LINEAR,
			};
			{
				static int imports_logged;
				if (imports_logged++ < 8) {
					sweet_drm_log("sweetgl: import surf %u %zux%zu plane %u whandle stride %u off %llu mod %#llx fmt %d",
					    IOSurfaceGetID(s), w, h, plane, wh.stride,
					    (unsigned long long)wh.offset,
					    (unsigned long long)wh.modifier, img.format);
				}
			}
			/* the resource takes the kernel bo; the prime fd is ours to close */
			step = "mesa layout";
			img.res = screen->resource_from_handle(screen, &templ, &wh, PIPE_HANDLE_USAGE_FRAMEBUFFER_WRITE);
			sweet_drm_close_fd(prime);
			surf_res_put(&key, img.res);
		}
	}
	if (img.res == NULL) {
		if (can_copy && copy_format != 0) {
			static unsigned fallback_logged;
			if (fallback_logged++ < 16) {
				sweet_drm_log("sweetgl: %s: surface %u %c%c%c%c %zux%zu pitch %zu plane %u: "
				    "%s failed, CPU copy", why, IOSurfaceGetID(s), FCC(fourcc), w, h, pitch,
				    plane, step);
			}
			return copy_surface(s, target, copy_format, copy_type, w, h, pitch, why);
		}
		if (logged++ < 50) {
			sweet_drm_log("sweetgl: %s: surface %u %c%c%c%c %zux%zu pitch %zu plane %u: %s failed",
			    why, IOSurfaceGetID(s), FCC(fourcc), w, h, pitch, plane, step);
		}
		return false;
	}
	GLuint tex = unit_held[active_unit()];
	copy_forget(tex);
	_mesa_EGLImageTargetTexture2DOES(target, (GLeglImageOES)&img);
	GLenum e = glGetError();
	tex_size_bound(target, 0, (GLsizei)w, (GLsizei)h);
	pipe_resource_reference(&img.res, NULL);
	if (e == GL_NO_ERROR && tex > 0 && tex < TEXSZ_MAX) {
		surf_tex_note(tex, s, (GLsizei)w, (GLsizei)h);
		uint8_t c[4];
		surf_tex_cpu_center(s, w, h, pitch, c);
		static unsigned probe_import_logged;
		if (probe_import_logged++ < 24) {
			sweet_drm_log("sweetgl: probe133 import tex %u surf %u %zux%zu pitch %zu fmt %d "
			    "cpu %02x%02x%02x%02x", tex, IOSurfaceGetID(s), w, h, pitch, img.format,
			    c[0], c[1], c[2], c[3]);
		}
	}
	if (trace_left > 0) {
		const uint8_t *base = IOSurfaceGetBaseAddress(s);
		const uint8_t *c = base ? base + (h / 2) * pitch + (w / 2) * IOSurfaceGetBytesPerElement(s) : NULL;
		GLint tex = 0;
		glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex);
		TRACE("%s surf %u %c%c%c%c %zux%zu pitch %zu fmt %#x/%#x -> pipe %d tex %d, center %02x%02x%02x%02x, err %#x",
		    why, IOSurfaceGetID(s), FCC(fourcc),
		    w, h, pitch, format, type, img.format, tex, c ? c[0] : 0, c ? c[1] : 0, c ? c[2] : 0, c ? c[3] : 0, e);
	}
	if (e != GL_NO_ERROR && logged++ < 50) {
		sweet_drm_log("sweetgl: %s: surface %u %zux%zu pitch %zu: EGLImageTargetTexture2D error %#x", why,
		    IOSurfaceGetID(s), w, h, pitch, e);
	}
	return e == GL_NO_ERROR;
}

/* ---- EAGLContext ---- */

static id
m_init(id self, SEL cmd, NSUInteger api, id props)
{
	struct sweetgl_ctx *ctx = api >= 2 && sweetgl_init() ? sweetgl_create((int)api, NULL) : NULL;
	struct sgl_context *c = ctx ? calloc(1, sizeof(*c)) : NULL;
	int slot = -1;
	pthread_mutex_lock(&ctx_lock);
	for (int i = 0; i < MAX_CTX && slot < 0 && c; i++) {
		if (ctxs[i] == NULL) {
			slot = i;
			ctxs[i] = c;
		}
	}
	if (slot >= 0) {
		c->rctx = c;
		memcpy(c->disp, sgl_dispatch, sizeof(c->disp));
		c->eagl = self;
		c->api = (unsigned)api;
		c->ctx = ctx;
	}
	pthread_mutex_unlock(&ctx_lock);
	if (slot < 0) {
		free(c);
		sweetgl_destroy(ctx);
		sweet_drm_log("sweetgl: EAGLContext API %lu: no Mesa context, Apple's EAGL instead", (unsigned long)api);
		return ((id(*)(id, SEL, NSUInteger, id))orig_init)(self, cmd, api, props);
	}
	sweet_drm_log("sweetgl: EAGLContext %p API %lu on Mesa (GLI %p)", self, (unsigned long)api, c);
	return self;
}

static void
m_dealloc(id self, SEL cmd)
{
	struct sgl_context *c = lookup(self);
	if (c == NULL) {
		((void (*)(id, SEL))orig_dealloc)(self, cmd);
		return;
	}
	pthread_mutex_lock(&ctx_lock);
	for (int i = 0; i < MAX_CTX; i++) {
		if (ctxs[i] == c) {
			ctxs[i] = NULL;
		}
	}
	pthread_mutex_unlock(&ctx_lock);
	if (sgl_current == c) {
		sgl_bind(NULL);
	}
	sweetgl_destroy(c->ctx);
	free(c);
	/* EAGLContext's own init never ran: skip its dealloc */
	struct objc_super sup = {self, class_getSuperclass(objc_getClass("EAGLContext"))};
	((void (*)(struct objc_super *, SEL))objc_msgSendSuper)(&sup, cmd);
}

static NSUInteger
m_api(id self, SEL cmd)
{
	struct sgl_context *c = lookup(self);
	return c ? c->api : ((NSUInteger(*)(id, SEL))orig_api)(self, cmd);
}

static BOOL
m_set_param(id self, SEL cmd, uint32_t pname, const int32_t *value)
{
	if (lookup(self) == NULL) {
		return ((BOOL(*)(id, SEL, uint32_t, const int32_t *))orig_set_param)(self, cmd, pname, value);
	}
	sweet_drm_log("sweetgl: setParameter %#x to %d (ignored)", pname, value ? *value : 0);
	return YES;
}

static void *
m_macro(id self, SEL cmd)
{
	struct sgl_context *c = lookup(self);
	return c ? (void *)c : ((void *(*)(id, SEL))orig_macro)(self, cmd);
}

static BOOL
m_tex_iosurface(id self, SEL cmd, IOSurfaceRef s, NSUInteger target, NSUInteger internalformat, uint32_t width,
    uint32_t height, NSUInteger format, NSUInteger type, uint32_t plane, BOOL invert)
{
	struct sgl_context *c = lookup(self);
	if (c == NULL) {
		return ((BOOL(*)(id, SEL, IOSurfaceRef, NSUInteger, NSUInteger, uint32_t, uint32_t, NSUInteger,
		    NSUInteger, uint32_t, BOOL))orig_tex_iosurface)(self, cmd, s, target, internalformat, width,
		    height, format, type, plane, invert);
	}
	SGL_CUR(c);
	return bind_surface(s, SGL_TGT((GLenum)target), (GLenum)format, (GLenum)type, plane, "texImageIOSurface");
}

static BOOL
m_attach(id self, SEL cmd, NSUInteger target, IOSurfaceRef s, BOOL inverted)
{
	struct sgl_context *c = lookup(self);
	if (c == NULL) {
		return ((BOOL(*)(id, SEL, NSUInteger, IOSurfaceRef, BOOL))orig_attach)(self, cmd, target, s, inverted);
	}
	SGL_CUR(c);
	return bind_surface(s, SGL_TGT((GLenum)target), 0, 0, 0, "attachImage");
}

static __thread id current_eagl;

static BOOL
m_set_current(id cls, SEL cmd, id eagl)
{
	struct sgl_context *c = lookup(eagl);
	if (c) {
		sgl_bind(c);
		current_eagl = eagl;
		return YES;
	}
	if (sgl_current) {
		sgl_bind(NULL);
	}
	current_eagl = nil;
	return ((BOOL(*)(id, SEL, id))orig_set_current)(cls, cmd, eagl);
}

static id
m_current(id cls, SEL cmd)
{
	return current_eagl ? current_eagl : ((id(*)(id, SEL))orig_current)(cls, cmd);
}

static IMP
swap(Class cls, const char *sel, void *imp)
{
	Method m = class_getInstanceMethod(cls, sel_registerName(sel));
	if (m == NULL) {
		sweet_drm_log("sweetgl: EAGLContext has no %s", sel);
		return NULL;
	}
	return method_setImplementation(m, (IMP)imp);
}

/*
 * Research hook (SWEETGL_TRACE): which image formats CA's GL renderer asks
 * its format table for (QuartzCore 0x18840433c in dsc-8: (ctx, format,
 * flag, &internalformat, &format, &type, &flags, &x)), with the caller.
 * The first 4 instructions become a jump here; they are replayed before
 * continuing. Needs cs_enforcement_disable (text page written).
 */
#include <mach/mach.h>
extern const void *_dyld_get_shared_cache_range(size_t *length);
void sgl_fmt_log(uint32_t fmt, uint32_t flag, uint64_t caller);
uint64_t sgl_fmt_cont;
static uint64_t sgl_cache_slide;
/* QuartzCore may sit at a constant offset from the sailfish addresses below (a510f: +0x4000) */
static int64_t sgl_qc_delta;
static bool sgl_qc_ok;
static uint64_t sgl_qc_slide(void);

void
sgl_fmt_log(uint32_t fmt, uint32_t flag, uint64_t caller)
{
	static uint64_t seen[256];
	static int n;
	uint64_t key = (uint64_t)fmt << 48 ^ (uint64_t)flag << 40 ^ (caller - sgl_cache_slide);
	for (int i = 0; i < n; i++) {
		if (seen[i] == key) {
			return;
		}
	}
	if (n < 256) {
		seen[n++] = key;
		sweet_drm_log("sweetgl: CA format %u flag %u from %#llx", fmt, flag,
		    (unsigned long long)(caller - sgl_cache_slide));
	}
}

__attribute__((naked)) static void
sgl_fmt_hook(void)
{
	__asm__ volatile(
	    "stp x29, x30, [sp, #-96]!\n"
	    "mov x29, sp\n"
	    "stp x0, x1, [sp, #16]\n"
	    "stp x2, x3, [sp, #32]\n"
	    "stp x4, x5, [sp, #48]\n"
	    "stp x6, x7, [sp, #64]\n"
	    "mov x0, x1\n"
	    "mov x1, x2\n"
	    "mov x2, x30\n"
	    "bl _sgl_fmt_log\n"
	    "ldp x0, x1, [sp, #16]\n"
	    "ldp x2, x3, [sp, #32]\n"
	    "ldp x4, x5, [sp, #48]\n"
	    "ldp x6, x7, [sp, #64]\n"
	    "ldp x29, x30, [sp], #96\n"
	    "str wzr, [x5]\n"
	    "str wzr, [x4]\n"
	    "str wzr, [x3]\n"
	    "strb wzr, [x6]\n"
	    "adrp x16, _sgl_fmt_cont@PAGE\n"
	    "ldr x16, [x16, _sgl_fmt_cont@PAGEOFF]\n"
	    "br x16\n");
}

/*
 * Research entry hooks: log calls of QuartzCore renderer functions (first
 * calls in full, then counts), replaying the 4 overwritten prologue
 * instructions (position independent stack stores only).
 */
#define SGL_HOOKS 12
static const struct {
	uint64_t addr;          /* dsc-8, unslid */
	uint32_t code[4];
	const char *name;
} sgl_hook_def[SGL_HOOKS] = {
	{0x188424e54, {0xd103c3ff, 0x6d072beb, 0x6d0823e9, 0xa9096ffc}, "emit_filter"},
	{0x188427248, {0x6db923e9, 0xa9016ffc, 0xa90267fa, 0xa9035ff8}, "render_vibrant_color_matrix"},
	{0x188427018, {0xd102c3ff, 0x6d0533ed, 0x6d062beb, 0x6d0723e9}, "render_vibrant_filter"},
	{0x1883900d0, {0xa9bc5ff8, 0xa90157f6, 0xa9024ff4, 0xa9037bfd}, "filter_node"},
	{0x188372f74, {0xd10703ff, 0x6d1523e9, 0xa9166ffc, 0xa91767fa}, "MaskNode::apply"},
	{0x18834d888, {0x6db63bef, 0x6d0133ed, 0x6d022beb, 0x6d0323e9}, "prepare_filters"},
	{0x18834f480, {0xd10303ff, 0x6d0623e9, 0xa90767fa, 0xa9085ff8}, "emit_filter_quads_color"},
	{0x1882d30b8, {0xd10243ff, 0x6d0323e9, 0xa90467fa, 0xa9055ff8}, "render_background"},
	{0x188311534, {0x6db923e9, 0xa9016ffc, 0xa90267fa, 0xa9035ff8}, "render_solid_background"},
	{0x1884d504c, {0xd10483ff, 0x6d0d23e9, 0xa90e6ffc, 0xa90f57f6}, "fill_round_rect"},
	{0x1882f1298, {0xd10203ff, 0xa9045ff8, 0xa90557f6, 0xa9064ff4}, "fill_color_rect"},
	{0x1884af0d8, {0xa9ba6ffc, 0xa90167fa, 0xa9025ff8, 0xa90357f6}, "create_shader"},
};
uint64_t sgl_hook_cont[SGL_HOOKS];
void sgl_hook_log(uint64_t id, uint64_t x0, uint64_t x1, uint64_t x2, uint64_t x3, uint64_t lr);

void
sgl_hook_log(uint64_t id, uint64_t x0, uint64_t x1, uint64_t x2, uint64_t x3, uint64_t lr)
{
	static unsigned calls[SGL_HOOKS];
	static __thread int armed;
	unsigned c = ++calls[id];
	if (id == 7 || id == 8) {
		/* x1 OGL::Layer: +0x18 Render::Layer (bg colour float4 at +0x10, bounds 4 doubles at +0x40) */
		static unsigned shown;
		uint64_t rl = *(const uint64_t *)(uintptr_t)(x1 + 0x18);
		const double *b = (const double *)(uintptr_t)(rl + 0x40);
		const float *bg = (const float *)(uintptr_t)(rl + 0x10);
		armed = 0;
		if (b[2] >= 40 && b[2] <= 160 && b[2] == b[3] && shown++ < 600) {
			uint64_t gs = *(const uint64_t *)(uintptr_t)(x0 + 0x100);
			const __fp16 *g = (const __fp16 *)(uintptr_t)(gs + 0x20);
			const __fp16 *col = (const __fp16 *)(uintptr_t)x2;
			sweet_drm_log("sweetgl: %s L %#llx %gx%g bg %g,%g,%g,%g fl %#x/%#x mode %u gcol %g,%g,%g,%g arg %g,%g,%g,%g "
			    "from %#llx", id == 7 ? "bg" : "solid", (unsigned long long)x1, b[2], b[3], bg[0], bg[1], bg[2], bg[3],
			    *(const uint32_t *)(uintptr_t)(x1 + 0x20), *(const uint16_t *)(uintptr_t)(x1 + 0x24),
			    *(const uint8_t *)(uintptr_t)(x1 + 0x26), id == 8 ? (float)g[0] : 0.f, id == 8 ? (float)g[1] : 0.f,
			    id == 8 ? (float)g[2] : 0.f, id == 8 ? (float)g[3] : 0.f, id == 8 ? (float)col[0] : 0.f,
			    id == 8 ? (float)col[1] : 0.f, id == 8 ? (float)col[2] : 0.f, id == 8 ? (float)col[3] : 0.f,
			    (unsigned long long)(lr - sgl_cache_slide));
			armed = id == 8 ? 4 : 0;
		}
		return;
	}
	if (id == 11) {
		/* x1 GLShader: byte 0 = texture function (tex_fragment_shaders index); log each variant once */
		static uint8_t seen[256][16];
		static int n;
		const uint8_t *sh = (const uint8_t *)(uintptr_t)x1;
		for (int i = 0; i < n; i++) {
			if (memcmp(seen[i], sh, 16) == 0) {
				return;
			}
		}
		if (n < 256) {
			memcpy(seen[n++], sh, 16);
		}
		const char *const *tex = (const char *const *)(uintptr_t)(0x1d5b44a10ull + sgl_cache_slide + sgl_qc_delta);
		char hex[3 * 0x30 + 1];
		for (int i = 0; i < 0x30; i++) {
			snprintf(hex + 3 * i, 4, "%02x ", sh[i]);
		}
		const char *name = sh[0] < 90 ? tex[sh[0]] : NULL;
		if (name != NULL) {
			sweet_drm_log("sweetgl: create_shader fn %#x (%s): %s", sh[0], name, hex);
		} else {
			sweet_drm_log("sweetgl: create_shader fn %#x MISSING: %s", sh[0], hex);
		}
		return;
	}
	if (id == 9 || id == 10) {
		if (armed > 0) {
			armed--;
			uint64_t st = *(const uint64_t *)(uintptr_t)(x0 + 0x10);
			GLint fbv = 0, sc[4] = {0}, vp[4] = {0};
			glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fbv);
			glGetIntegerv(GL_SCISSOR_BOX, sc);
			glGetIntegerv(GL_VIEWPORT, vp);
			sweet_drm_log("sweetgl:   %s shader %u blend %u fb %d scissor %d %d,%d %dx%d vp %d,%d %dx%d from %#llx",
			    sgl_hook_def[id].name, *(const uint8_t *)(uintptr_t)(st + 0x10),
			    *(const uint8_t *)(uintptr_t)(st + 0x1b0), fbv, glIsEnabled(GL_SCISSOR_TEST), sc[0], sc[1], sc[2],
			    sc[3], vp[0], vp[1], vp[2], vp[3], (unsigned long long)(lr - sgl_cache_slide));
		}
		return;
	}
	if (id == 6) {
		/* x0 Context*, x1 Surface*: surface rect at +0x20 and the context clip shape */
		static unsigned shown;
		const int32_t *r = (const int32_t *)(uintptr_t)(x1 + 0x20);
		uint64_t clip = *(const uint64_t *)(uintptr_t)(*(const uint64_t *)(uintptr_t)(x0 + 0x100) + 8);
		if (x1 != 0 && r[2] >= 60 && r[2] <= 700 && r[3] >= 60 && r[3] <= 700 && shown++ < 300) {
			if (clip & 1 || clip == 0) {
				sweet_drm_log("sweetgl: quads_color #%u surface %d,%d %dx%d clip %#llx", c, r[0], r[1], r[2], r[3],
				    (unsigned long long)clip);
			} else {
				const int32_t *sh = (const int32_t *)(uintptr_t)clip;
				sweet_drm_log("sweetgl: quads_color #%u surface %d,%d %dx%d clip type %d [%d %d %d %d %d]", c, r[0],
				    r[1], r[2], r[3], sh[1], sh[5], sh[6], sh[7], sh[8], sh[9]);
			}
		}
	}
	if (c <= 12 || (c & (c - 1)) == 0) {
		sweet_drm_log("sweetgl: hook %s #%u from %#llx x0 %#llx x1 %#llx x2 %#llx x3 %#llx", sgl_hook_def[id].name, c,
		    (unsigned long long)(lr - sgl_cache_slide), (unsigned long long)x0, (unsigned long long)x1,
		    (unsigned long long)x2, (unsigned long long)x3);
	}
}

#define SGL_HOOK_STUB(n, w0, w1, w2, w3)                                                        \
	__attribute__((naked)) static void sgl_hook_stub##n(void)                               \
	{                                                                                       \
		__asm__ volatile(                                                               \
		    "stp x29, x30, [sp, #-224]!\n"                                              \
		    "mov x29, sp\n"                                                             \
		    "stp x0, x1, [sp, #16]\n"                                                   \
		    "stp x2, x3, [sp, #32]\n"                                                   \
		    "stp x4, x5, [sp, #48]\n"                                                   \
		    "stp x6, x7, [sp, #64]\n"                                                   \
		    "stp q0, q1, [sp, #80]\n"                                                   \
		    "stp q2, q3, [sp, #112]\n"                                                  \
		    "stp q4, q5, [sp, #144]\n"                                                  \
		    "stp q6, q7, [sp, #176]\n"                                                  \
		    "str x8, [sp, #208]\n"                                                      \
		    "mov x5, x30\n"                                                             \
		    "mov x4, x3\n"                                                              \
		    "mov x3, x2\n"                                                              \
		    "mov x2, x1\n"                                                              \
		    "mov x1, x0\n"                                                              \
		    "mov x0, #" #n "\n"                                                         \
		    "bl _sgl_hook_log\n"                                                        \
		    "ldp x0, x1, [sp, #16]\n"                                                   \
		    "ldp x2, x3, [sp, #32]\n"                                                   \
		    "ldp x4, x5, [sp, #48]\n"                                                   \
		    "ldp x6, x7, [sp, #64]\n"                                                   \
		    "ldp q0, q1, [sp, #80]\n"                                                   \
		    "ldp q2, q3, [sp, #112]\n"                                                  \
		    "ldp q4, q5, [sp, #144]\n"                                                  \
		    "ldp q6, q7, [sp, #176]\n"                                                  \
		    "ldr x8, [sp, #208]\n"                                                      \
		    "ldp x29, x30, [sp], #224\n"                                                \
		    ".long " #w0 "\n.long " #w1 "\n.long " #w2 "\n.long " #w3 "\n"              \
		    "adrp x16, _sgl_hook_cont@PAGE\n"                                           \
		    "add x16, x16, _sgl_hook_cont@PAGEOFF\n"                                    \
		    "ldr x16, [x16, #" #n " * 8]\n"                                             \
		    "br x16\n");                                                                \
	}
SGL_HOOK_STUB(0, 0xd103c3ff, 0x6d072beb, 0x6d0823e9, 0xa9096ffc)
SGL_HOOK_STUB(1, 0x6db923e9, 0xa9016ffc, 0xa90267fa, 0xa9035ff8)
SGL_HOOK_STUB(2, 0xd102c3ff, 0x6d0533ed, 0x6d062beb, 0x6d0723e9)
SGL_HOOK_STUB(3, 0xa9bc5ff8, 0xa90157f6, 0xa9024ff4, 0xa9037bfd)
SGL_HOOK_STUB(4, 0xd10703ff, 0x6d1523e9, 0xa9166ffc, 0xa91767fa)
SGL_HOOK_STUB(5, 0x6db63bef, 0x6d0133ed, 0x6d022beb, 0x6d0323e9)
SGL_HOOK_STUB(6, 0xd10303ff, 0x6d0623e9, 0xa90767fa, 0xa9085ff8)
SGL_HOOK_STUB(7, 0xd10243ff, 0x6d0323e9, 0xa90467fa, 0xa9055ff8)
SGL_HOOK_STUB(8, 0x6db923e9, 0xa9016ffc, 0xa90267fa, 0xa9035ff8)
SGL_HOOK_STUB(9, 0xd10483ff, 0x6d0d23e9, 0xa90e6ffc, 0xa90f57f6)
SGL_HOOK_STUB(10, 0xd10203ff, 0xa9045ff8, 0xa90557f6, 0xa9064ff4)
SGL_HOOK_STUB(11, 0xa9ba6ffc, 0xa90167fa, 0xa9025ff8, 0xa90357f6)
static void (*const sgl_hook_stub[SGL_HOOKS])(void) = {sgl_hook_stub0, sgl_hook_stub1, sgl_hook_stub2, sgl_hook_stub3,
    sgl_hook_stub4, sgl_hook_stub5, sgl_hook_stub6, sgl_hook_stub7, sgl_hook_stub8, sgl_hook_stub9, sgl_hook_stub10,
    sgl_hook_stub11};

/* 16 bytes at t become ldr x16, #8; br x16; .quad to (after checking they are want) */
static bool
sgl_patch(uint32_t *t, const uint32_t want[4], void (*to)(void))
{
	if (memcmp(t, want, 16) != 0) {
		sweet_drm_log("sweetgl: patch: unexpected code at %p (%08x)", (void *)t, t[0]);
		return false;
	}
	vm_address_t page = (vm_address_t)t & ~(vm_address_t)vm_page_mask;
	if (vm_protect(mach_task_self(), page, vm_page_size * 2, FALSE, VM_PROT_READ | VM_PROT_WRITE | VM_PROT_COPY) !=
	    KERN_SUCCESS) {
		return false;
	}
	uint32_t patch[4] = {0x58000050, 0xd61f0200, 0, 0};
	uint64_t target = (uint64_t)(uintptr_t)to;
	memcpy(&patch[2], &target, 8);
	memcpy(t, patch, sizeof(patch));
	vm_protect(mach_task_self(), page, vm_page_size * 2, FALSE, VM_PROT_READ | VM_PROT_EXECUTE);
	sys_icache_invalidate(t, sizeof(patch));
	return true;
}

static void
sgl_install_hooks(void)
{
	for (int i = 0; i < SGL_HOOKS; i++) {
		uint32_t *t = (uint32_t *)(uintptr_t)(sgl_hook_def[i].addr + sgl_cache_slide + sgl_qc_delta);
		sgl_hook_cont[i] = (uint64_t)(uintptr_t)t + 16;
		bool ok = sgl_patch(t, sgl_hook_def[i].code, sgl_hook_stub[i]);
		sweet_drm_log("sweetgl: hook %s at %p: %s", sgl_hook_def[i].name, (void *)t, ok ? "installed" : "FAILED");
	}
}

static void
sgl_install_fmt_hook(void)
{
	uint64_t qc = sgl_qc_slide();
	if (!sgl_qc_ok) {
		return;
	}
	sgl_cache_slide = qc;
	uint32_t *t = (uint32_t *)(uintptr_t)(0x18840433cull + qc + sgl_qc_delta);
	static const uint32_t want[4] = {0xb90000bf, 0xb900009f, 0xb900007f, 0x390000df};
	if (memcmp(t, want, sizeof(want)) != 0) {
		sweet_drm_log("sweetgl: format hook: unexpected code at %p (%08x), not hooked", (void *)t, t[0]);
		sgl_install_hooks();
		return;
	}
	sgl_fmt_cont = (uint64_t)(uintptr_t)t + 16;
	vm_address_t page = (vm_address_t)t & ~(vm_address_t)vm_page_mask;
	kern_return_t kr = vm_protect(mach_task_self(), page, vm_page_size * 2, FALSE,
	    VM_PROT_READ | VM_PROT_WRITE | VM_PROT_COPY);
	if (kr != KERN_SUCCESS) {
		sweet_drm_log("sweetgl: format hook: vm_protect rw %d", kr);
		return;
	}
	uint32_t patch[4] = {0x58000050, 0xd61f0200, 0, 0};    /* ldr x16, #8; br x16; .quad hook */
	uint64_t target = (uint64_t)(uintptr_t)sgl_fmt_hook;
	memcpy(&patch[2], &target, 8);
	memcpy(t, patch, sizeof(patch));
	kr = vm_protect(mach_task_self(), page, vm_page_size * 2, FALSE, VM_PROT_READ | VM_PROT_EXECUTE);
	sys_icache_invalidate(t, sizeof(patch));
	sweet_drm_log("sweetgl: format hook installed at %p (slide %#llx), protect back %d", (void *)t,
	    (unsigned long long)sgl_cache_slide, kr);
	sgl_install_hooks();
}

/*
 * QuartzCore (dsc-8) GL renderer fixes, see vcm_func and nop_func:
 * tex_fragment_shaders (0x1d5b44a10) entries, and create_shader's
 * per-function uniform switch (byte table 0x18855a1e4, index function -
 * 0x11) set to look up the uniform names the function uses instead of
 * nothing (case 0xde).
 */
static const struct {
	uint8_t fn;
	const char *expr;
	uint8_t uniforms;       /* uniform switch case: 0 color_matrix, 0x95 minmax_dir/bgcolor/map/args, 0xde none */
} sgl_texfns[] = {{0x2d, "sgl_vcm(s0)", 0}, {0x14, "sgl_cm4(s0)", 0}, {0x26, "sgl_nop()", 0xde},
    {0x27, "sgl_vblur(s1)", 0x95},
    /*
     * QuartzCore variants observed with MISSING in probe106.  Keep these
     * draws alive; `s0` passthrough is an approximation until the exact
     * shader expression is restored.  No uniform requirements beyond s0.
     *
     * 0x3d's template (noise_scale, sampler2D texture0, texcoordN) does
     * not declare s0 itself, unlike 0x1c/0x42, so a bare "s0" leaves the
     * generated `gl_FragData[0] = s0;` undeclared.  Like the correct 0x2d
     * noise filter (texture1 = noise), the base of this pass is the
     * destination: gl_LastFragData[0], which fbfetch_rewrite turns into the
     * framebuffer read.  Sampling texture0 (the 32x32 noise) as the base
     * painted the magnified noise comb.
     */
    {0x1c, "s0", 0xde}, {0x3d, "gl_LastFragData[0]", 0xde}, {0x42, "s0", 0xde}};

static bool
sgl_write_const(void *at, const void *val, size_t len, vm_prot_t back)
{
	vm_address_t page = (vm_address_t)at & ~(vm_address_t)vm_page_mask;
	if (vm_protect(mach_task_self(), page, vm_page_size * 2, FALSE, VM_PROT_READ | VM_PROT_WRITE | VM_PROT_COPY) !=
	    KERN_SUCCESS) {
		return false;
	}
	memcpy(at, val, len);
	vm_protect(mach_task_self(), page, vm_page_size * 2, FALSE, back);
	return true;
}

/*
 * The QuartzCore addresses below come from sailfish's dyld cache. Another
 * build of the same iOS keeps the whole image at a constant offset (a510f
 * found +0x4000), and the shared cache base is not always 0x180000000, so
 * neither can be assumed: take the slide from dyld and find the offset from
 * emit_filter's prologue. Sets sgl_qc_ok when the image was recognised.
 */
static uint64_t
sgl_qc_slide(void)
{
	uintptr_t slide = 0;
	bool named = false;
	for (uint32_t i = 0, n = _dyld_image_count(); i < n; i++) {
		const char *name = _dyld_get_image_name(i);
		if (name != NULL && strstr(name, "QuartzCore.framework/QuartzCore") != NULL) {
			slide = (uintptr_t)_dyld_get_image_vmaddr_slide(i);
			named = true;
			break;
		}
	}
	if (!named) {
		size_t len = 0;
		const uint8_t *cache = _dyld_get_shared_cache_range(&len);
		if (cache == NULL) {
			sweet_drm_log("sweetgl: QuartzCore not found, texture function fixes off");
			return 0;
		}
		slide = (uintptr_t)cache - 0x180000000ull;
	}
	static const int64_t deltas[] = {0, 0x4000, -0x4000, 0x8000, -0x8000, 0x1000, -0x1000, 0x2000,
	    -0x2000, 0x10000, -0x10000, 0x20000, -0x20000};
	for (size_t i = 0; i < sizeof(deltas) / sizeof(deltas[0]); i++) {
		const uint32_t *t = (const uint32_t *)(uintptr_t)(0x188424e54ull + slide + deltas[i]);
		if (memcmp(t, sgl_hook_def[0].code, 16) == 0) {
			sgl_qc_delta = deltas[i];
			sgl_qc_ok = true;
			sweet_drm_log("sweetgl: QuartzCore at %#llx (slide %#llx, delta %+#llx), emit_filter matches",
			    (unsigned long long)(0x188424e54ull + slide + sgl_qc_delta), (unsigned long long)slide,
			    (long long)sgl_qc_delta);
			return slide;
		}
	}
	{
		const uint32_t *t = (const uint32_t *)(uintptr_t)(0x188424e54ull + slide);
		sweet_drm_log("sweetgl: QuartzCore at slide %#llx: emit_filter not found (%08x %08x %08x %08x)",
		    (unsigned long long)slide, t[0], t[1], t[2], t[3]);
	}
	return slide;
}

static void
sgl_install_texfns(void)
{
	uint64_t slide = sgl_qc_slide();
	if (!sgl_qc_ok) {
		return;
	}
	slide += sgl_qc_delta;
	const char **table = (const char **)(uintptr_t)(0x1d5b44a10ull + slide);
	uint8_t *cases = (uint8_t *)(uintptr_t)(0x18855a1e4ull - 0x11 + slide);
	size_t clen = 0;
	const uint8_t *cr = _dyld_get_shared_cache_range(&clen);
	const uint8_t *p13 = (const uint8_t *)table[0x13];
	bool p13ok = cr != NULL && p13 >= cr && p13 < cr + clen;
	if (!p13ok || strcmp(table[0x13], "colorMatrix4x4Bias(s0)") != 0 || cases[0x13] != 0) {
		sweet_drm_log("sweetgl: texture function fixes: unexpected QuartzCore at %#llx (table[0x13] %s %p, cases[0x13] %#x), not installed",
		    (unsigned long long)(0x1d5b44a10ull + slide), p13ok ? table[0x13] : "(not in the cache)",
		    (void *)table[0x13], cases[0x13]);
		return;
	}
	for (size_t i = 0; i < sizeof(sgl_texfns) / sizeof(sgl_texfns[0]); i++) {
		uint8_t fn = sgl_texfns[i].fn, uniforms = sgl_texfns[i].uniforms;
		if (table[fn] != NULL) {
			sweet_drm_log("sweetgl: texture function %#x: unexpected (%p %#x), not installed", fn,
			    (void *)table[fn], cases[fn]);
			continue;
		}
		bool ok = sgl_write_const(&table[fn], &sgl_texfns[i].expr, sizeof(char *), VM_PROT_READ) &&
		    (uniforms == 0xde || sgl_write_const(&cases[fn], &uniforms, 1, VM_PROT_READ | VM_PROT_EXECUTE));
		sweet_drm_log("sweetgl: texture function %#x = %s: %s", fn, sgl_texfns[i].expr, ok ? "installed" : "FAILED");
	}
}

/* Called at load. CA picks its GLES renderer by itself once initWithAPI:3 succeeds. */
void
sweetgl_eagl_install(void)
{
	const char *e = getenv("SWEETGL_GLERR");
	sgl_check_errors = e && e[0] == '1';
	const char *t = getenv("SWEETGL_TRACE");
	/*
	 * 1: the full per-draw trace and every shader source.  2: only the
	 * QuartzCore entry hooks (create_shader variants, renderer calls), which
	 * is what tells a missing tex_fragment_shaders entry apart from a shader
	 * that compiles but draws wrong.
	 */
	bool trace = t && (t[0] == '1' || t[0] == '2');
	trace_left = t && t[0] == '1' ? 20000 : 0;
	dump_shaders = trace_left > 0;
	sgl_install_texfns();
	if (trace) {
		sweet_drm_log("sweetgl: trace %c (hooks%s)", t[0], dump_shaders ? ", shader sources" : ", variants only");
		sgl_install_fmt_hook();
	}
	Class cls = objc_getClass("EAGLContext");
	if (cls == Nil) {
		sweet_drm_log("sweetgl: no EAGLContext class");
		return;
	}
	Class meta = object_getClass((id)cls);
	orig_init = swap(cls, "initWithAPI:properties:", m_init);
	orig_dealloc = swap(cls, "dealloc", m_dealloc);
	orig_api = swap(cls, "API", m_api);
	orig_set_param = swap(cls, "setParameter:to:", m_set_param);
	orig_macro = swap(cls, "getMacroContextPrivate", m_macro);
	orig_tex_iosurface = swap(cls, "texImageIOSurface:target:internalFormat:width:height:format:type:plane:invert:",
	    m_tex_iosurface);
	orig_attach = swap(cls, "attachImage:toCoreSurface:invertedRender:", m_attach);
	orig_set_current = swap(meta, "setCurrentContext:", m_set_current);
	orig_current = swap(meta, "currentContext", m_current);
	sweet_drm_log("sweetgl: EAGL shim installed%s", sgl_check_errors ? " (GL error checks on)" : "");
}
