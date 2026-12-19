//go:build nx

package main

/*
#include <stdint.h>
#include <stdlib.h>
int nx_decode_webp_rgba(const uint8_t *data, int len, uint8_t **out_rgba, int *out_w, int *out_h);
int nx_decode_png_pal(const uint8_t *data, int len, uint8_t **out_idx, int *out_w, int *out_h);
int nx_decode_png_rgba(const uint8_t *data, int len, uint8_t **out_rgba, int *out_w, int *out_h);
*/
import "C"

import (
	"bytes"
	"container/list"
	"fmt"
	"image"
	"image/draw"
	"image/png"
	"unsafe"

	"golang.org/x/image/webp"
)

// On-demand WebP (SFFv2 fmt=13), PNG24/32 (fmt=11,12), and PNG8 (fmt=10) sprite
// streaming with bounded GPU texture LRU cache for Nintendo Switch.
// WebP decodes via switch-ffmpeg's ARM64 NEON libavcodec directly into C heap
// (zero Go heap garbage, 5-8x faster than pure-Go VP8).
const (
	nxStreamBudgetBytes = int64(640 << 20) // 640 MiB active decoded GPU textures
	nxStreamMaxTextures = 2200             // safely below Mesa ~3000 nvmap cap
)

type nxStreamEntry struct {
	spr   *Sprite
	bytes int64
}

var (
	nxStreamLRU       = list.New()
	nxStreamUsedBytes int64
	nxStreamDecodes   int64
	nxStreamEvictions int64
	nxStreamFFDecodes int64
)

func (s *Sprite) decodeStreamImage() (*image.RGBA, error) {
	var img image.Image
	var err error
	r := bytes.NewReader(s.streamData)
	switch s.streamFmt {
	case 13:
		img, err = webp.Decode(r)
	case 11, 12:
		img, err = png.Decode(r)
	default:
		return nil, Error("Unknown streamed sprite format")
	}
	if err != nil {
		return nil, err
	}
	rect := img.Bounds()
	rgba, ok := img.(*image.RGBA)
	if !ok {
		rgba = image.NewRGBA(rect)
		draw.Draw(rgba, rect, img, rect.Min, draw.Src)
	}
	pix := rgba.Pix
	for i := 0; i+3 < len(pix); i += 4 {
		if pix[i+3] == 0 {
			pix[i] = 0
			pix[i+1] = 0
			pix[i+2] = 0
		}
	}
	return rgba, nil
}

