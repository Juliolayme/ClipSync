#!/usr/bin/env bash
# Đưa dữ liệu từ một bản sao lưu, hoặc từ máy chủ chạy ở nhà, vào máy chủ này.
set -uo pipefail
# shellcheck source=scripts/v1/server/chung.sh
. "$(dirname "$(readlink -f "$0")")/chung.sh"

main() {
  local tep="" tam cu
  DONG_Y=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --dong-y) DONG_Y=1 ;;
      *) tep=$1 ;;
    esac
    shift
  done
  can_root
  can_da_cai
  if [ -z "$tep" ]; then
    bao "Cách dùng: sudo $GOC/khoi-phuc.sh TỆP"
    bao "TỆP là bản sao lưu .tar.gz, hoặc tệp clipcascade.mv.db của máy chủ ở nhà."
    bao "Các bản sao lưu đang có:"
    find "$SAO_LUU" -maxdepth 1 -name 'clipcascade-[0-9]*.tar.gz' | sort -r | sed 's/^/  /'
    exit 1
  fi
  [ -f "$tep" ] || dung "Không thấy tệp $tep."

  # Lấy dữ liệu ra trước, kể cả khi bản này sắp bị xóa vì đã có 7 bản mới hơn.
  tam=$(mktemp -d "$GOC/.khoi-phuc.XXXXXX") || dung "Không tạo được thư mục tạm."
  # shellcheck disable=SC2064
  trap "rm -rf '$tam'" EXIT
  case "$tep" in
    *.tar.gz)
      tar -C "$tam" --no-same-owner --no-same-permissions -xzf "$tep" du-lieu 2>/dev/null || dung "$tep không phải bản sao lưu của ClipCascade." ;;
    *.mv.db)
      mkdir "$tam/du-lieu" && cp "$tep" "$tam/du-lieu/clipcascade.mv.db" || dung "Không chép được $tep." ;;
    *) dung "Cần tệp .tar.gz hoặc .mv.db." ;;
  esac
  [ -s "$tam/du-lieu/clipcascade.mv.db" ] || dung "Trong tệp không có dữ liệu của ClipCascade."
  find "$tam/du-lieu" -type l -delete
  chown -R "$NGUOI_CHAY:$NGUOI_CHAY" "$tam/du-lieu" && chmod 700 "$tam/du-lieu"

  bao "Dữ liệu đang có sẽ được sao lưu, rồi thay bằng dữ liệu trong $tep."
  bao "Mọi tài khoản và mật khẩu sẽ theo tệp đó: ai đổi mật khẩu sau lúc sao lưu thì dùng lại mật khẩu cũ."
  bao "Mọi thiết bị phải đăng nhập lại. Cấu hình và tên miền giữ nguyên."
  hoi "Làm tiếp?" || { bao "Đã dừng. Chưa có gì thay đổi."; exit 0; }
  khoa
  if [ -f "$DU_LIEU/clipcascade.mv.db" ]; then
    buoc "Sao lưu dữ liệu đang có"
    "$GOC/sao-luu.sh" || dung "Chưa sao lưu được nên không khôi phục."
  fi

  buoc "Thay dữ liệu"
  # Từ đây làm cho xong dù cửa sổ SSH bị đóng. Dừng giữa chừng thì dữ liệu cũ đã vào mà các lần đăng nhập cũ vẫn còn.
  trap '' HUP INT TERM
  cu=$GOC/.du-lieu-cu
  rm -rf "$cu"
  dc stop clipcascade >/dev/null 2>&1
  mv "$DU_LIEU" "$cu" && mv "$tam/du-lieu" "$DU_LIEU" || dung "Không thay được dữ liệu. Dữ liệu cũ nằm ở $cu hoặc $DU_LIEU."
  # Bản sao lưu còn giữ những lần đăng nhập lúc đó, cả của máy đã bị đăng xuất sau này. Bỏ hết trước khi bật.
  if lenh_cuu_ho end-all-logins; then
    # Tạo lại container, vì container cũ còn gắn với thư mục cũ.
    dc up -d --force-recreate clipcascade >/dev/null 2>&1
    if cho_khoe; then
      rm -rf "$cu"
      bao "Đã khôi phục xong. Hãy đăng nhập lại trên từng thiết bị, bằng mật khẩu của lúc sao lưu."
      bao "Nếu có máy bị mất hoặc đã bỏ sau lúc đó, hãy đổi mật khẩu thêm một lần."
      return
    fi
  fi
  buoc "Máy chủ không chạy được với dữ liệu này, đang trả lại dữ liệu cũ"
  dc logs --tail 15 clipcascade
  dc stop clipcascade >/dev/null 2>&1
  rm -rf "$DU_LIEU" && mv "$cu" "$DU_LIEU"
  dc up -d --force-recreate clipcascade >/dev/null 2>&1
  cho_khoe || dung "Dữ liệu cũ đã được trả lại nhưng máy chủ chưa chạy. Chạy: sudo $GOC/cai-dat.sh"
  dung "Không dùng được tệp này. Máy chủ đang chạy với dữ liệu như trước."
}

main "$@"
