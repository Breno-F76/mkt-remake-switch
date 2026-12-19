// Fast ARM64 WebP & PNG sprite decoders for Nintendo Switch using:
//   - switch-ffmpeg's libavcodec (AV_CODEC_ID_WEBP) with single-pass YUVA420P/YUV420P/ARGB
//     to premultiplied RGBA conversion (no libswscale overhead, exact 8-bit alpha)
//   - switch-libpng (libpng16) for PNG8 indexed (fmt=10) and PNG24/32 premultiplied RGBA (fmt=11,12)
// All buffers are allocated on C heap and uploaded directly to GLES32, avoiding Go heap
// churn and GC pauses during mid-fight sprite streaming.
//
// IMPORTANT: Ikemen GO's sprite.frag.glsl blends 32-bit RGBA sprites using PREMULTIPLIED
// alpha (matching Go's image.RGBA). All RGBA outputs from this file MUST premultiply
// R, G, B by A/255!
#ifdef __SWITCH__

#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#include <switch.h>
#include <libavcodec/avcodec.h>
#include <png.h>

static AVCodecContext *g_webp_ctx = NULL;
static AVPacket *g_webp_pkt = NULL;
static AVFrame *g_webp_frm = NULL;

static inline uint8_t clamp_u8(int v) {
	if (v < 0) return 0;
	if (v > 255) return 255;
	return (uint8_t)v;
}

// Exact integer round(c * a / 255) for all 0 <= c, a <= 255 (no division instruction).
static inline uint8_t premul_u8(uint8_t c, uint8_t a) {
	uint32_t t = (uint32_t)c * (uint32_t)a + 128u;
	return (uint8_t)((t + (t >> 8)) >> 8);
}

static inline void store_premul(uint8_t *dst, uint8_t r, uint8_t g, uint8_t b, uint8_t a) {
	if (a == 255) {
		dst[0] = r;
		dst[1] = g;
		dst[2] = b;
		dst[3] = 255;
	} else if (a == 0) {
		dst[0] = 0;
		dst[1] = 0;
		dst[2] = 0;
		dst[3] = 0;
	} else {
		dst[0] = premul_u8(r, a);
		dst[1] = premul_u8(g, a);
		dst[2] = premul_u8(b, a);
		dst[3] = a;
	}
}

