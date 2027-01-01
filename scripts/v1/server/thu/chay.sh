#!/usr/bin/env bash
# The whole life of the kit on a throwaway Ubuntu machine: thu/chay.sh <caddy|proxy> <kit.tar.gz> <newer jar>
# Changes the machine it runs on. Only for GitHub's runners.
set -uo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "Only on GitHub Actions."; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
scenario=$1 archive=$(readlink -f "$2") newer=$(readlink -f "$3")
export THU_WORK=$RUNNER_TEMP/thu
export LC_ALL=C.UTF-8
mkdir -p "$THU_WORK"
APP=/opt/clipcascade
NAME=clip.test
URL=https://$NAME
CA=$THU_WORK/ca.crt
ip=$(hostname -I | awk '{print $1}')

title() { printf '\n\n########## %s\n' "$*"; }
fail() { echo "FAIL: $*"; exit 1; }
pass() { echo "PASS: $*"; }
expect() { # expect <text> <file>
  grep -qF -- "$1" "$2" || { cat "$2"; fail "the output does not say: $1"; }
}
client() { python3 "$here/khach.py" "$@" --url "$URL" --ca "$CA" || exit 1; }
kit() { (cd "$THU_WORK/clipcascade-may-chu" && sudo "$@"); }
state() { # everything the scripts could change outside their own folder, and that folder
  sudo ls -laR $APP 2>/dev/null
  sudo ls /etc/cron.d
  dpkg -l | sha256sum
  if command -v docker >/dev/null; then
    sudo docker ps -a --format '{{.ID}} {{.Names}}'
    sudo docker network ls --format '{{.Name}}' | sort
    sudo docker images -q | sort
  fi
}
outside() { # the same without the folder, for before and after
  sudo ls /etc/cron.d
  sudo docker ps -a --format '{{.Names}}' | sort
  sudo docker network ls --format '{{.Name}}' | sort
  sudo docker images --format '{{.Repository}}:{{.Tag}}' | sort
}
unchanged() { # unchanged <what>: compares with $THU_WORK/before
  state > "$THU_WORK/after"
  diff "$THU_WORK/before" "$THU_WORK/after" || fail "$1 changed something"
  pass "$1 changed nothing"
}
first_password() { sudo cat $APP/du-lieu/initial_admin_password.txt; }
trust() { sudo cat $APP/caddy/data/caddy/pki/authorities/local/root.crt > "$CA"; }

# Some runners come with a program of GitHub's own on 127.0.0.2:443. It is not ours to stop, so there the
# kit takes 80 and 443 on the machine's own address only. Everywhere else it takes them as an owner would.
listen=() address=0.0.0.0 verdict="KẾT LUẬN: CÀI ĐƯỢC NGAY"
if [ "${THU_BUSY:-}" = 1 ]; then # the same situation, made on purpose, so that every run tries it
  sudo python3 -m http.server 80 --bind 127.0.0.3 > /dev/null 2>&1 &
  sleep 1
fi
busy=$(sudo ss -H -ltnp | grep -E ':(80|443) ')
if [ -n "$busy" ]; then
  echo "INFO: already in use on this runner: $busy"
  listen=(--dia-chi-nghe "$ip") address=$ip verdict="PHẢI ĐI CHUNG VỚI MÁY CHỦ WEB ĐANG CÓ"
fi

