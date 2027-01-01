#!/usr/bin/env bash
# Sao lưu tài khoản và cấu hình vào /opt/clipcascade/sao-luu, giữ 7 bản mới nhất.
# Máy chủ dừng vài giây trong lúc chép tệp, vì chép khi đang chạy có thể ra bản hỏng. Các app tự nối lại.
set -uo pipefail
# shellcheck source=scripts/v1/server/chung.sh
. "$(dirname "$(readlink -f "$0")")/chung.sh"

GIU=7

hen_gio() {
  if ! command -v cron >/dev/null; then dung "Máy này không có cron nên không hẹn giờ được."; fi
  cat >"$HEN_GIO" <<H
# Sao lưu ClipCascade mỗi đêm. Giờ của máy, thường là UTC: 20:17 UTC là 3:17 sáng ở Việt Nam.
17 20 * * * root $GOC/sao-luu.sh >$SAO_LUU/lan-cuoi.txt 2>&1
H
  chmod 644 "$HEN_GIO"
  bao "Đã hẹn sao lưu mỗi ngày lúc 20:17 giờ của máy (giờ máy bây giờ: $(date +%H:%M))."
  bao "Kết quả lần gần nhất: sudo cat $SAO_LUU/lan-cuoi.txt"
}

# Docker có lúc từ chối lần bật đầu, ví dụ khi cổng chưa được nhả. Không thử lại thì máy chủ tắt tới sáng.
bat_lai() {
  [ "$PHAI_BAT" = 1 ] || return 0
  local lan loi
  for lan in 1 2 3 4 5 6; do
    if loi=$(dc start clipcascade 2>&1); then PHAI_BAT=0; return 0; fi
    bao "Chưa bật lại được máy chủ (lần $lan): $(tail -n 1 <<<"$loi")"
    [ "$lan" = 6 ] || sleep "${CHO_BAT_LAI:-5}"
  done
  PHAI_BAT=0
  bao "Máy chủ đang TẮT. Chạy: sudo $GOC/cai-dat.sh"
  return 1
}

main() {
  can_root
  can_da_cai
  case "${1:-}" in
    --moi-dem) hen_gio; exit 0 ;;
    --bo-hen) rm -f "$HEN_GIO"; bao "Đã bỏ hẹn sao lưu mỗi đêm."; exit 0 ;;
    "") ;;
    *) dung "Cách dùng: sudo sao-luu.sh [--moi-dem | --bo-hen]" ;;
  esac
  khoa

  local tep=clipcascade.mv.db tam dich can co bat_dau
  [ -f "$DU_LIEU/$tep" ] || dung "Chưa có dữ liệu để sao lưu."
  can=$(du -sm "$DU_LIEU" | cut -f1)
  co=$(df -Pm "$GOC" | awk 'NR==2{print $4}')
  [ "$co" -gt $((can * 2 + 200)) ] || dung "Ổ đĩa còn $co MB, không đủ để sao lưu."

  mkdir -p "$SAO_LUU" && chmod 700 "$SAO_LUU"
  tam=$(mktemp -d "$SAO_LUU/.tam.XXXXXX") || dung "Không tạo được thư mục tạm."
  PHAI_BAT=0
  # shellcheck disable=SC2064  # $tam phải được thay ngay bây giờ
  trap "bat_lai; rm -rf '$tam'" EXIT
  trap 'exit 1' INT TERM HUP

  dang_chay && PHAI_BAT=1
  local dang_bat=$PHAI_BAT
  bat_dau=$SECONDS
  dc stop clipcascade >/dev/null 2>&1 || dung "Không dừng được máy chủ để sao lưu."
  mkdir "$tam/du-lieu"
  cp -a "$DU_LIEU/." "$tam/du-lieu/" && cp -a "$CAU_HINH" "$tam/cau-hinh.env" || dung "Không chép được dữ liệu."
  bat_lai || dung "Máy chủ không bật lại được sau khi chép. Chạy: sudo $GOC/cai-dat.sh"
  if [ "$dang_bat" = 1 ]; then
    cho_khoe || dung "Máy chủ không bật lại được sau khi chép. Chạy: sudo $GOC/cai-dat.sh"
    bao "Máy chủ đã chạy lại, tạm dừng $((SECONDS - bat_dau)) giây."
  fi

  dich=$SAO_LUU/clipcascade-$(date +%Y%m%d-%H%M%S).tar.gz
  # $tam chỉ root vào được. chmod vì có máy đặt sẵn quyền cho thư mục, khi đó umask không có tác dụng.
  tar -C "$tam" -czf "$tam/goi" du-lieu cau-hinh.env && gzip -t "$tam/goi" && chmod 600 "$tam/goi" \
    && mv "$tam/goi" "$dich" || dung "Không ghi được bản sao lưu."
  # Tên tệp là ngày giờ nên xếp theo tên là xếp theo thời gian.
  find "$SAO_LUU" -maxdepth 1 -type f -name 'clipcascade-[0-9]*.tar.gz' | sort -r | tail -n +$((GIU + 1)) \
    | while read -r cu; do rm -f -- "$cu"; done
  bao "Đã sao lưu: $dich ($(du -h "$dich" | cut -f1))"
  bao "Đang giữ $(find "$SAO_LUU" -maxdepth 1 -name 'clipcascade-[0-9]*.tar.gz' | wc -l) bản. Tệp này chứa tài khoản của mọi người, đừng gửi cho ai."
}

main "$@"
