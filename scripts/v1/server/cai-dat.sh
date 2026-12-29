#!/usr/bin/env bash
# Cài máy chủ ClipCascade vào /opt/clipcascade. Hỏi một lần trước khi thay đổi máy.
# Chạy lại lần nữa thì giữ nguyên dữ liệu và cấu hình, chỉ áp dụng cấu hình mới và bật lại.
set -uo pipefail
NGUON=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
# shellcheck source=scripts/v1/server/chung.sh
. "$NGUON/chung.sh"

huong_dan() {
  cat <<'H'
Cách dùng: sudo ./cai-dat.sh [tùy chọn]

  --ten-mien TÊN        Tên miền đã trỏ về máy này, ví dụ clip.example.com
  --sau-proxy           Máy đã có nginx, Caddy hoặc Traefik giữ cổng 80 và 443
  --dia-chi-nghe IP     Chỉ mở cổng 80 và 443 ở một địa chỉ của máy, khi chương trình khác
                        đang dùng cổng đó ở địa chỉ khác. Bình thường không cần
  --dong-y              Không hỏi lại, dùng khi chạy tự động
  --bo-qua-dns          Không kiểm tra tên miền đã trỏ đúng chưa
  --chung-chi-noi-bo    Dùng chứng chỉ tự tạo, chỉ để thử. App và trình duyệt sẽ báo không tin
H
}

TEN="" SAU_PROXY=0 DONG_Y=0 BO_QUA_DNS=0 TLS="" CONG=8080 NGHE=0.0.0.0

lay_tuy_chon() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --ten-mien) [ $# -ge 2 ] || dung "Thiếu tên miền sau --ten-mien."; TEN=$2; shift ;;
      --sau-proxy) SAU_PROXY=1 ;;
      --dia-chi-nghe) [ $# -ge 2 ] || dung "Thiếu địa chỉ sau --dia-chi-nghe."; NGHE=$2; shift ;;
      --dong-y) DONG_Y=1 ;;
      --bo-qua-dns) BO_QUA_DNS=1 ;;
      --chung-chi-noi-bo) TLS="tls internal" ;;
      -h|--help) huong_dan; exit 0 ;;
      *) huong_dan; dung "Không hiểu tùy chọn: $1" ;;
    esac
    shift
  done
}

