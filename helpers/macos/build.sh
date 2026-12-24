#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
OUT="$DIR/my_pc_agent_macos"

swiftc -O "$DIR/MacHelper.swift" \
  -framework AppKit \
  -framework ApplicationServices \
  -framework CoreGraphics \
  -o "$OUT"

codesign --force --sign - "$OUT"

echo "Built and signed $OUT"
