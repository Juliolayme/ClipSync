#!/usr/bin/env bash
# Đổi sang bản máy chủ mới: sao lưu, thay chương trình, kiểm tra. Bản mới không chạy thì tự quay lại bản cũ.
set -uo pipefail
NGUON=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
# shellcheck source=scripts/v1/server/chung.sh
. "$NGUON/chung.sh"

ban() { sha256sum "$1" | cut -c1-12; }

quay_lai() { # quay_lai <bản sao lưu>
  local anh id
  buoc "Bản mới không chạy, đang quay lại bản cũ"
  dc logs --tail 25 clipcascade
  dc stop clipcascade >/dev/null 2>&1
  chep_chuong_trinh "$BAN_TRUOC" "$GOC" || return 1
  while read -r anh id; do docker tag "$id" "$anh" 2>/dev/null; done <"$BAN_TRUOC/anh.txt"
  # Bản mới có thể đã sửa cơ sở dữ liệu theo cách bản cũ không đọc được.
  tar -C "$BAN_TRUOC" -xzf "$1" du-lieu || return 1
  rm -rf "$DU_LIEU" && mv "$BAN_TRUOC/du-lieu" "$DU_LIEU" || return 1
  dc up -d --force-recreate >/dev/null 2>&1
  cho_khoe
}

main() {
  local jar="" goi_day_du=0 sao anh id
  DONG_Y=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --dong-y) DONG_Y=1 ;;
      *) jar=$1 ;;
    esac
    shift
  done
  can_root
  can_da_cai
  if [ -z "$jar" ]; then
    [ "$NGUON" != "$GOC" ] && [ -f "$NGUON/$JAR_TRONG_GOI" ] \
      || dung "Hãy giải nén gói mới, vào thư mục đó rồi chạy: sudo ./cap-nhat.sh"
    jar=$NGUON/$JAR_TRONG_GOI
    goi_day_du=1
    if [ -f "$NGUON/SHA256SUMS" ]; then
      (cd "$NGUON" && sha256sum --quiet -c SHA256SUMS >/dev/null 2>&1) || dung "Có tệp trong gói bị hỏng hoặc bị sửa. Hãy tải lại. Chưa có gì thay đổi."
    fi
  fi
  [ -f "$jar" ] || dung "Không thấy tệp $jar."
  jar_dung "$jar" || dung "Tệp $jar bị hỏng hoặc không phải máy chủ ClipCascade. Chưa có gì thay đổi."

  bao "Bản đang dùng: $(ban "$GOC/server.jar")"
  bao "Bản mới:       $(ban "$jar")"
  cmp -s "$jar" "$GOC/server.jar" && bao "Hai bản máy chủ giống nhau. Lần này chỉ cập nhật Java, Caddy và các lệnh."
  bao "Sẽ sao lưu, thay chương trình rồi kiểm tra. Bản mới không chạy thì tự quay lại bản cũ."
  bao "Dữ liệu và cấu hình giữ nguyên. Máy chủ ngừng khoảng một phút, các app tự nối lại."
  hoi "Làm tiếp?" || { bao "Đã dừng. Chưa có gì thay đổi."; exit 0; }
  khoa

  buoc "Sao lưu"
  "$GOC/sao-luu.sh" || dung "Chưa sao lưu được nên không cập nhật."
  sao=$(find "$SAO_LUU" -maxdepth 1 -name 'clipcascade-[0-9]*.tar.gz' | sort | tail -1)
  rm -rf "$BAN_TRUOC"
  chep_chuong_trinh "$GOC" "$BAN_TRUOC" || dung "Không giữ lại được bản cũ nên không cập nhật."
  chmod 700 "$BAN_TRUOC"
  : >"$BAN_TRUOC/anh.txt"
  for anh in "${ANH[@]}"; do
    id=$(docker image inspect -f '{{.Id}}' "$anh" 2>/dev/null) && echo "$anh $id" >>"$BAN_TRUOC/anh.txt"
  done

  buoc "Thay chương trình"
  dc pull -q 2>/dev/null || bao "Không tải được Java hoặc Caddy mới, dùng tiếp bản đang có."
  if [ $goi_day_du -eq 1 ]; then chep_chuong_trinh "$NGUON" "$GOC" || dung "Không chép được. Chạy: sudo $GOC/cai-dat.sh"; fi
  install -m 644 "$jar" "$GOC/.server.jar.moi" && mv -f "$GOC/.server.jar.moi" "$GOC/server.jar" || dung "Không chép được. Chạy: sudo $GOC/cai-dat.sh"
  tao_thu_muc || dung "Không tạo được thư mục trong $GOC. Chạy: sudo $GOC/cai-dat.sh"
  dc up -d --force-recreate --remove-orphans
  if cho_khoe && cho_https 60; then
    # Ảnh Java và Caddy cũ không còn ai dùng thì bỏ, để không đầy ổ đĩa.
    while read -r anh id; do
      [ "$(docker image inspect -f '{{.Id}}' "$anh" 2>/dev/null)" = "$id" ] || docker image rm "$id" >/dev/null 2>&1
    done <"$BAN_TRUOC/anh.txt"
    bao "Đã cập nhật xong và máy chủ đang chạy bình thường."
    return
  fi
  if quay_lai "$sao"; then
    dung "Bản mới không chạy được. Máy chủ đã quay lại bản cũ và đang chạy bình thường, dữ liệu như trước khi cập nhật."
  fi
  dung "Bản mới không chạy và chưa quay lại được bản cũ. Bản sao lưu ở $sao. Chạy: sudo $GOC/cai-dat.sh"
}

main "$@"