chuan_ten() { # bỏ https:// và phần thừa, đổi sang chữ thường
  local t=${1,,}
  t=${t#http://}; t=${t#https://}; t=${t%%/*}; t=${t%.}
  printf '%s' "$t" | tr -d '[:space:]'
}

ten_dung() {
  [[ ${#1} -le 253 && "$1" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]$ ]]
}

# In ra tên chương trình hoặc container đang giữ cổng, trừ container của chính ClipCascade.
ai_giu_cong() {
  local cong=$1 hang c ten kq=""
  hang=$(ss -H -ltnp "sport = :$cong" 2>/dev/null)
  if [ "$NGHE" != 0.0.0.0 ]; then
    # Chỉ tính những gì trùng với địa chỉ mình sẽ dùng.
    hang=$(awk -v a="$NGHE:$cong" -v b="0.0.0.0:$cong" -v c="*:$cong" -v d="[::]:$cong" '$4==a || $4==b || $4==c || $4==d' <<<"$hang")
    [ -n "$hang" ] || return 0
  fi
  if command -v docker >/dev/null; then
    while IFS='|' read -r c ten; do
      [ -n "$c" ] || continue
      [ "$ten" = clipcascade ] && { printf ''; return; }
      kq="$kq container:$c"
    done < <(docker ps --filter "publish=$cong" --format '{{.Names}}:{{.Image}}|{{.Label "com.docker.compose.project"}}' 2>/dev/null)
  fi
  while read -r ten; do
    [ -n "$ten" ] && [ "$ten" != docker-proxy ] && kq="$kq $ten"
  done < <(printf '%s\n' "$hang" | grep -o '(("[^"]*"' | cut -d'"' -f2 | sort -u)
  [ -z "$kq" ] && [ -n "$hang" ] && kq=" chương-trình-không-rõ-tên"
  printf '%s' "${kq# }"
}

in_mau_proxy() { # in_mau_proxy <tên tìm thấy> <tên miền> <cổng>
  local tim=${1,,} ten=${2:-TEN-MIEN-CUA-BAN} cong=$3 thay=0 loai tep
  for loai in nginx:proxy-nginx.conf caddy:proxy-caddy.txt traefik:proxy-traefik.yml; do
    [[ "$tim" = *${loai%%:*}* ]] || continue
    thay=1
    tep=${loai#*:}
    printf '\n===== Thêm vào %s =====\n' "${loai%%:*}"
    sed -e "s/__TEN_MIEN__/$ten/g" -e "s/__CONG__/$cong/g" "$NGUON/$tep"
  done
  if [ $thay -eq 0 ]; then
    bao "Bộ này có sẵn mẫu cho nginx, Caddy và Traefik, chưa có mẫu cho chương trình trên máy bạn."
    for tep in proxy-nginx.conf proxy-caddy.txt proxy-traefik.yml; do
      printf '\n===== %s =====\n' "$tep"
      sed -e "s/__TEN_MIEN__/$ten/g" -e "s/__CONG__/$cong/g" "$NGUON/$tep"
    done
  fi
}

kiem_tra_goi() {
  local t
  for t in "${TEP[@]}" "$JAR_TRONG_GOI"; do
    [ -f "$NGUON/$t" ] || dung "Gói thiếu tệp $t. Hãy giải nén lại cả gói."
  done
  if [ -f "$NGUON/SHA256SUMS" ]; then
    (cd "$NGUON" && sha256sum --quiet -c SHA256SUMS >/dev/null 2>&1) || dung "Có tệp trong gói bị hỏng hoặc bị sửa. Hãy tải và giải nén lại."
  fi
  jar_dung "$NGUON/$JAR_TRONG_GOI" || dung "Tệp máy chủ $JAR_TRONG_GOI bị hỏng. Hãy tải lại gói."
}

kiem_tra_may() {
  local trong dia
  # shellcheck disable=SC1091
  [ "$(. /etc/os-release && echo "$ID")" = ubuntu ] || dung "Bộ cài chỉ dành cho Ubuntu."
  # shellcheck disable=SC1091
  [ "$(. /etc/os-release && echo "${VERSION_ID%%.*}")" -ge 22 ] || dung "Cần Ubuntu 22.04 trở lên."
  case "$(uname -m)" in x86_64|aarch64) ;; *) dung "Loại bộ xử lý $(uname -m) chưa được hỗ trợ." ;; esac
  trong=$(awk '/^MemAvailable:/{print int($2/1024)}' /proc/meminfo)
  [ "$trong" -ge 700 ] || dung "Chỉ còn $trong MB bộ nhớ, cần ít nhất 700 MB."
  dia=$(df -Pm /opt | awk 'NR==2{print $4}')
  [ "$dia" -ge 4000 ] || dung "Ổ đĩa còn $dia MB, cần ít nhất 4.000 MB."
  if command -v docker >/dev/null; then
    docker compose version >/dev/null 2>&1 || dung "Máy có Docker nhưng thiếu Docker Compose. Bộ cài không tự sửa Docker đang có, để không làm hỏng thứ khác."
    docker info >/dev/null 2>&1 || dung "Docker đã cài nhưng không chạy. Xem bằng lệnh: sudo systemctl status docker"
  fi
}

chon_ten() {
  local ip goi_y tra_loi=""
  if [ -z "$TEN" ]; then
    ip=$(dia_chi_cong_khai)
    bao "Máy chủ cần một tên để có HTTPS."
    bao " - Có tên miền rồi: tạo bản ghi A trỏ về ${ip:-địa chỉ của máy này}, rồi gõ tên đó, ví dụ clip.example.com."
    if [ -n "$ip" ]; then
      goi_y="${ip//./-}.sslip.io"
      bao " - Chưa có: nhấn Enter để dùng tên miễn phí $goi_y."
      bao "   Tên này gắn với địa chỉ IP và dựa vào dịch vụ sslip.io của người khác: đổi địa chỉ IP, hoặc dịch vụ đó ngừng, thì mọi app phải đăng nhập lại với địa chỉ mới."
    fi
    printf 'Tên miền: '
    read -r tra_loi || true
    echo
    TEN=${tra_loi:-${goi_y:-}}
    [ -n "$TEN" ] || dung "Chưa có tên miền. Chưa có gì thay đổi trên máy."
  fi
  TEN=$(chuan_ten "$TEN")
  ten_dung "$TEN" || dung "\"$TEN\" không phải là tên miền. Cần dạng clip.example.com, không có cổng và đường dẫn. Chưa có gì thay đổi trên máy."
}

kiem_tra_dns() {
  local ip tro
  [ $BO_QUA_DNS -eq 1 ] || [ -n "$TLS" ] || [ $SAU_PROXY -eq 1 ] && return
  ip=$(dia_chi_cong_khai)
  [ -n "$ip" ] || { bao "Không tìm được địa chỉ công khai của máy nên không kiểm tra được tên miền."; return; }
  tro=$(getent ahostsv4 "$TEN" | awk '{print $1}' | sort -u | tr '\n' ' ')
  if [[ " $tro" != *" $ip "* ]]; then
    dung "$TEN chưa trỏ về máy này. Máy có địa chỉ $ip, còn tên đang trỏ về: ${tro:-chưa đâu cả}.
Vào nơi quản lý tên miền, tạo bản ghi A trỏ về $ip, chờ ít phút rồi chạy lại. Chưa có gì thay đổi trên máy."
  fi
  if getent ahostsv6 "$TEN" | awk '{print $1}' | grep -v '^::ffff:' | grep -q :; then
    dung "$TEN có bản ghi AAAA (IPv6). Bộ này chỉ dùng IPv4, nên hãy xóa bản ghi AAAA rồi chạy lại. Chưa có gì thay đổi trên máy."
  fi
}

kiem_tra_nghe() {
  [ "$NGHE" = 0.0.0.0 ] && return
  [[ "$NGHE" =~ ^[0-9]+(\.[0-9]+){3}$ ]] && hostname -I | tr ' ' '\n' | grep -qxF "$NGHE" \
    || dung "$NGHE không phải địa chỉ của máy này. Các địa chỉ đang có: $(hostname -I)"
}

kiem_tra_cong() {
  local cong ai het=""
  for cong in 80 443; do
    ai=$(ai_giu_cong "$cong")
    [ -n "$ai" ] || continue
    bao "Cổng $cong đang do chương trình khác dùng: $ai"
    het="$het $ai"
  done
  [ -n "$het" ] || return 0
  bao
  bao "DỪNG LẠI. Chưa có gì thay đổi trên máy."
  bao "Máy này đã có máy chủ web, nên ClipCascade phải đứng sau nó. Làm hai bước:"
  bao "1. Chạy: sudo ./cai-dat.sh --sau-proxy${TEN:+ --ten-mien $TEN}"
  bao "2. Thêm đoạn dưới đây vào máy chủ web. Bước 1 sẽ in lại đoạn này với đúng tên và cổng."
  in_mau_proxy "$het" "$TEN" "$CONG"
  exit 3
}

chon_cong() { # cổng trên 127.0.0.1 cho kiểu sau-proxy
  local c
  for c in 8080 18080 18081 18082 18083; do
    [ -z "$(ss -H -ltn "sport = :$c")" ] && { CONG=$c; return; }
  done
  dung "Không tìm được cổng trống trên máy. Chưa có gì thay đổi."
}

cai_docker() {
  command -v docker >/dev/null && return
  buoc "Cài Docker từ kho của Ubuntu"
  export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
  apt-get update -q || dung "Không tải được danh sách gói của Ubuntu."
  apt-get install -y -q docker.io docker-compose-v2 || dung "Không cài được Docker. Chạy lại lệnh này để thử lại."
  systemctl enable --now docker >/dev/null 2>&1
  docker info >/dev/null 2>&1 || dung "Docker đã cài nhưng không chạy. Xem bằng lệnh: sudo systemctl status docker"
  mkdir -p "$GOC" && touch "$GOC/.docker-do-bo-cai"
}

ghi_cau_hinh() {
  local kieu=caddy tam
  [ $SAU_PROXY -eq 1 ] && kieu=sau-proxy
  tam=$(mktemp "$GOC/.cau-hinh.XXXXXX") || return 1
  sed -e "s/__TEN_MIEN__/$TEN/" -e "s/__KIEU__/$kieu/" -e "s/__CONG__/$CONG/" -e "s/__TLS__/$TLS/" -e "s/__NGHE__/$NGHE/" "$NGUON/cau-hinh.mau" >"$tam" \
    && chmod 600 "$tam" && mv -f "$tam" "$CAU_HINH"
}

tao_thu_muc() {
  mkdir -p "$GOC" "$DU_LIEU" "$SAO_LUU" "$GOC/caddy/data" "$GOC/caddy/config" \
    && chown "$NGUOI_CHAY:$NGUOI_CHAY" "$DU_LIEU" \
    && chmod 700 "$DU_LIEU" "$SAO_LUU" "$GOC/caddy"
}

tai_anh() {
  local anh
  for anh in "${ANH[@]}"; do
    [ "$anh" = caddy:2-alpine ] && [ "$(doc CLIPCASCADE_KIEU)" = sau-proxy ] && continue
    docker image inspect "$anh" >/dev/null 2>&1 && continue
    bao "Tải $anh"
    docker pull -q "$anh" >/dev/null || dung "Không tải được $anh. Kiểm tra mạng của máy rồi chạy lại."
    # Chỉ xóa lúc gỡ bỏ những gì bộ cài đã tải.
    echo "$anh" >>"$GOC/.anh-do-bo-cai"
  done
}

bat_len() {
  dc up -d --remove-orphans || dung "Không bật được. Dữ liệu vẫn còn nguyên, bạn có thể chạy lại lệnh này."
  bao "Chờ máy chủ sẵn sàng, thường dưới một phút."
  if ! cho_khoe; then
    dc logs --tail 40 clipcascade
    dung "Máy chủ không khởi động được. Phần nhật ký ở trên cho biết lý do. Dữ liệu vẫn còn nguyên."
  fi
}

in_ket_qua() { # in_ket_qua <lần đầu: 1 hoặc 0>
  local ten mk=$DU_LIEU/initial_admin_password.txt kieu
  ten=$(doc CLIPCASCADE_TEN_MIEN)
  kieu=$(doc CLIPCASCADE_KIEU)
  if [ "$kieu" != sau-proxy ]; then
    bao "Chờ chứng chỉ HTTPS, tối đa vài phút."
    if ! cho_https; then
      bao
      bao "MÁY CHỦ ĐÃ CHẠY NHƯNG CHƯA CÓ HTTPS. Thường do một trong ba điều:"
      bao " - Tường lửa trên trang Lightsail chưa mở cổng 80 và 443 (TCP)."
      bao " - Tên $ten chưa trỏ về máy này."
      bao " - Nơi cấp chứng chỉ tạm hết lượt cho tên miễn phí. Chờ vài giờ, hoặc dùng tên miền của bạn."
      bao "Máy chủ tự thử lại. Xem lý do: sudo docker logs --tail 30 clipcascade-caddy-1"
    fi
  fi
  bao
  bao "------------------------------------------------------------"
  bao "Địa chỉ dùng trong app và trình duyệt: https://$ten"
  if [ -f "$mk" ]; then
    if [ "$1" = 1 ]; then
      bao "Tên đăng nhập:     $(doc CC_ADMIN_USERNAME | grep . || echo admin)"
      bao "Mật khẩu đầu tiên: $(cat "$mk")"
      bao "Mật khẩu chỉ hiện một lần ở đây. Xem lại: sudo cat $mk"
      bao "Đăng nhập rồi đổi mật khẩu ngay. Đổi xong thì tệp này tự xóa."
    else
      bao "Bạn chưa đổi mật khẩu đầu tiên. Xem lại: sudo cat $mk"
    fi
  fi
  bao "Cấu hình:  $CAU_HINH"
  bao "Sao lưu:   sudo $GOC/sao-luu.sh"
  if [ "$kieu" = sau-proxy ]; then
    bao
    bao "Còn một bước: thêm đoạn này vào máy chủ web đang có."
    in_mau_proxy "$(ai_giu_cong 443) $(ai_giu_cong 80)" "$ten" "$(doc CLIPCASCADE_CONG)"
  fi
}

chay_lai() {
  can_da_cai
  SAU_PROXY=0
  [ "$(doc CLIPCASCADE_KIEU)" = sau-proxy ] && SAU_PROXY=1
  TEN=$(doc CLIPCASCADE_TEN_MIEN)
  NGHE=$(doc CLIPCASCADE_DIA_CHI_NGHE)
  NGHE=${NGHE:-0.0.0.0}
  kiem_tra_nghe
  ten_dung "$TEN" || dung "CLIPCASCADE_TEN_MIEN trong $CAU_HINH không đúng dạng tên miền."
  [ $SAU_PROXY -eq 1 ] || kiem_tra_cong
  bao "ClipCascade đã được cài ở $GOC. Lần chạy này sẽ:"
  bao " - giữ nguyên dữ liệu, tài khoản, cấu hình và phiên bản đang dùng"
  bao " - áp dụng cấu hình trong $CAU_HINH và bật lại nếu cần"
  if [ -f "$NGUON/$JAR_TRONG_GOI" ] && ! cmp -s "$NGUON/$JAR_TRONG_GOI" "$GOC/server.jar"; then
    bao "Gói này có bản máy chủ khác bản đang dùng. Muốn đổi bản, hãy chạy: sudo ./cap-nhat.sh"
  fi
  hoi "Làm tiếp?" || { bao "Đã dừng. Chưa có gì thay đổi."; exit 0; }
  khoa
  tao_thu_muc || dung "Không tạo được thư mục trong $GOC."
  tai_anh
  bat_len
  in_ket_qua 0
}

main() {
  lay_tuy_chon "$@"
  can_root
  if [ -f "$CAU_HINH" ] && [ -f "$GOC/server.jar" ]; then
    chay_lai
    exit 0
  fi
  [ "$NGUON" != "$GOC" ] || dung "Hãy chạy cai-dat.sh trong gói vừa tải, không phải trong $GOC."

  kiem_tra_goi
  kiem_tra_may
  if [ -f "$CAU_HINH" ]; then
    NGHE=$(doc CLIPCASCADE_DIA_CHI_NGHE)
    NGHE=${NGHE:-0.0.0.0}
    if [ "$(doc CLIPCASCADE_KIEU)" = sau-proxy ]; then
      SAU_PROXY=1
      CONG=$(doc CLIPCASCADE_CONG)
      [ -z "$(ss -H -ltn "sport = :$CONG")" ] || dung "Cổng $CONG ghi trong $CAU_HINH đang bận. Sửa CLIPCASCADE_CONG rồi chạy lại. Chưa có gì thay đổi trên máy."
    elif [ $SAU_PROXY -eq 1 ]; then
      dung "Cấu hình cũ ở $CAU_HINH không phải kiểu sau-proxy. Sửa CLIPCASCADE_KIEU=sau-proxy trong đó rồi chạy lại. Chưa có gì thay đổi trên máy."
    fi
  elif [ $SAU_PROXY -eq 1 ]; then
    chon_cong
  fi
  kiem_tra_nghe
  [ $SAU_PROXY -eq 1 ] || kiem_tra_cong

  local cu=0
  if [ -f "$CAU_HINH" ]; then
    cu=1 # đã gỡ bỏ nhưng giữ dữ liệu
    TEN=$(doc CLIPCASCADE_TEN_MIEN)
    bao "Thấy cấu hình và dữ liệu cũ ở $GOC. Bộ cài sẽ dùng lại cả hai."
  else
    chon_ten
    kiem_tra_dns
  fi

  bao
  bao "Bộ cài sắp làm những việc này:"
  command -v docker >/dev/null || bao " - cài Docker và Docker Compose từ kho của Ubuntu. Docker tự thêm quy tắc mạng cho container"
  bao " - tạo $GOC và đặt mọi thứ của ClipCascade trong đó"
  bao " - tải Java 21$([ $SAU_PROXY -eq 1 ] || echo ' và Caddy') từ Docker Hub, khoảng 400 MB"
  if [ $SAU_PROXY -eq 1 ]; then
    bao " - mở cổng $CONG chỉ cho chính máy này, không mở ra ngoài"
  else
    bao " - mở cổng 80 và 443, xin chứng chỉ HTTPS cho $TEN"
  fi
  bao " - tự bật lại khi máy khởi động lại, dùng tối đa khoảng 1,4 GB bộ nhớ"
  bao "Bộ cài không đụng tới website, container hay tệp nào khác trên máy."
  hoi "Làm tiếp?" || { bao "Đã dừng. Chưa có gì thay đổi."; exit 0; }

  khoa
  cai_docker
  buoc "Chép chương trình vào $GOC"
  tao_thu_muc || dung "Không tạo được thư mục trong $GOC."
  chep_chuong_trinh "$NGUON" "$GOC" || dung "Không chép được chương trình vào $GOC."
  [ $cu -eq 1 ] || ghi_cau_hinh || dung "Không ghi được $CAU_HINH."
  install -m 644 "$NGUON/$JAR_TRONG_GOI" "$GOC/server.jar" || dung "Không chép được tệp máy chủ."
  buoc "Tải Java và Caddy"
  tai_anh
  buoc "Bật máy chủ"
  bat_len
  in_ket_qua $((1 - cu))
}

main "$@"
