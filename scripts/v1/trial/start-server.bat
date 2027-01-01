@echo off
chcp 65001 >nul
title ClipCascade - May chu
cd /d "%~dp0"
rem Anh chup man hinh va anh dien thoai thuong lon hon 1 MiB, muc mac dinh cua may chu.
if not defined CC_MAX_MESSAGE_SIZE_IN_MiB set CC_MAX_MESSAGE_SIZE_IN_MiB=20
rem Bat muc Chia se: ghep hai may bang ma.
if not defined CC_SHARE_ENABLED set CC_SHARE_ENABLED=true
rem Link tai tep va link nhan tep, cho nguoi khong co tai khoan.
if not defined CC_LINKS_ENABLED set CC_LINKS_ENABLED=true
rem May chu o nha khong tinh tien truyen nen khong dat muc moi ngay.
if not defined CC_FILE_RELAY_DAILY_MiB set CC_FILE_RELAY_DAILY_MiB=-1
rem App trong cung mang Wi-Fi tu tim thay may chu nay. Mo may chu ra Internet thi dat thanh false.
if not defined CC_DISCOVERY_ENABLED set CC_DISCOVERY_ENABLED=true
if not defined CC_PORT set CC_PORT=8080
echo.
echo  Máy chủ ClipCascade đang khởi động. Giữ cửa sổ này mở trong lúc dùng.
echo.
echo  Trên máy này, mở:            http://localhost:%CC_PORT%
echo  Trên điện thoại, dùng một trong các địa chỉ sau:
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do for /f "tokens=* delims= " %%b in ("%%a") do echo                               http://%%b:%CC_PORT%
echo.
echo  Mật khẩu đầu tiên của "admin" nằm trong tệp database\initial_admin_password.txt
echo.
runtime\bin\java.exe -jar ClipCascade-Server-JRE_21.jar
if errorlevel 1 (
  echo.
  echo  Máy chủ đã dừng vì có lỗi. Chụp lại cửa sổ này để gửi khi cần hỗ trợ.
  if not defined CLIPCASCADE_NO_PAUSE pause
)
