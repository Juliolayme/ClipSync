#!/usr/bin/env bash
# Chỉ xem, không thay đổi gì. Kết quả không có mật khẩu hay nội dung cấu hình, nên dán vào khung chat được.
# Tệp này chạy một mình được, không cần các tệp khác trong gói.
set -u
export LC_ALL=C.UTF-8

chan=()   # điều làm cho chưa cài được
luu_y=()  # điều nên biết

co() { command -v "$1" >/dev/null 2>&1; }
dong() { # tự canh cột, vì printf đếm theo byte nên lệch với chữ có dấu
  local dem=$((24 - ${#1}))
  [ $dem -gt 0 ] || dem=1
  printf '  %s%*s%s\n' "$1" $dem '' "$2"
}
muc() { printf '\n%s\n' "$1"; }

la_root=0
[ "$(id -u)" -eq 0 ] && la_root=1

echo "KIỂM TRA MÁY CHỦ TRƯỚC KHI CÀI CLIPCASCADE"
echo "Chỉ xem, không thay đổi gì trên máy."
[ $la_root -eq 1 ] || echo "Bạn chưa chạy bằng sudo, nên vài mục có thể ghi \"không xem được\"."

# --- Hệ điều hành -----------------------------------------------------------
muc "Máy"
ten_hdh=$(. /etc/os-release 2>/dev/null && echo "${PRETTY_NAME:-không rõ}")
ma_hdh=$(. /etc/os-release 2>/dev/null && echo "${ID:-}")
ban_hdh=$(. /etc/os-release 2>/dev/null && echo "${VERSION_ID:-0}")
dong "Hệ điều hành" "${ten_hdh:-không rõ}"
if [ "$ma_hdh" != ubuntu ]; then
  chan+=("Máy này không chạy Ubuntu. Bộ cài chỉ dành cho Ubuntu 22.04 trở lên.")
elif [ "${ban_hdh%%.*}" -lt 22 ] 2>/dev/null; then
  chan+=("Ubuntu $ban_hdh quá cũ. Cần Ubuntu 22.04 trở lên.")
fi
may=$(uname -m)
dong "Bộ xử lý" "$may, $(nproc 2>/dev/null || echo '?') nhân"
case "$may" in
  x86_64|aarch64) ;;
  *) chan+=("Loại bộ xử lý $may chưa được hỗ trợ.") ;;
esac
dong "Đã chạy được" "$(uptime -p 2>/dev/null | sed 's/^up //' || true)"
[ -e /var/run/reboot-required ] && luu_y+=("Ubuntu đang chờ khởi động lại để cập nhật xong.")

# --- Bộ nhớ và ổ đĩa --------------------------------------------------------
tong=$(awk '/^MemTotal:/{print int($2/1024)}' /proc/meminfo)
trong=$(awk '/^MemAvailable:/{print int($2/1024)}' /proc/meminfo)
swap=$(awk '/^SwapTotal:/{print int($2/1024)}' /proc/meminfo)
dia=$(df -Pm /opt 2>/dev/null | awk 'NR==2{print $4}')
dong "Bộ nhớ" "tổng $tong MB, còn dùng được $trong MB"
dong "Bộ nhớ tráo đổi" "$([ "$swap" -gt 0 ] && echo "$swap MB" || echo 'không có')"
dong "Ổ đĩa còn trống" "${dia:-?} MB"
if [ "$trong" -lt 700 ]; then
  chan+=("Chỉ còn $trong MB bộ nhớ. ClipCascade cần ít nhất 700 MB, nên có 1.300 MB.")
elif [ "$trong" -lt 1300 ]; then
  luu_y+=("Bộ nhớ còn $trong MB. Cài được, nhưng khi nhiều người dùng cùng lúc có thể thiếu.")
fi
if [ "${dia:-0}" -lt 4000 ]; then
  chan+=("Ổ đĩa còn ${dia:-0} MB. Cần ít nhất 4.000 MB.")
elif [ "$dia" -lt 16000 ] && [ ! -f /opt/clipcascade/cau-hinh.env ]; then
  # Mức đặt sẵn là 10 GB, xem CC_HELD_FILES_TOTAL_GiB trong cau-hinh.mau.
  luu_y+=("Ổ đĩa còn $dia MB. Máy chủ có thể giữ tới 10 GB tệp chờ máy tắt và tệp của link, và luôn chừa lại ít nhất 1 GB. Sau khi cài, nên giảm CC_HELD_FILES_TOTAL_GiB trong cấu hình.")
fi

# --- Các cổng ---------------------------------------------------------------
# In ra tên chương trình hoặc container đang giữ cổng. Không in dòng lệnh, vì trong đó có thể có mật khẩu.
docker_goi() { # docker chạy được thì mới gọi, để không treo
  co docker && timeout 10 docker "$@" 2>/dev/null
}
ai_giu() {
  local cong=$1 hang ten kq="" c
  hang=$(ss -H -ltnp "sport = :$cong" 2>/dev/null)
  while read -r c; do
    [ -n "$c" ] && kq="$kq, container $c"
  done < <(docker_goi ps --filter "publish=$cong" --format '{{.Names}} ({{.Image}})')
  while read -r ten; do
    [ -n "$ten" ] && [ "$ten" != docker-proxy ] && kq="$kq, $ten"
  done < <(printf '%s\n' "$hang" | grep -o '(("[^"]*"' | cut -d'"' -f2 | sort -u)
  if [ -z "$kq" ] && [ -n "$hang" ]; then
    kq=", có chương trình đang dùng nhưng không xem được tên (hãy chạy bằng sudo)"
  fi
  printf '%s' "${kq#, }"
}
muc "Các cổng"
ban_80_443=""
da_cai=0
[ -f /opt/clipcascade/cau-hinh.env ] && da_cai=1
if ! co ss; then
  chan+=("Thiếu lệnh ss nên không xem được cổng nào đang bận.")
else
  for cong in 80 443 8080; do
    ai=$(ai_giu "$cong")
    dong "Cổng $cong" "${ai:-trống}"
    case "$ai" in *"container clipcascade-caddy"*) continue ;; esac
    if [ -n "$ai" ] && [ "$cong" != 8080 ]; then
      ban_80_443="$ban_80_443 $cong"
    fi
  done
  echo "  (Cổng 8080 bận cũng không sao, bộ cài không mở cổng này ra ngoài.)"
