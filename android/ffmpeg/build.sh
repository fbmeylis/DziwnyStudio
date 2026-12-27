#!/bin/bash
# Builds FFmpeg with x264 for Android as one program without other files: android/ffmpeg/out/<abi>/libffmpeg.so
# Android only lets an app start programs that sit among its own libraries, hence the name.
set -euo pipefail
ABI=$1; API=26; FFMPEG=7.1.1
cd "$(dirname "$0")"
NDK=${ANDROID_NDK_LATEST_HOME:-$ANDROID_NDK_HOME}
BIN=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin
case $ABI in
  arm64-v8a) HOST=aarch64-linux-android; ARCH=aarch64;;
  x86_64) HOST=x86_64-linux-android; ARCH=x86_64; sudo apt-get install -y -q nasm;;
esac
WORK=$PWD/work/$ABI; KIT=$WORK/kit; mkdir -p "$KIT" "out/$ABI"
export CC=$BIN/$HOST$API-clang AR=$BIN/llvm-ar RANLIB=$BIN/llvm-ranlib STRIP=$BIN/llvm-strip NM=$BIN/llvm-nm
cd "$WORK"
[ -d x264 ] || git clone -q --depth 1 -b stable https://code.videolan.org/videolan/x264.git
(cd x264 && { [ "$ARCH" = x86_64 ] && export AS=nasm || true; } && ./configure --prefix="$KIT" --host=$HOST --cross-prefix="$BIN/llvm-" \
  --enable-static --enable-pic --disable-cli --disable-opencl && make -j"$(nproc)" && make install) > x264.log 2>&1 || { tail -40 x264.log; exit 1; }
[ -d ffmpeg-$FFMPEG ] || curl -sSfL https://ffmpeg.org/releases/ffmpeg-$FFMPEG.tar.xz | tar xJ
cd ffmpeg-$FFMPEG
export PKG_CONFIG_LIBDIR="$KIT/lib/pkgconfig"
./configure --prefix="$KIT" --target-os=android --arch=$ARCH --enable-cross-compile --cc="$CC" --ar="$AR" --ranlib="$RANLIB" --strip="$STRIP" --nm="$NM" \
  --pkg-config=pkg-config --pkg-config-flags=--static --enable-gpl --enable-libx264 --enable-static --disable-shared --enable-pic \
  --disable-doc --disable-ffplay --disable-ffprobe --disable-network --disable-debug --disable-avdevice --disable-vulkan \
  --extra-cflags="-I$KIT/include -O3" --extra-ldflags="-L$KIT/lib -Wl,-z,max-page-size=16384" > ../ffmpeg.log 2>&1 || { tail -40 ../ffmpeg.log ffbuild/config.log; exit 1; }
make -j"$(nproc)" >> ../ffmpeg.log 2>&1 || { tail -40 ../ffmpeg.log; exit 1; }
"$STRIP" -o "../../../out/$ABI/libffmpeg.so" ffmpeg
ls -la "../../../out/$ABI"
