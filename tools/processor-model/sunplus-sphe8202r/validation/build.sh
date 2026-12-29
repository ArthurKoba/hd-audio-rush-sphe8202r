#!/usr/bin/env bash
# Ubuntu 24.04 x86_64 (WSL2). Use the two local Git mirrors as immutable sources.
set -euo pipefail
g21=$(realpath "${1:?pass path to sergev/g21k}")
open=$(realpath "${2:?pass path to wodz/open21xx}")
cd "$(dirname "$0")"
source_dir=$PWD
mkdir -p build
cd build
base=$PWD
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
h="$base/host32/usr"
if [[ ! -f "$h/lib32/libc.a" || ! -f "$h/lib/gcc/x86_64-linux-gnu/13/32/libgcc.a" ]]; then
    mkdir -p "$h"
    (cd "$work"
     apt-get download lib32gcc-13-dev libc6-i386 libc6-dev-i386 gperf
     for p in *.deb; do dpkg-deb -x "$p" "$h/.."; done)
fi
install -D -m755 "$source_dir/cc-host" "$h/bin/cc-host"
export PATH="$h/bin:$PATH"
mkdir "$work/g21k" "$work/open21xx"
git -C "$g21" archive 4a1ac30113973f051941b1b6a4645f8eb1622011 gcc | tar -xf - -C "$work/g21k"
git -C "$open" archive 55259d045abf100b83a040c3d2811613855ee96b | tar -xf - -C "$work/open21xx"
(
    cd "$work/g21k"
    patch -p1 --fuzz=0 < "$source_dir/g21-linux32.patch"
    cd gcc/g21xx
    ./configure --target=21xx --host=i686-unknown-linux --prefix="$base"
    make -j1 CC="$h/bin/cc-host" HOST_CC="$h/bin/cc-host" CFLAGS="-O0 -g" prefix="$base" all.21xx
)
(
    cd "$work/open21xx"
    make -C libas21
    make -C as21 as218x
    make -C ld21
)
mkdir -p bin
install -m755 "$work"/g21k/gcc/g21xx/{g21,cpp,cc1} "$work"/open21xx/{as21/as218x,ld21/ld21} bin/
install -m644 "$work/open21xx/ADSP-2181.ldf" bin/
sha256sum bin/* > SHA256SUMS