fi

# --- Chương trình có sẵn ----------------------------------------------------
muc "Máy chủ web"
thay=0
for ten in nginx apache2 httpd caddy traefik haproxy lighttpd litespeed; do
  so=$(pgrep -cx "$ten" 2>/dev/null || true)
  if [ "${so:-0}" -gt 0 ]; then dong "$ten" "đang chạy"; thay=1
  elif co "$ten"; then dong "$ten" "đã cài, không chạy"; thay=1; fi
done
[ -d /opt/bitnami ] && { dong "Bitnami" "có thư mục /opt/bitnami"; thay=1; }
[ $thay -eq 1 ] || echo "  Không thấy."

muc "Docker"
if co docker; then
  dong "Docker" "$(docker --version 2>/dev/null | cut -d, -f1)"
  if docker compose version >/dev/null 2>&1; then
    dong "Docker Compose" "$(docker compose version --short 2>/dev/null)"
  else
    dong "Docker Compose" "chưa có"
    chan+=("Có Docker nhưng thiếu Docker Compose. Bộ cài không tự sửa Docker đang có trên máy.")
  fi
  if docker_goi ps -q >/dev/null; then
    ds=$(docker_goi ps --format '  - {{.Names}} ({{.Image}}), {{.Status}}')
    echo "  Container đang chạy:"
    echo "${ds:-  - không có}"
  else
    echo "  Không xem được danh sách container (hãy chạy bằng sudo)."
    [ $la_root -eq 1 ] && chan+=("Docker đã cài nhưng không chạy.")
  fi
else
  echo "  Chưa có. Bộ cài sẽ cài từ kho của Ubuntu."
fi

