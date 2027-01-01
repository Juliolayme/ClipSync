# shellcheck shell=bash
# Phần dùng chung của các lệnh. Không chạy trực tiếp tệp này.
# shellcheck disable=SC2034  # các tệp khác dùng những biến này

export LC_ALL=C.UTF-8
umask 022

GOC=/opt/clipcascade
CAU_HINH=$GOC/cau-hinh.env
DU_LIEU=$GOC/du-lieu
TEP_GIU=$GOC/tep-giu # tệp gửi cho máy đang tắt, đã mã hóa, không sao lưu
SAO_LUU=$GOC/sao-luu
BAN_TRUOC=$GOC/ban-truoc
HEN_GIO=/etc/cron.d/clipcascade-sao-luu
NGUOI_CHAY=10001 # số người dùng trong container, không có quyền gì trên máy
JAR_TRONG_GOI=ClipCascade-Server-JRE_21.jar
ANH=(eclipse-temurin:21-jre-noble caddy:2-alpine)
# Mọi tệp chương trình, trừ tệp jar. Cấu hình và dữ liệu không nằm ở đây.
TEP=(chung.sh kiem-tra.sh cai-dat.sh sao-luu.sh khoi-phuc.sh dat-lai-mat-khau.sh cap-nhat.sh go-bo.sh
  compose.yml compose.caddy.yml compose.sau-proxy.yml Caddyfile
  proxy-nginx.conf proxy-caddy.txt proxy-traefik.yml cau-hinh.mau
  HUONG_DAN_LIGHTSAIL.md LICENSE.txt GIAY_PHEP_THU_VIEN.txt PHIEN_BAN.txt)

bao() { printf '%s\n' "$*"; }
buoc() { printf '\n>> %s\n' "$*"; }
dung() { # dừng vì có lỗi
  printf '\nDỪNG LẠI: %s\n' "$*" >&2
  exit 1
}

can_root() {
  [ "$(id -u)" -eq 0 ] || dung "Hãy chạy bằng sudo, ví dụ: sudo $0"
}

can_da_cai() {
  [ -f "$CAU_HINH" ] && [ -f "$GOC/compose.yml" ] || dung "Chưa thấy ClipCascade ở $GOC. Hãy chạy cai-dat.sh trước."
}

# Hai lệnh cùng chạy có thể làm hỏng dữ liệu, ví dụ sao lưu ban đêm lúc đang cập nhật.
khoa() {
  [ "${CLIPCASCADE_DA_KHOA:-}" = 1 ] && return
  exec 9>/run/lock/clipcascade.lock
  flock -n 9 || dung "Một lệnh khác của ClipCascade đang chạy. Chờ vài phút rồi thử lại."
  export CLIPCASCADE_DA_KHOA=1
}

hoi() { # hỏi có hoặc không, không trả lời là không
  local tra_loi=""
  if [ "${DONG_Y:-0}" = 1 ]; then
    bao "$1 (có/không) có"
    return 0
  fi
  printf '%s (có/không) ' "$1"
  read -r tra_loi || true
  echo
  case "${tra_loi,,}" in
    có|co|c|y|yes) return 0 ;;
    *) return 1 ;;
  esac
}

doc() { # đọc một mục trong tệp cấu hình
  sed -n "s/^$1=//p" "$CAU_HINH" | tail -1 | tr -d '\r'
}

tao_thu_muc() {
  mkdir -p "$GOC" "$DU_LIEU" "$TEP_GIU" "$SAO_LUU" "$GOC/caddy/data" "$GOC/caddy/config" \
    && chown "$NGUOI_CHAY:$NGUOI_CHAY" "$DU_LIEU" "$TEP_GIU" \
    && chmod 700 "$DU_LIEU" "$TEP_GIU" "$SAO_LUU" "$GOC/caddy"
}

dc() { # docker compose với đúng các tệp của kiểu cài đang dùng
  local them=compose.caddy.yml
  [ "$(doc CLIPCASCADE_KIEU)" = sau-proxy ] && them=compose.sau-proxy.yml
  # 9>&-: tiến trình con không giữ khóa.
  docker compose --project-directory "$GOC" --env-file "$CAU_HINH" \
    -f "$GOC/compose.yml" -f "$GOC/$them" "$@" 9>&-
}

