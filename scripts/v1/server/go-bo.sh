#!/usr/bin/env bash
# Gỡ ClipCascade. Chỉ xóa những gì bộ cài đã tạo. Dữ liệu được giữ lại, trừ khi bạn trả lời hai lần là xóa.
set -uo pipefail
# shellcheck source=scripts/v1/server/chung.sh
. "$(dirname "$(readlink -f "$0")")/chung.sh"

main() {
  local xoa=0 go="" anh t co_docker=0
  can_root
  can_da_cai
  bao "Sẽ dừng và gỡ máy chủ ClipCascade: container, mạng riêng, chương trình, chứng chỉ HTTPS và lịch hẹn sao lưu."
  bao "Các container, website và tệp khác trên máy không bị đụng tới."
  hoi "Gỡ ClipCascade?" || { bao "Đã dừng. Chưa có gì thay đổi."; exit 0; }
  if hoi "Xóa luôn tài khoản, cấu hình và mọi bản sao lưu trên máy này? Trả lời \"không\" là giữ lại."; then
    printf 'Không lấy lại được sau khi xóa. Gõ XOA DU LIEU để xác nhận: '
    read -r go || true
    echo
    [ "$go" = "XOA DU LIEU" ] && xoa=1 || bao "Không đúng chữ xác nhận, nên dữ liệu được giữ lại."
  fi
  khoa

  dc down --remove-orphans || dung "Không dừng được container. Chưa xóa gì khác."
  rm -f "$HEN_GIO"
  if [ -f "$GOC/.anh-do-bo-cai" ]; then
    # Không ép: container khác còn dùng thì Docker giữ lại, và lần gỡ sau sẽ thử tiếp.
    sort -u "$GOC/.anh-do-bo-cai" | while read -r anh; do
      docker image rm "$anh" >/dev/null 2>&1 || echo "$anh"
    done >"$GOC/.anh-con-lai"
    mv -f "$GOC/.anh-con-lai" "$GOC/.anh-do-bo-cai"
    [ -s "$GOC/.anh-do-bo-cai" ] || rm -f "$GOC/.anh-do-bo-cai"
  fi
  [ -f "$GOC/.docker-do-bo-cai" ] && co_docker=1

  for t in "${TEP[@]}" server.jar; do rm -f "${GOC:?}/$t"; done
  rm -rf "${GOC:?}/caddy" "${BAN_TRUOC:?}" "${GOC:?}/.du-lieu-cu"
  if [ $xoa -eq 1 ]; then
    rm -rf "${DU_LIEU:?}" "${TEP_GIU:?}" "${SAO_LUU:?}"
    rm -f "$CAU_HINH" "$GOC/.docker-do-bo-cai" "$GOC/.anh-do-bo-cai"
    rmdir "$GOC" 2>/dev/null || bao "Còn tệp không phải của bộ cài trong $GOC nên thư mục được giữ lại."
    bao "Đã gỡ và xóa hết dữ liệu."
  else
    bao "Đã gỡ. Dữ liệu còn ở $DU_LIEU, bản sao lưu ở $SAO_LUU, cấu hình ở $CAU_HINH."
    bao "Cài lại bằng cai-dat.sh thì mọi tài khoản trở lại như cũ."
  fi
  if [ $co_docker -eq 1 ]; then
    bao "Docker do bộ cài thêm vào vẫn còn, vì chương trình khác có thể đang dùng."
    bao "Nếu chắc là không: sudo apt-get remove docker.io docker-compose-v2"
  fi
}

main "$@"