static void convert_yuva420p_to_premul_rgba(const AVFrame *f, uint8_t *rgba, int w, int h, int has_alpha) {
	const uint8_t *y_plane = f->data[0];
	const uint8_t *u_plane = f->data[1];
	const uint8_t *v_plane = f->data[2];
	const uint8_t *a_plane = (has_alpha && f->data[3]) ? f->data[3] : NULL;
	const int y_stride = f->linesize[0];
	const int u_stride = f->linesize[1];
	const int v_stride = f->linesize[2];
	const int a_stride = a_plane ? f->linesize[3] : 0;

	// BT.601 TV-range (VP8 / WebP standard: color_range=tv, color_space=bt470bg)
	for (int y = 0; y < h; y++) {
		const uint8_t *ysrc = y_plane + (size_t)y * (size_t)y_stride;
		const uint8_t *usrc = u_plane + (size_t)(y >> 1) * (size_t)u_stride;
		const uint8_t *vsrc = v_plane + (size_t)(y >> 1) * (size_t)v_stride;
		const uint8_t *asrc = a_plane ? (a_plane + (size_t)y * (size_t)a_stride) : NULL;
		uint8_t *dst = rgba + (size_t)y * (size_t)w * 4;

		int x = 0;
		if (asrc) {
			for (; x + 8 <= w; ) {
				uint64_t a8;
				memcpy(&a8, asrc + x, 8);
				if (a8 == 0) {
					memset(dst, 0, 32);
					dst += 32;
					x += 8;
					continue;
				}
				for (int k = 0; k < 8; k += 2) {
					uint8_t a0 = asrc[x];
					uint8_t a1 = asrc[x + 1];
					if ((a0 | a1) == 0) {
						memset(dst, 0, 8);
						dst += 8;
						x += 2;
						continue;
					}
					int cx = x >> 1;
					int u = (int)usrc[cx] - 128;
					int v = (int)vsrc[cx] - 128;
					int rv = 26149 * v;
					int guv = -6419 * u - 13320 * v;
					int bu = 33050 * u;

					if (a0 == 0) {
						dst[0] = 0; dst[1] = 0; dst[2] = 0; dst[3] = 0;
					} else {
						int c0 = 19077 * ((int)ysrc[x] - 16) + 8192;
						uint8_t r0 = clamp_u8((c0 + rv) >> 14);
						uint8_t g0 = clamp_u8((c0 + guv) >> 14);
						uint8_t b0 = clamp_u8((c0 + bu) >> 14);
						store_premul(dst, r0, g0, b0, a0);
					}
					if (a1 == 0) {
						dst[4] = 0; dst[5] = 0; dst[6] = 0; dst[7] = 0;
					} else {
						int c1 = 19077 * ((int)ysrc[x + 1] - 16) + 8192;
						uint8_t r1 = clamp_u8((c1 + rv) >> 14);
						uint8_t g1 = clamp_u8((c1 + guv) >> 14);
						uint8_t b1 = clamp_u8((c1 + bu) >> 14);
						store_premul(dst + 4, r1, g1, b1, a1);
					}
					dst += 8;
					x += 2;
				}
			}
			for (; x < w; x++) {
				uint8_t a = asrc[x];
				if (a == 0) {
					dst[0] = 0; dst[1] = 0; dst[2] = 0; dst[3] = 0;
				} else {
					int cx = x >> 1;
					int u = (int)usrc[cx] - 128;
					int v = (int)vsrc[cx] - 128;
					int c = 19077 * ((int)ysrc[x] - 16) + 8192;
					uint8_t r = clamp_u8((c + 26149 * v) >> 14);
					uint8_t g = clamp_u8((c - 6419 * u - 13320 * v) >> 14);
					uint8_t b = clamp_u8((c + 33050 * u) >> 14);
					store_premul(dst, r, g, b, a);
				}
				dst += 4;
			}
		} else {
			for (; x + 1 < w; x += 2) {
				int cx = x >> 1;
				int u = (int)usrc[cx] - 128;
				int v = (int)vsrc[cx] - 128;
				int rv = 26149 * v;
				int guv = -6419 * u - 13320 * v;
				int bu = 33050 * u;

				int c0 = 19077 * ((int)ysrc[x] - 16) + 8192;
				dst[0] = clamp_u8((c0 + rv) >> 14);
				dst[1] = clamp_u8((c0 + guv) >> 14);
				dst[2] = clamp_u8((c0 + bu) >> 14);
				dst[3] = 255;

				int c1 = 19077 * ((int)ysrc[x + 1] - 16) + 8192;
				dst[4] = clamp_u8((c1 + rv) >> 14);
				dst[5] = clamp_u8((c1 + guv) >> 14);
				dst[6] = clamp_u8((c1 + bu) >> 14);
				dst[7] = 255;
				dst += 8;
			}
			for (; x < w; x++) {
				int cx = x >> 1;
				int u = (int)usrc[cx] - 128;
				int v = (int)vsrc[cx] - 128;
				int c = 19077 * ((int)ysrc[x] - 16) + 8192;
				dst[0] = clamp_u8((c + 26149 * v) >> 14);
				dst[1] = clamp_u8((c - 6419 * u - 13320 * v) >> 14);
				dst[2] = clamp_u8((c + 33050 * u) >> 14);
				dst[3] = 255;
				dst += 4;
			}
		}
	}
}