lenh_cuu_ho() { # chạy một lệnh của tệp jar trên dữ liệu đang có, lúc máy chủ đã dừng. Không mở cổng nào.
  dc run --rm --no-deps -T clipcascade timeout 120 java -jar /app/server.jar "$1" </dev/null
}

dang_chay() {
  [ -n "$(dc ps -q --status running clipcascade 2>/dev/null)" ]
}

cho_khoe() { # chờ máy chủ trả lời, tối đa 4 phút. Khởi động lại liên tục là hỏng.
  local id trang_thai het
  het=$((SECONDS + 240))
  while [ $SECONDS -lt $het ]; do
    id=$(dc ps -aq clipcascade 2>/dev/null)
    if [ -n "$id" ]; then
      trang_thai=$(docker inspect -f '{{.State.Status}}/{{.State.Health.Status}}/{{.RestartCount}}' "$id" 2>/dev/null)
      case "$trang_thai" in
        running/healthy/*) return 0 ;;
        exited/*|dead/*) return 1 ;;
      esac
      [ "${trang_thai##*/}" -ge 2 ] 2>/dev/null && return 1
    fi
    sleep 2
  done
  return 1
}

cho_https() { # chờ có chứng chỉ và trả lời qua đúng con đường mà các app dùng
  local ten giay=${1:-150} het nghe them=()
  ten=$(doc CLIPCASCADE_TEN_MIEN)
  nghe=$(doc CLIPCASCADE_DIA_CHI_NGHE)
  [ -n "$nghe" ] && [ "$nghe" != 0.0.0.0 ] || nghe=127.0.0.1
  het=$((SECONDS + giay))
  if [ "$(doc CLIPCASCADE_KIEU)" = sau-proxy ]; then
    curl -fsS -m 10 -o /dev/null "http://127.0.0.1:$(doc CLIPCASCADE_CONG)/health" 2>/dev/null
    return
  fi
  [ -n "$(doc CLIPCASCADE_TLS)" ] && them=(--cacert "$GOC/caddy/data/caddy/pki/authorities/local/root.crt")
  while [ $SECONDS -lt $het ]; do
    curl -fsS -m 10 --noproxy '*' --resolve "$ten:443:$nghe" "${them[@]}" -o /dev/null "https://$ten/health" 2>/dev/null && return 0
    sleep 3
  done
  return 1
}

dia_chi_cong_khai() {
  local the ip=""
  the=$(curl -s -m 2 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token 2>/dev/null || true)
  if [[ "$the" =~ ^[A-Za-z0-9_=-]{20,}$ ]]; then
    ip=$(curl -s -m 2 -H "X-aws-ec2-metadata-token: $the" http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || true)
  fi
  [[ "$ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || ip=$(curl -4 -s -m 8 https://checkip.amazonaws.com 2>/dev/null | tr -d '[:space:]')
  [[ "$ip" =~ ^[0-9]+(\.[0-9]+){3}$ ]] && printf '%s' "$ip"
  return 0
}

jar_dung() { # tệp jar có đọc được và có đúng là máy chủ ClipCascade không
  python3 -I - "$1" <<'PY'
import sys, zipfile
try:
    with zipfile.ZipFile(sys.argv[1]) as z:
        z.getinfo("BOOT-INF/classes/com/acme/clipcascade/ClipCascadeApplication.class")
        sys.exit(1 if z.testzip() else 0)
except Exception:
    sys.exit(1)
PY
}

chep_chuong_trinh() { # chep_chuong_trinh <từ thư mục> <tới thư mục>. Tệp mới thay tên tệp cũ, lệnh đang chạy không bị đổi giữa chừng.
  local t quyen
  mkdir -p "$2"
  for t in "${TEP[@]}" server.jar; do
    [ -f "$1/$t" ] || continue
    quyen=644
    [[ "$t" = *.sh ]] && quyen=755
    install -m $quyen "$1/$t" "$2/.$t.moi" && mv -f "$2/.$t.moi" "$2/$t" || return 1
  done
}
