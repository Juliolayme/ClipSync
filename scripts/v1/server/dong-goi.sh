#!/usr/bin/env bash
# Builds the server kit: dong-goi.sh <server jar> <output directory>
# Not part of the kit. Makes <output directory>/clipcascade-may-chu.tar.gz, the guide and the license beside it.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
jar=$(readlink -f "$1")
out=$2
name=clipcascade-may-chu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
kit=$work/$name
mkdir -p "$kit" "$out"

cp "$here"/{chung,kiem-tra,cai-dat,sao-luu,khoi-phuc,dat-lai-mat-khau,cap-nhat,go-bo}.sh "$here"/compose*.yml "$here/Caddyfile" \
  "$here"/proxy-* "$here/cau-hinh.mau" "$kit/"
cp "$repo/docs/v1/server/HUONG_DAN_LIGHTSAIL.md" "$kit/"
cp "$repo/LICENSE" "$kit/LICENSE.txt"
cp "$jar" "$kit/ClipCascade-Server-JRE_21.jar"
# What is inside the jar, and the licences of it. Stops here if one is missing. Only the machine that built the jar
# can tell, so a text that it has put beside the jar is taken as it is.
if [ -f "${jar%.jar}-licences.txt" ]; then
  cp "${jar%.jar}-licences.txt" "$kit/GIAY_PHEP_THU_VIEN.txt"
else
  python3 -B "$repo/scripts/licences/server.py" "$jar" "$kit/GIAY_PHEP_THU_VIEN.txt"
fi
commit=${GITHUB_SHA:-$(git -C "$repo" rev-parse HEAD)}
cat > "$kit/PHIEN_BAN.txt" <<TXT
Máy chủ ClipCascade cho máy thuê
Mã nguồn: https://github.com/Juliolayme/clipsync/tree/$commit
Dựa trên ClipCascade của Sathvik Rao Poladi: https://github.com/Sathvik-Rao/ClipCascade
Giấy phép: GPL-3.0, xem LICENSE.txt
Các thư viện bên trong và giấy phép của chúng: GIAY_PHEP_THU_VIEN.txt
TXT
chmod 755 "$kit"/*.sh
chmod 644 "$kit/chung.sh"
(cd "$kit" && sha256sum -- * > "$work/sums" && mv "$work/sums" SHA256SUMS)
# Numeric owner 0, so that unpacking with sudo gives no file to an unknown user.
tar -C "$work" --owner=0 --group=0 --numeric-owner -czf "$out/$name.tar.gz" "$name"
cp "$kit/HUONG_DAN_LIGHTSAIL.md" "$kit/LICENSE.txt" "$out/"
