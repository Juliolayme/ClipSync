#!/usr/bin/env bash
# Đặt mật khẩu mới cho người quản trị khi quên mật khẩu. Máy chủ dừng trong lúc đó và không mở cổng nào.
set -uo pipefail
# shellcheck source=scripts/v1/server/chung.sh
. "$(dirname "$(readlink -f "$0")")/chung.sh"

main() {
  DONG_Y=0
  case "${1:-}" in
    --dong-y) DONG_Y=1 ;;
    "") ;;
    *) dung "Cách dùng: sudo $GOC/dat-lai-mat-khau.sh" ;;
  esac
  can_root
  can_da_cai
  [ -f "$DU_LIEU/clipcascade.mv.db" ] || dung "Chưa có dữ liệu nên chưa có mật khẩu nào để đặt lại."
  bao "Người quản trị sẽ có mật khẩu mới do máy tạo. Mọi thiết bị của mọi người phải đăng nhập lại."
  bao "Máy chủ dừng khoảng nửa phút. Tài khoản và mật khẩu của người khác giữ nguyên."
  hoi "Làm tiếp?" || { bao "Đã dừng. Chưa có gì thay đổi."; exit 0; }
  khoa

  local ket_qua
  trap 'dc start clipcascade >/dev/null 2>&1' EXIT
  dc stop clipcascade >/dev/null 2>&1 || dung "Không dừng được máy chủ. Chưa có gì thay đổi."
  lenh_cuu_ho reset-admin-password
  ket_qua=$?
  trap - EXIT
  dc start clipcascade >/dev/null 2>&1
  cho_khoe || dung "Máy chủ không bật lại được. Chạy: sudo $GOC/cai-dat.sh"
  [ $ket_qua = 0 ] || dung "Chưa đặt lại được mật khẩu. Máy chủ đang chạy như trước."
  bao "Máy chủ đã chạy lại."
}

main "$@"