// ensureStreamed decodes and uploads a streamed sprite on the main render thread
// if its GPU texture has not been created yet or was previously evicted.
func (s *Sprite) ensureStreamed() {
	if s == nil || len(s.streamData) == 0 {
		return
	}
	if s.Tex != nil && s.Tex.IsValid() {
		if s.streamElem != nil {
			nxStreamLRU.MoveToFront(s.streamElem)
		}
		return
	}
	if s.streamElem != nil {
		if ent, ok := s.streamElem.Value.(*nxStreamEntry); ok {
			nxStreamUsedBytes -= ent.bytes
		}
		nxStreamLRU.Remove(s.streamElem)
		s.streamElem = nil
	}

	var w, h, depth int32
	var uploadedTex Texture

	if len(s.streamData) > 0 {
		// Native C fast paths (zero Go heap allocation, zero GC churn):
		//   fmt=13: libavcodec WebP -> premultiplied RGBA
		//   fmt=10: libpng16 PNG8 -> raw palette indices (R8)
		//   fmt=11,12: libpng16 PNG24/32 -> premultiplied RGBA
		var cBuf *C.uint8_t
		var cw, ch C.int
		var rc C.int = -1
		var cDepth int32 = 32
		var cFilter bool = true
		switch s.streamFmt {
		case 13:
			rc = C.nx_decode_webp_rgba(
				(*C.uint8_t)(unsafe.Pointer(&s.streamData[0])),
				C.int(len(s.streamData)),
				&cBuf, &cw, &ch,
			)
		case 10:
			cDepth = 8
			cFilter = false
			rc = C.nx_decode_png_pal(
				(*C.uint8_t)(unsafe.Pointer(&s.streamData[0])),
				C.int(len(s.streamData)),
				&cBuf, &cw, &ch,
			)
		case 11, 12:
			rc = C.nx_decode_png_rgba(
				(*C.uint8_t)(unsafe.Pointer(&s.streamData[0])),
				C.int(len(s.streamData)),
				&cBuf, &cw, &ch,
			)
		}
		if rc == 0 && cBuf != nil && cw > 0 && ch > 0 {
			w = int32(cw)
			h = int32(ch)
			depth = cDepth
			uploadedTex = nxCreateStreamedTexturePtr(w, h, depth, unsafe.Pointer(cBuf), cFilter)
			C.free(unsafe.Pointer(cBuf))
			nxStreamFFDecodes++
		}
	}

	if uploadedTex == nil {
		var pix []byte
		var filter bool
		if s.streamFmt == 10 {
			img, err := png.Decode(bytes.NewReader(s.streamData))
			if err != nil {
				nxTrace("spritestream png8 decode err (%d,%d): %v", s.Group, s.Number, err)
				s.streamData = nil
				return
			}
			pi, ok := img.(*image.Paletted)
			if !ok || len(pi.Pix) == 0 {
				s.streamData = nil
				return
			}
			rect := pi.Bounds()
			w = int32(rect.Max.X - rect.Min.X)
			h = int32(rect.Max.Y - rect.Min.Y)
			depth = 8
			pix = pi.Pix
			filter = false
		} else {
			rgba, err := s.decodeStreamImage()
			if err != nil {
				nxTrace("spritestream decode err (%d,%d fmt=%d): %v", s.Group, s.Number, s.streamFmt, err)
				s.streamData = nil
				return
			}
			rect := rgba.Bounds()
			w = int32(rect.Max.X - rect.Min.X)
			h = int32(rect.Max.Y - rect.Min.Y)
			depth = 32
			pix = rgba.Pix
			filter = true
		}
		if w <= 0 || h <= 0 {
			s.streamData = nil
			return
		}
		uploadedTex = nxCreateStreamedTexture(w, h, depth, pix, filter)
	}

	if s.Size[0] == 0 || s.Size[1] == 0 {
		s.Size[0] = uint16(w)
		s.Size[1] = uint16(h)
	}

	s.Tex = uploadedTex
	bpp := int64(4)
	if depth == 8 {
		bpp = 1
	}
	sz := int64(w) * int64(h) * bpp
	s.streamElem = nxStreamLRU.PushFront(&nxStreamEntry{spr: s, bytes: sz})
	nxStreamUsedBytes += sz
	nxStreamDecodes++

	for (nxStreamUsedBytes > nxStreamBudgetBytes || nxStreamLRU.Len() > nxStreamMaxTextures) && nxStreamLRU.Len() > 1 {
		back := nxStreamLRU.Back()
		if back == nil || back == s.streamElem {
			break
		}
		ent := back.Value.(*nxStreamEntry)
		nxStreamLRU.Remove(back)
		nxStreamUsedBytes -= ent.bytes
		if ent.spr != nil {
			if ent.spr.Tex != nil {
				nxDeleteTextureImmediate(ent.spr.Tex)
				ent.spr.Tex = nil
			}
			ent.spr.streamElem = nil
		}
		nxStreamEvictions++
	}

	if nxStreamDecodes%500 == 0 {
		Logcat(fmt.Sprintf("NX stream: decodes=%d (neon=%d) evictions=%d active=%d mem=%dMB",
			nxStreamDecodes, nxStreamFFDecodes, nxStreamEvictions, nxStreamLRU.Len(), nxStreamUsedBytes>>20))
	}
}

// nxStreamTrimMatchEnd evicts oldest streamed textures down to targetBytes on
// the main GL thread between matches so previous stage/opponent VRAM is reclaimed.
func nxStreamTrimMatchEnd(targetBytes int64, targetTex int) {
	for (nxStreamUsedBytes > targetBytes || nxStreamLRU.Len() > targetTex) && nxStreamLRU.Len() > 0 {
		back := nxStreamLRU.Back()
		if back == nil {
			break
		}
		ent := back.Value.(*nxStreamEntry)
		nxStreamLRU.Remove(back)
		nxStreamUsedBytes -= ent.bytes
		if ent.spr != nil {
			if ent.spr.Tex != nil {
				nxDeleteTextureImmediate(ent.spr.Tex)
				ent.spr.Tex = nil
			}
			ent.spr.streamElem = nil
		}
		nxStreamEvictions++
	}
}