int nx_decode_webp_rgba(const uint8_t *data, int len, uint8_t **out_rgba, int *out_w, int *out_h) {
	if (!data || len <= 0 || !out_rgba || !out_w || !out_h) return -1;

	if (!g_webp_ctx) {
		const AVCodec *codec = avcodec_find_decoder(AV_CODEC_ID_WEBP);
		if (!codec) return -2;
		g_webp_ctx = avcodec_alloc_context3(codec);
		if (!g_webp_ctx) return -3;
		g_webp_ctx->thread_count = 1;
		if (avcodec_open2(g_webp_ctx, codec, NULL) < 0) {
			avcodec_free_context(&g_webp_ctx);
			return -4;
		}
		g_webp_pkt = av_packet_alloc();
		g_webp_frm = av_frame_alloc();
		if (!g_webp_pkt || !g_webp_frm) return -5;
	}

	av_packet_unref(g_webp_pkt);
	if (av_new_packet(g_webp_pkt, len) < 0) return -6;
	memcpy(g_webp_pkt->data, data, (size_t)len);

	if (avcodec_send_packet(g_webp_ctx, g_webp_pkt) < 0) {
		av_packet_unref(g_webp_pkt);
		avcodec_flush_buffers(g_webp_ctx);
		return -7;
	}
	av_packet_unref(g_webp_pkt);

	av_frame_unref(g_webp_frm);
	if (avcodec_receive_frame(g_webp_ctx, g_webp_frm) < 0) {
		avcodec_flush_buffers(g_webp_ctx);
		return -8;
	}

	int w = g_webp_frm->width;
	int h = g_webp_frm->height;
	int fmt = g_webp_frm->format;
	if (w <= 0 || h <= 0) return -9;

	size_t nbytes = (size_t)w * (size_t)h * 4;
	uint8_t *rgba = (uint8_t *)malloc(nbytes);
	if (!rgba) return -10;

	if (fmt == AV_PIX_FMT_YUVA420P) {
		convert_yuva420p_to_premul_rgba(g_webp_frm, rgba, w, h, 1);
	} else if (fmt == AV_PIX_FMT_YUV420P) {
		convert_yuva420p_to_premul_rgba(g_webp_frm, rgba, w, h, 0);
	} else if (fmt == AV_PIX_FMT_ARGB) {
		for (int y = 0; y < h; y++) {
			const uint8_t *src = g_webp_frm->data[0] + (size_t)y * (size_t)g_webp_frm->linesize[0];
			uint8_t *dst = rgba + (size_t)y * (size_t)w * 4;
			for (int x = 0; x < w; x++) {
				store_premul(dst, src[1], src[2], src[3], src[0]);
				src += 4;
				dst += 4;
			}
		}
	} else if (fmt == AV_PIX_FMT_BGRA) {
		for (int y = 0; y < h; y++) {
			const uint8_t *src = g_webp_frm->data[0] + (size_t)y * (size_t)g_webp_frm->linesize[0];
			uint8_t *dst = rgba + (size_t)y * (size_t)w * 4;
			for (int x = 0; x < w; x++) {
				store_premul(dst, src[2], src[1], src[0], src[3]);
				src += 4;
				dst += 4;
			}
		}
	} else if (fmt == AV_PIX_FMT_RGBA) {
		for (int y = 0; y < h; y++) {
			const uint8_t *src = g_webp_frm->data[0] + (size_t)y * (size_t)g_webp_frm->linesize[0];
			uint8_t *dst = rgba + (size_t)y * (size_t)w * 4;
			for (int x = 0; x < w; x++) {
				store_premul(dst, src[0], src[1], src[2], src[3]);
				src += 4;
				dst += 4;
			}
		}
	} else if (fmt == AV_PIX_FMT_RGB24) {
		for (int y = 0; y < h; y++) {
			const uint8_t *src = g_webp_frm->data[0] + (size_t)y * (size_t)g_webp_frm->linesize[0];
			uint8_t *dst = rgba + (size_t)y * (size_t)w * 4;
			for (int x = 0; x < w; x++) {
				dst[0] = src[0]; dst[1] = src[1]; dst[2] = src[2]; dst[3] = 255;
				src += 3;
				dst += 4;
			}
		}
	} else if (fmt == AV_PIX_FMT_BGR24) {
		for (int y = 0; y < h; y++) {
			const uint8_t *src = g_webp_frm->data[0] + (size_t)y * (size_t)g_webp_frm->linesize[0];
			uint8_t *dst = rgba + (size_t)y * (size_t)w * 4;
			for (int x = 0; x < w; x++) {
				dst[0] = src[2]; dst[1] = src[1]; dst[2] = src[0]; dst[3] = 255;
				src += 3;
				dst += 4;
			}
		}
	} else {
		free(rgba);
		return -12;
	}

	*out_rgba = rgba;
	*out_w = w;
	*out_h = h;
	return 0;
}

// ---- Native C libpng16 decoders (zero Go heap / GC overhead) ----

typedef struct {
	const uint8_t *data;
	size_t len;
	size_t pos;
} nx_png_mem_t;