echo "$ip $NAME" | sudo tee -a /etc/hosts
tar -C "$THU_WORK" -xzf "$archive"
if command -v shellcheck >/dev/null; then
  # Left out: "A && B || C", used on purpose where C handles either failing (SC2015), files that this
  # user writes from a sudo command (SC2024), and an optional argument (SC2119).
  shellcheck -x -e SC2015,SC2024,SC2119 -P "$here/.." "$here"/../*.sh "$here"/*.sh || fail "shellcheck"
  pass "shellcheck"
fi

run_caddy() {
  title "Look only"
  state > "$THU_WORK/before"
  kit ./kiem-tra.sh | tee "$THU_WORK/out"
  expect "$verdict" "$THU_WORK/out"
  "$THU_WORK/clipcascade-may-chu/kiem-tra.sh" > "$THU_WORK/out" || fail "kiem-tra.sh without sudo"
  unchanged "kiem-tra.sh"

  title "Saying no, and wrong input"
  printf '\nkhông\n' | kit ./cai-dat.sh "${listen[@]}" --bo-qua-dns | tee "$THU_WORK/out"
  grep -qE '[0-9]+-[0-9]+-[0-9]+-[0-9]+\.sslip\.io' "$THU_WORK/out" || fail "no free name was offered"
  expect "Đã dừng. Chưa có gì thay đổi." "$THU_WORK/out"
  if [ -n "$busy" ]; then
    kit ./cai-dat.sh --dong-y --bo-qua-dns --ten-mien $NAME > "$THU_WORK/out" 2>&1 && fail "installed over a taken port"
    kit ./cai-dat.sh --dong-y --dia-chi-nghe 192.0.2.1 --ten-mien $NAME > "$THU_WORK/out" 2>&1 && fail "took an address that is not this machine's"
    expect "không phải địa chỉ của máy này" "$THU_WORK/out"
  fi
  kit ./cai-dat.sh --dong-y "${listen[@]}" --ten-mien example.com > "$THU_WORK/out" 2>&1 && fail "installed for a name that points elsewhere"
  expect "chưa trỏ về máy này" "$THU_WORK/out"
  kit ./cai-dat.sh --dong-y "${listen[@]}" --ten-mien 'a b;c' > "$THU_WORK/out" 2>&1 && fail "took a name that is none"
  unchanged "every stopped installation"

  title "Install"
  command -v docker >/dev/null && { sudo docker image rm -f caddy:2-alpine eclipse-temurin:21-jre-noble >/dev/null 2>&1; }
  # An answer typed as in the guide, a pasted address with https:// included.
  printf 'https://%s/\ncó\n' "$NAME" | kit ./cai-dat.sh "${listen[@]}" --chung-chi-noi-bo > "$THU_WORK/out" 2>&1 || { cat "$THU_WORK/out"; fail "cai-dat.sh"; }
  password=$(first_password)
  expect "$password" "$THU_WORK/out"
  sed "s/^Mật khẩu đầu tiên: .*/Mật khẩu đầu tiên: (có)/" "$THU_WORK/out"
  trust
  sudo docker run -d --restart unless-stopped --name hang-xom caddy:2-alpine sleep infinity >/dev/null
  [ "$(sudo stat -c '%a %U' $APP/cau-hinh.env)" = "600 root" ] || fail "the settings file is readable by others"
  [ "$(sudo stat -c '%a' $APP/du-lieu)" = 700 ] || fail "the database folder is open"
  [ "$(sudo stat -c '%a' $APP/tep-giu)" = 700 ] || fail "the folder of the held files is open"
  open=$(sudo ss -H -ltn | awk '{print $4}' | grep -E ':(80|443|8080)$' | grep -v '^127.0.0.[23]:' | sort | tr '\n' ' ')
  [ "$open" = "$address:443 $address:80 " ] || fail "open ports: $open"
  pass "only 80 and 443 are open, 8080 is not"
  sudo docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'

  title "Use over HTTPS"
  [ "$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' "http://$NAME/login")" = "308 $URL/login" ] || fail "http does not lead to https"
  pass "http leads to https"
  client first_look --password="$password"
  client sockets --hold 60
  client add_user --user lan --password="mat khau cua lan"
  inner=$(sudo docker inspect -f '{{(index .NetworkSettings.Networks "clipcascade").IPAddress}}' clipcascade-clipcascade-1)
  client forge --user lan --expect "$ip"
  client control --user lan --inner "http://$inner:8080"

  title "Restarts by itself"
  sudo systemctl restart docker
  curl -s --cacert "$CA" --retry 60 --retry-delay 2 --retry-all-errors -o /dev/null -f "$URL/health" || fail "not back after Docker restarted"
  client alive

  title "Second run"
  db=$(sudo stat -c %i $APP/du-lieu/clipcascade.mv.db)
  sudo sed -i 's/^CC_MAX_MESSAGE_SIZE_IN_MiB=.*/CC_MAX_MESSAGE_SIZE_IN_MiB=7/' $APP/cau-hinh.env
  kit ./cai-dat.sh --dong-y > "$THU_WORK/out" 2>&1 || { cat "$THU_WORK/out"; fail "second run"; }
  grep -qF "$password" "$THU_WORK/out" && fail "the password is shown a second time"
  [ "$db" = "$(sudo stat -c %i $APP/du-lieu/clipcascade.mv.db)" ] || fail "the database was replaced"
  client alive
  client max_size --mib 7
  sudo sed -i 's/^CC_MAX_MESSAGE_SIZE_IN_MiB=.*/CC_MAX_MESSAGE_SIZE_IN_MiB=10/' $APP/cau-hinh.env
  sudo $APP/cai-dat.sh --dong-y > "$THU_WORK/out" 2>&1 || { cat "$THU_WORK/out"; fail "run from $APP"; }
  client max_size --mib 10

  title "Backup and restore"
  sudo $APP/sao-luu.sh || fail "sao-luu.sh"
  saved=$(sudo find $APP/sao-luu -name 'clipcascade-*.tar.gz')
  [ "$(sudo stat -c %a "$saved")" = 600 ] || { sudo ls -la $APP $APP/sao-luu; getfacl -p /opt; fail "others can read the backup"; }
  sudo tar -tzf "$saved" | grep -v -e '^du-lieu/' -e '^cau-hinh[.]env$' && fail "there is something else in the backup"
  client add_user --user sau --password="them sau khi sao luu"
  sudo $APP/khoi-phuc.sh --dong-y "$saved" || fail "khoi-phuc.sh"
  client can --user lan --password="mat khau cua lan"
  client can --user sau --password="them sau khi sao luu" --refused
  client gone
  client again --password="$password"
  sudo $APP/khoi-phuc.sh --dong-y "$saved" > "$THU_WORK/out" 2>&1 &
  restoring=$!
  for _ in $(seq 600); do grep -qF "Thay dữ liệu" "$THU_WORK/out" && break; sleep 0.1; done
  sudo pkill -HUP -f "^(/usr/bin/)?bash $APP/khoi-phuc[.]sh" || fail "khoi-phuc.sh was over too soon"
  wait $restoring || { cat "$THU_WORK/out"; fail "khoi-phuc.sh stopped half way when its window was closed"; }
  expect "Đã khôi phục xong" "$THU_WORK/out"
  client gone
  client again --password="$password"
  head -c 200000 /dev/urandom > "$THU_WORK/hong.mv.db"
  sudo $APP/khoi-phuc.sh --dong-y "$THU_WORK/hong.mv.db" > "$THU_WORK/out" 2>&1 && fail "a broken database was accepted"
  expect "Máy chủ đang chạy với dữ liệu như trước" "$THU_WORK/out"
  client can --user lan --password="mat khau cua lan"
  for day in 1 2 3 4 5 6 7 8 9; do sudo touch "$APP/sao-luu/clipcascade-2020010$day-000000.tar.gz"; done
  sudo $APP/sao-luu.sh --moi-dem || fail "--moi-dem"
  line=$(grep -v '^#' /etc/cron.d/clipcascade-sao-luu | cut -d' ' -f7-)
  sudo bash -c "$line" || fail "the nightly command"
  sudo cat $APP/sao-luu/lan-cuoi.txt
  count=$(sudo find $APP/sao-luu -name 'clipcascade-*.tar.gz' | wc -l)
  [ "$count" = 7 ] || fail "$count backups are kept"
  sudo test -f "$saved" || fail "a new backup went before the old ones"
  pass "seven backups are kept, the newest ones"
  # Docker refuses the first two starts: the server must still come back after the copy.
  mkdir -p "$THU_WORK/shim" && echo 0 > "$THU_WORK/shim/tries"
  cat > "$THU_WORK/shim/docker" <<H
#!/usr/bin/env bash
if [[ " \$* " == *" start clipcascade "* ]]; then
  n=\$(cat "$THU_WORK/shim/tries"); echo \$((n + 1)) > "$THU_WORK/shim/tries"
  if [ "\$n" -lt 2 ]; then echo "port is already allocated" >&2; exit 1; fi
fi
exec "$(command -v docker)" "\$@"
H
  chmod +x "$THU_WORK/shim/docker"
  sudo env PATH="$THU_WORK/shim:$PATH" CHO_BAT_LAI=1 $APP/sao-luu.sh > "$THU_WORK/out" 2>&1 || { cat "$THU_WORK/out"; fail "a refused start stopped the backup"; }
  expect "Chưa bật lại được máy chủ (lần 2)" "$THU_WORK/out"
  expect "Máy chủ đã chạy lại" "$THU_WORK/out"
  client can --user lan --password="mat khau cua lan"

  title "Move from the server at home"
  mkdir "$THU_WORK/nha"
  (cd "$THU_WORK/nha" && CC_PORT=18090 CC_ADMIN_INITIAL_PASSWORD="mat khau o nha" exec java -jar ../clipcascade-may-chu/ClipCascade-Server-JRE_21.jar > ../nha.log 2>&1) &
  home=$!
  curl -s --retry 60 --retry-delay 1 --retry-all-errors -o /dev/null -f http://localhost:18090/health || fail "the server at home"
  rescue() { (cd "$THU_WORK/$1" && java -jar "$THU_WORK/clipcascade-may-chu/ClipCascade-Server-JRE_21.jar" reset-admin-password) > "$THU_WORK/out" 2>&1; }
  rescue nha && fail "the password was reset while the server was running"
  expect "Máy chủ đang chạy" "$THU_WORK/out"
  kill $home; wait $home
  mkdir "$THU_WORK/trong"
  rescue trong && fail "the password was reset in a folder without a server"
  expect "Không thấy cơ sở dữ liệu" "$THU_WORK/out"
  [ -e "$THU_WORK/trong/database" ] && fail "a database was made in the wrong folder"
  pass "no reset while the server is running, nor in the wrong folder"
  sudo $APP/sao-luu.sh > /dev/null || fail "backup before the move"
  before_move=$(sudo find $APP/sao-luu -name 'clipcascade-*.tar.gz' | sort | tail -1)
  sudo $APP/khoi-phuc.sh --dong-y "$THU_WORK/nha/database/clipcascade.mv.db" || fail "the database from home"
  client can --user admin --password="mat khau o nha"
  client can --user lan --password="mat khau cua lan" --refused
  sudo $APP/khoi-phuc.sh --dong-y "$before_move" > /dev/null || fail "back again"

  title "A forgotten password"
  client again --password="$password"
  printf 'không\n' | sudo $APP/dat-lai-mat-khau.sh > "$THU_WORK/out" || fail "dat-lai-mat-khau.sh and no"
  expect "Đã dừng. Chưa có gì thay đổi." "$THU_WORK/out"
  client alive
  printf 'có\n' | sudo $APP/dat-lai-mat-khau.sh > "$THU_WORK/out" 2>&1 || { cat "$THU_WORK/out"; fail "dat-lai-mat-khau.sh"; }
  forgotten=$password
  password=$(sed -n 's/^ *Mật khẩu mới: *\([a-z0-9]\{16\}\)$/\1/p' "$THU_WORK/out")
  [ -n "$password" ] || { sed 's/[a-z0-9]\{16\}/(…)/' "$THU_WORK/out"; fail "no new password is shown"; }
  sudo docker logs clipcascade-clipcascade-1 2>&1 | grep -qF "$password" && fail "the new password is in the log"
  client gone
  client can --user admin --password="$forgotten" --refused
  client can --user lan --password="mat khau cua lan"
  client again --password="$password"

  title "Updates"
  old=$(sudo sha256sum $APP/server.jar | cut -d' ' -f1)
  cp -r "$THU_WORK/clipcascade-may-chu" "$THU_WORK/hong"
  echo >> "$THU_WORK/hong/Caddyfile"
  (cd "$THU_WORK/hong" && sudo ./cap-nhat.sh --dong-y) > "$THU_WORK/out" 2>&1 && fail "took a damaged kit"
  expect "Chưa có gì thay đổi" "$THU_WORK/out"
  # A whole jar that cannot start: the database driver is missing.
  python3 - "$newer" "$THU_WORK/khong-chay.jar" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as old, zipfile.ZipFile(sys.argv[2], "w") as new:
    for item in old.infolist():
        if "/lib/h2-" not in item.filename:
            new.writestr(item, old.read(item))
PY
  sudo $APP/cap-nhat.sh --dong-y "$THU_WORK/khong-chay.jar" > "$THU_WORK/out" 2>&1 && fail "a server that cannot start counts as updated"
  expect "đã quay lại bản cũ" "$THU_WORK/out"
  grep -E '^(>>|DỪNG|Đã|Máy chủ)' "$THU_WORK/out"
  [ "$old" = "$(sudo sha256sum $APP/server.jar | cut -d' ' -f1)" ] || fail "the old version did not come back"
  client alive
  client can --user lan --password="mat khau cua lan"
  # A complete newer kit, used as the guide says. The folder of the held files is as Docker would make it.
  sudo chown root:root $APP/tep-giu
  "$here/../dong-goi.sh" "$newer" "$THU_WORK/moi" && tar -C "$THU_WORK/moi" -xzf "$THU_WORK/moi/clipcascade-may-chu.tar.gz"
  (cd "$THU_WORK/moi/clipcascade-may-chu" && printf 'có\n' | sudo ./cap-nhat.sh) || fail "cap-nhat.sh"
  client version --version 9.9.9
  client alive
  client keeps
  client can --user lan --password="mat khau cua lan"

  title "Remove, keep the data, install again"
  printf 'có\nkhông\n' | sudo $APP/go-bo.sh || fail "go-bo.sh"
  sudo docker ps --format '{{.Names}}' | grep -q clipcascade && fail "a container is left"
  sudo docker ps --format '{{.Names}}' | grep -q hang-xom || fail "somebody else's container is gone"
  [ -e /etc/cron.d/clipcascade-sao-luu ] && fail "the nightly backup is left"
  sudo test -f $APP/du-lieu/clipcascade.mv.db || fail "the data is gone"
  (cd "$THU_WORK/moi/clipcascade-may-chu" && sudo ./cai-dat.sh --dong-y) > "$THU_WORK/out" 2>&1 || { cat "$THU_WORK/out"; fail "install again"; }
  trust
  client alive
  client can --user lan --password="mat khau cua lan"

  title "Remove everything"
  printf 'có\ncó\nxoa\n' | sudo $APP/go-bo.sh > "$THU_WORK/out" || fail "go-bo.sh with the wrong words"
  sudo test -f $APP/du-lieu/clipcascade.mv.db || fail "deleted without the right words"
  (cd "$THU_WORK/moi/clipcascade-may-chu" && sudo ./cai-dat.sh --dong-y) > "$THU_WORK/out" 2>&1 || { cat "$THU_WORK/out"; fail "install a third time"; }
  sudo docker rm -f hang-xom > /dev/null
  printf 'có\ncó\nXOA DU LIEU\n' | sudo $APP/go-bo.sh || fail "go-bo.sh"
  [ -e $APP ] && { sudo ls -la $APP; fail "$APP is left"; }
  outside
  sudo docker ps -a --format '{{.Names}}' | grep -q . && fail "a container is left"
  sudo docker network ls --format '{{.Name}}' | grep -q clipcascade && fail "a network is left"
  sudo docker images --format '{{.Repository}}' | grep -qE 'temurin|caddy' && fail "an image is left"
  pass "nothing of the kit is left"
}