# --- Mạng -------------------------------------------------------------------
muc "Mạng"
if co ufw; then
  if [ $la_root -eq 1 ]; then
    tt=$(ufw status 2>/dev/null | head -1)
    dong "Tường lửa ufw" "$([ "$tt" = "Status: active" ] && echo 'đang bật' || echo 'đang tắt')"
    [ "$tt" = "Status: active" ] && ufw status 2>/dev/null | awk 'NR>4 && NF{print "    " $0}' | head -20
  else
    dong "Tường lửa ufw" "không xem được (hãy chạy bằng sudo)"
  fi
else
  dong "Tường lửa ufw" "chưa cài"
fi
vpn=""
for mang in /sys/class/net/{wg,tun,tap,tailscale}*; do
  [ -e "$mang" ] && vpn="$vpn${mang##*/} "
done
if [ -n "$vpn" ]; then
  dong "VPN" "có mạng $vpn"
  co docker || luu_y+=("Máy có VPN. Cài Docker sẽ đổi quy tắc chuyển mạng, nên kiểm tra lại VPN sau khi cài.")
fi
echo "  Tường lửa trên trang Lightsail nằm ngoài máy này, bạn phải tự xem ở đó."

ip=""
# Hỏi máy của Amazon trước. Không có thì hỏi trang của Amazon chỉ trả về địa chỉ.
the=$(curl -s -m 2 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token 2>/dev/null || true)
if [[ "$the" =~ ^[A-Za-z0-9_=-]{20,}$ ]]; then
  ip=$(curl -s -m 2 -H "X-aws-ec2-metadata-token: $the" http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || true)
fi
unset the
[[ "$ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || ip=$(curl -4 -s -m 8 https://checkip.amazonaws.com 2>/dev/null | tr -d '[:space:]')
[[ "$ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || ip=""
dong "Địa chỉ công khai" "${ip:-không tìm được}"
[ -n "$ip" ] || luu_y+=("Không tìm được địa chỉ công khai của máy.")

ma=$(curl -s -m 10 -o /dev/null -w '%{http_code}' https://registry-1.docker.io/v2/ 2>/dev/null || true)
if [ "$ma" = 401 ] || [ "$ma" = 200 ]; then
  dong "Tải được từ Docker Hub" "có"
else
  dong "Tải được từ Docker Hub" "không"
  chan+=("Máy không tải được từ Docker Hub, nơi lấy Java và Caddy.")
fi

# --- Kết luận ---------------------------------------------------------------
echo
echo "------------------------------------------------------------"
if [ $da_cai -eq 1 ]; then
  echo "KẾT LUẬN: ClipCascade đã được cài ở /opt/clipcascade."
  [ -n "$ban_80_443" ] && echo "Cổng$ban_80_443 do chương trình khác giữ. Bình thường nếu bạn cài kiểu --sau-proxy."
  if [ ${#chan[@]} -gt 0 ]; then echo "Có điều cần xem:"; printf ' - %s\n' "${chan[@]}"; fi
elif [ ${#chan[@]} -gt 0 ]; then
  echo "KẾT LUẬN: CHƯA CÀI ĐƯỢC. Lý do:"
  printf ' - %s\n' "${chan[@]}"
  [ -n "$ban_80_443" ] && echo " - Cổng$ban_80_443 đang có chương trình khác dùng."
elif [ -n "$ban_80_443" ]; then
  echo "KẾT LUẬN: CÀI ĐƯỢC, NHƯNG PHẢI ĐI CHUNG VỚI MÁY CHỦ WEB ĐANG CÓ."
  echo " - Cổng$ban_80_443 đang có chương trình khác dùng. Chạy sudo ./cai-dat.sh để xem cần thêm gì vào đó."
else
  echo "KẾT LUẬN: CÀI ĐƯỢC NGAY. Bước tiếp theo: sudo ./cai-dat.sh"
fi
if [ ${#luu_y[@]} -gt 0 ]; then echo "Nên biết:"; printf ' - %s\n' "${luu_y[@]}"; fi
exit 0
