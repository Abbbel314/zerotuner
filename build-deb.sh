#!/usr/bin/env bash
# 打 .deb（在 Debian / 树莓派 / WSL 上跑，Windows 原生不行）
#   ./build-deb.sh                产出 dist/zerotuner_0.1.0_arm64.deb
#   VERSION=0.2.0 ./build-deb.sh  改版本号
set -euo pipefail

VERSION="${VERSION:-0.1.0}"
ARCH="${ARCH:-arm64}"
NAME="zerotuner"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAGE="$HERE/build/$NAME"
DIST="$HERE/dist"

command -v dpkg-deb >/dev/null || { echo "需要 dpkg-deb（Debian/Ubuntu/WSL）"; exit 1; }
[ -f "$HERE/assets/icon.png" ] || python3 "$HERE/make_assets.py"

rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/opt/zerotuner" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/share/APPLaunch/applications" \
         "$STAGE/usr/share/APPLaunch/share/images"

cp -r "$HERE/tn" "$HERE/assets" "$HERE/main.py" "$STAGE/opt/zerotuner/"
if [ -f "$HERE/config.json" ]; then cp "$HERE/config.json" "$STAGE/opt/zerotuner/"; fi
find "$STAGE" -name '__pycache__' -type d -prune -exec rm -rf {} +

cat > "$STAGE/usr/bin/zerotuner" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /opt/zerotuner/main.py "$@"
EOF
chmod 755 "$STAGE/usr/bin/zerotuner"

install -m 644 "$HERE/packaging/zerotuner.desktop" \
    "$STAGE/usr/share/APPLaunch/applications/zerotuner.desktop"
install -m 644 "$HERE/assets/icon.png" \
    "$STAGE/usr/share/APPLaunch/share/images/zerotuner.png"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: $NAME
Version: $VERSION
Section: sound
Priority: optional
Architecture: $ARCH
Depends: python3, python3-pil, python3-numpy, alsa-utils
Maintainer: abbbel <abbbel@local>
Description: Guitar and ukulele tuner for CardputerZero
 Chromatic-style string tuner drawn straight to fbdev. Detects pitch with
 YIN, shows the nearest string, cents deviation and a needle gauge, and can
 play reference tones. Supports guitar, ukulele and bass presets.
EOF

mkdir -p "$DIST"
dpkg-deb --root-owner-group -Zxz --build "$STAGE" "$DIST/${NAME}_${VERSION}_${ARCH}.deb"
echo "产出：$DIST/${NAME}_${VERSION}_${ARCH}.deb"