run_proxy() {
  title "Ports taken by nginx"
  sudo apt-get update -q > /dev/null && sudo apt-get install -y -q nginx > /dev/null
  openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$NAME" -addext "subjectAltName=DNS:$NAME" \
    -keyout "$THU_WORK/key.pem" -out "$CA" 2>/dev/null
  printf 'server { listen %s:443 ssl default_server; server_name _; ssl_certificate %s; ssl_certificate_key %s; return 200 "khac"; }\n' "$ip" "$CA" "$THU_WORK/key.pem" \
    | sudo tee /etc/nginx/conf.d/trang-khac.conf > /dev/null
  sudo systemctl restart nginx || fail "nginx"
  state > "$THU_WORK/before"
  kit ./kiem-tra.sh | tee "$THU_WORK/out"
  expect "PHẢI ĐI CHUNG VỚI MÁY CHỦ WEB ĐANG CÓ" "$THU_WORK/out"
  kit ./cai-dat.sh --dong-y --ten-mien $NAME > "$THU_WORK/out" 2>&1
  [ $? = 3 ] || { cat "$THU_WORK/out"; fail "did not stop at a taken port"; }
  cat "$THU_WORK/out"
  expect "Thêm vào nginx" "$THU_WORK/out"
  unchanged "the installation that found taken ports"

  title "Behind nginx"
  # Something else on 8080 too: another port is chosen.
  python3 -m http.server 8080 --bind 127.0.0.1 > /dev/null 2>&1 &
  sleep 1
  kit ./cai-dat.sh --sau-proxy --dong-y --ten-mien $NAME > "$THU_WORK/out" 2>&1 || { cat "$THU_WORK/out"; fail "cai-dat.sh --sau-proxy"; }
  password=$(first_password)
  [ "$(sudo ss -H -ltn | awk '{print $4}' | grep ':18080$')" = 127.0.0.1:18080 ] || fail "the inner port is open to others"
  pass "the server listens on this machine only"
  sed -n '/^===== Thêm vào nginx/,$p' "$THU_WORK/out" | tail -n +2 > "$THU_WORK/nginx.conf"
  # What certbot would add.
  sed -i "s#listen 80;#listen $ip:443 ssl; ssl_certificate $CA; ssl_certificate_key $THU_WORK/key.pem;#" "$THU_WORK/nginx.conf"
  cat "$THU_WORK/nginx.conf"
  sudo cp "$THU_WORK/nginx.conf" /etc/nginx/conf.d/clipcascade.conf
  sudo nginx -t && sudo systemctl reload nginx || fail "nginx does not take the printed lines"
  sleep 1
  client first_look --password="$password"
  client sockets
  client add_user --user lan --password="mat khau cua lan"
  client forge --user lan --expect "$ip"
  sudo $APP/sao-luu.sh || fail "backup behind a proxy"
  sudo $APP/cap-nhat.sh --dong-y "$newer" || fail "update behind a proxy"
  client version --version 9.9.9
  sudo systemctl stop nginx

  title "Behind another Caddy"
  sed -e "s/__TEN_MIEN__/$NAME/g" -e 's/127.0.0.1:__CONG__/clipcascade:8080/' -e "s#^$NAME {#$NAME {\n\ttls /ca.crt /key.pem#" \
    "$THU_WORK/clipcascade-may-chu/proxy-caddy.txt" > "$THU_WORK/Caddyfile"
  chmod 644 "$THU_WORK/key.pem"
  sudo docker run -d --name caddy-khac -p "$ip:443:443" -v "$THU_WORK/Caddyfile:/etc/caddy/Caddyfile:ro" -v "$CA:/ca.crt:ro" -v "$THU_WORK/key.pem:/key.pem:ro" caddy:2-alpine > /dev/null
  sudo docker network connect clipcascade caddy-khac || fail "joining the network"
  curl -s --cacert "$CA" --retry 20 --retry-delay 1 --retry-all-errors -o /dev/null -f "$URL/health" || { sudo docker logs caddy-khac; fail "Caddy does not take the printed lines"; }
  client alive
  client sockets
  client forge --user lan
  sudo docker rm -f caddy-khac > /dev/null

  title "Behind Traefik"
  mkdir "$THU_WORK/traefik"
  sed -e "s/__TEN_MIEN__/$NAME/g" -e 's/certResolver: letsencrypt/options: default/' "$THU_WORK/clipcascade-may-chu/proxy-traefik.yml" > "$THU_WORK/traefik/clipcascade.yml"
  printf 'tls:\n  certificates:\n    - certFile: /ca.crt\n      keyFile: /key.pem\n' > "$THU_WORK/traefik/cert.yml"
  sudo docker run -d --name traefik-khac -p "$ip:443:443" -v "$THU_WORK/traefik:/dynamic:ro" -v "$CA:/ca.crt:ro" -v "$THU_WORK/key.pem:/key.pem:ro" \
    traefik:v3.6 --entrypoints.websecure.address=:443 --providers.file.directory=/dynamic > /dev/null
  sudo docker network connect clipcascade traefik-khac
  curl -s --cacert "$CA" --retry 20 --retry-delay 1 --retry-all-errors -o /dev/null -f "$URL/health" || { sudo docker logs traefik-khac; fail "Traefik does not take the lines"; }
  client alive
  client sockets
  client forge --user lan
  sudo docker rm -f traefik-khac > /dev/null

  title "Remove"
  printf 'có\ncó\nXOA DU LIEU\n' | sudo $APP/go-bo.sh || fail "go-bo.sh"
  [ -e $APP ] && fail "$APP is left"
  sudo test -f /etc/nginx/conf.d/trang-khac.conf || fail "somebody else's site is gone"
  pass "removed"
}

"run_$scenario"
title "ALL PASSED ($scenario)"