static void nx_png_read_cb(png_structp png_ptr, png_bytep out, png_size_t count) {
	nx_png_mem_t *m = (nx_png_mem_t *)png_get_io_ptr(png_ptr);
	if (!m || m->pos + count > m->len) {
		png_error(png_ptr, "PNG EOF");
		return;
	}
	memcpy(out, m->data + m->pos, count);
	m->pos += count;
}

static void nx_png_warn_noop(png_structp png_ptr, png_const_charp msg) {
	(void)png_ptr;
	(void)msg;
}

// Decode SFFv2 fmt=10 (8-bit paletted PNG) directly into raw palette indices (1 byte/pixel).
int nx_decode_png_pal(const uint8_t *data, int len, uint8_t **out_idx, int *out_w, int *out_h) {
	if (!data || len < 8 || !out_idx || !out_w || !out_h) return -1;
	if (png_sig_cmp(data, 0, 8) != 0) return -2;

	png_structp png_ptr = png_create_read_struct(PNG_LIBPNG_VER_STRING, NULL, NULL, nx_png_warn_noop);
	if (!png_ptr) return -3;
	png_infop info_ptr = png_create_info_struct(png_ptr);
	if (!info_ptr) {
		png_destroy_read_struct(&png_ptr, NULL, NULL);
		return -4;
	}

	uint8_t * volatile buf = NULL;
	png_bytep * volatile rows = NULL;
	if (setjmp(png_jmpbuf(png_ptr))) {
		free(rows);
		free(buf);
		png_destroy_read_struct(&png_ptr, &info_ptr, NULL);
		return -5;
	}

	nx_png_mem_t mem = { data, (size_t)len, 0 };
	png_set_read_fn(png_ptr, &mem, nx_png_read_cb);
	png_read_info(png_ptr, info_ptr);

	png_uint_32 w = 0, h = 0;
	int bit_depth = 0, color_type = 0;
	png_get_IHDR(png_ptr, info_ptr, &w, &h, &bit_depth, &color_type, NULL, NULL, NULL);

	if (w == 0 || h == 0 || color_type != PNG_COLOR_TYPE_PALETTE) {
		png_destroy_read_struct(&png_ptr, &info_ptr, NULL);
		return -6;
	}
	if (bit_depth < 8) {
		png_set_packing(png_ptr);
	}
	png_read_update_info(png_ptr, info_ptr);
	if (png_get_rowbytes(png_ptr, info_ptr) != w) {
		png_destroy_read_struct(&png_ptr, &info_ptr, NULL);
		return -7;
	}

	buf = (uint8_t *)malloc((size_t)w * (size_t)h);
	rows = (png_bytep *)malloc((size_t)h * sizeof(png_bytep));
	if (!buf || !rows) {
		free(rows);
		free(buf);
		png_destroy_read_struct(&png_ptr, &info_ptr, NULL);
		return -8;
	}
	for (png_uint_32 y = 0; y < h; y++) {
		rows[y] = buf + (size_t)y * (size_t)w;
	}
	png_read_image(png_ptr, rows);
	png_read_end(png_ptr, NULL);

	free(rows);
	png_destroy_read_struct(&png_ptr, &info_ptr, NULL);

	*out_idx = buf;
	*out_w = (int)w;
	*out_h = (int)h;
	return 0;
}

