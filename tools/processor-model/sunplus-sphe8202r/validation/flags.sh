#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
gh=$(realpath "${GHIDRA_HOME:?set GHIDRA_HOME to Ghidra 12.1.3}")
export PATH="${JAVA_HOME:?set JAVA_HOME to JDK 21}/bin:$PATH"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cp -R ../SunplusSPHEAudioDSP "$tmp/"
spec="$tmp/SunplusSPHEAudioDSP/data/languages/sunplus_sphe_audio_dsp"
"$gh/Ghidra/Features/Decompiler/os/linux_x86_64/sleigh" "$spec.slaspec"
cp=$(find "$gh/Ghidra" -type f -path '*/lib/*.jar' -printf '%p:')
javac -proc:none -cp "$cp" -d "$tmp" CheckAdpcmFlags.java
java -Djava.awt.headless=true -Duser.home="$tmp" -Djava.io.tmpdir="$tmp" -cp "$tmp:$cp" \
    ghidra.app.plugin.processors.sleigh.CheckAdpcmFlags "$gh" "$spec.ldefs"
