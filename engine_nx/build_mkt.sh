#!/bin/bash
# Build custom MKT Remake Horizon OS .nro (Ikemen GO v1.0.0 + Ikemen NX + SFFv2 WebP + Sprite Streaming)
set -eo pipefail
cd "$(dirname "$0")"
source ./env.sh
mkdir -p out

VER="1.0.0"
echo "== Building Mortal Kombat Trilogy Remake Switch v$VER (by Breno) =="

echo "-- horizon layer (libnxgo.a)"
for f in horizon nxdl webp_ff; do
	aarch64-none-elf-gcc $NX_ARCH -O2 -Wall -ffunction-sections -D__SWITCH__ $NX_INC \
		-c horizon/$f.c -o out/$f.o
done
rm -f out/libnxgo.a
aarch64-none-elf-ar rcs out/libnxgo.a out/horizon.o out/nxdl.o out/webp_ff.o

echo "-- Ikemen GO (Go c-archive with WebP fmt=13 + Sprite Streaming LRU)"
(cd ikemen && GOEXPERIMENT=arenas go build -tags "nx gles2 netgo osusergo" \
	-buildmode=c-archive -o ../out/libikemen.a ./src)

echo "-- mkt_remake.nro"
aarch64-none-elf-gcc $NX_ARCH -O2 -D__SWITCH__ $NX_INC -Iout -Icommon -c app/main.c -o out/main.o
aarch64-none-elf-gcc $NX_ARCH -specs="$NX_SPECS" -Wl,--wrap=threadCreate \
	-Wl,--wrap=av_get_random_seed -Wl,--wrap=av_random_bytes \
	-Wl,-Map,out/mkt_remake.map out/main.o out/libikemen.a out/libnxgo.a deps/libxmp/libxmp.a \
	$NX_LIBDIRS \
	-lcurl -lSDL2 -lavfilter -lavformat -lavcodec -lswscale -lswresample -lavutil -lpostproc -lass \
	-lharfbuzz -lfreetype -lfribidi -lpng16 -ldav1d -lbz2 -lz \
	-lEGL -lglapi -ldrm_nouveau -lstdc++ -lnx -lm -o out/mkt_remake.elf

ICON="app/mkt_icon.jpg"
[ -f "$ICON" ] || ICON="app/icon.jpg"
nacptool --create "Mortal Kombat Trilogy Remake" "Breno" "$VER" out/mkt_remake.nacp
elf2nro out/mkt_remake.elf out/mkt_remake.nro --icon="$ICON" --nacp=out/mkt_remake.nacp

ls -lh out/mkt_remake.nro