// Decode SFFv2 fmt=11/12 (PNG24/PNG32) directly into premultiplied RGBA.
int nx_decode_png_rgba(const uint8_t *data, int len, uint8_t **out_rgba, int *out_w, int *out_h) {
	if (!data || len < 8 || !out_rgba || !out_w || !out_h) return -1;
	if (png_sig_cmp(data, 0, 8) != 0) return -2;

	png_structp png_ptr = png_create_read_struct(PNG_LIBPNG_VER_STRING, NULL, NULL, nx_png_warn_noop);
	if (!png_ptr) return -3;
	png_infop info_ptr = png_create_info_struct(png_ptr);
	if (!info_ptr) {
		png_destroy_read_struct(&png_ptr, NULL, NULL);
		return -4;
	}

	uint8_t * volatile buf = NULL;
	png_bytep * volatile rows = NULL;
	if (setjmp(png_jmpbuf(png_ptr))) {
		free(rows);
		free(buf);
		png_destroy_read_struct(&png_ptr, &info_ptr, NULL);
		return -5;
	}

	nx_png_mem_t mem = { data, (size_t)len, 0 };
	png_set_read_fn(png_ptr, &mem, nx_png_read_cb);
	png_read_info(png_ptr, info_ptr);

	png_uint_32 w = 0, h = 0;
	int bit_depth = 0, color_type = 0;
	png_get_IHDR(png_ptr, info_ptr, &w, &h, &bit_depth, &color_type, NULL, NULL, NULL);
	if (w == 0 || h == 0) {
		png_destroy_read_struct(&png_ptr, &info_ptr, NULL);
		return -6;
	}

	if (bit_depth == 16) png_set_strip_16(png_ptr);
	if (color_type == PNG_COLOR_TYPE_PALETTE) png_set_palette_to_rgb(png_ptr);
	if (color_type == PNG_COLOR_TYPE_GRAY && bit_depth < 8) png_set_expand_gray_1_2_4_to_8(png_ptr);
	if (png_get_valid(png_ptr, info_ptr, PNG_INFO_tRNS)) png_set_tRNS_to_alpha(png_ptr);
	if (color_type == PNG_COLOR_TYPE_RGB || color_type == PNG_COLOR_TYPE_GRAY || color_type == PNG_COLOR_TYPE_PALETTE) {
		png_set_filler(png_ptr, 0xFF, PNG_FILLER_AFTER);
	}
	if (color_type == PNG_COLOR_TYPE_GRAY || color_type == PNG_COLOR_TYPE_GRAY_ALPHA) {
		png_set_gray_to_rgb(png_ptr);
	}
	png_read_update_info(png_ptr, info_ptr);
	if (png_get_rowbytes(png_ptr, info_ptr) != (size_t)w * 4) {
		png_destroy_read_struct(&png_ptr, &info_ptr, NULL);
		return -7;
	}

	size_t nbytes = (size_t)w * (size_t)h * 4;
	buf = (uint8_t *)malloc(nbytes);
	rows = (png_bytep *)malloc((size_t)h * sizeof(png_bytep));
	if (!buf || !rows) {
		free(rows);
		free(buf);
		png_destroy_read_struct(&png_ptr, &info_ptr, NULL);
		return -8;
	}
	for (png_uint_32 y = 0; y < h; y++) {
		rows[y] = buf + (size_t)y * (size_t)w * 4;
	}
	png_read_image(png_ptr, rows);
	png_read_end(png_ptr, NULL);

	free(rows);
	png_destroy_read_struct(&png_ptr, &info_ptr, NULL);

	// Premultiply RGB by alpha in-place to match Go image.RGBA & sprite.frag.glsl
	size_t npx = (size_t)w * (size_t)h;
	uint8_t *p = buf;
	for (size_t i = 0; i < npx; i++, p += 4) {
		uint8_t a = p[3];
		if (a == 255) continue;
		if (a == 0) {
			p[0] = 0; p[1] = 0; p[2] = 0;
		} else {
			p[0] = premul_u8(p[0], a);
			p[1] = premul_u8(p[1], a);
			p[2] = premul_u8(p[2], a);
		}
	}

	*out_rgba = buf;
	*out_w = (int)w;
	*out_h = (int)h;
	return 0;
}

// Native Nintendo Switch on-screen keyboard (swkbd) for Online Netplay IP/Port/Name & Vault codes.
int nx_show_keyboard(const char *header, const char *initial, char *out, int out_len) {
	if (!out || out_len <= 1) return -1;
	out[0] = '\0';
	SwkbdConfig kbd;
	Result rc = swkbdCreate(&kbd, 0);
	if (R_FAILED(rc)) return -2;
	swkbdConfigMakePresetDefault(&kbd);
	swkbdConfigSetStringLenMax(&kbd, (u32)(out_len - 1));
	if (header && header[0]) swkbdConfigSetHeaderText(&kbd, header);
	if (initial && initial[0]) swkbdConfigSetInitialText(&kbd, initial);
	rc = swkbdShow(&kbd, out, (size_t)out_len);
	swkbdClose(&kbd);
	return R_SUCCEEDED(rc) ? 0 : 1;
}

#endif
