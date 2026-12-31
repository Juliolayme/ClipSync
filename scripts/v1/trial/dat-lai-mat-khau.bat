@echo off
chcp 65001 >nul
title ClipCascade - Dat lai mat khau
cd /d "%~dp0"
echo.
echo  Đặt lại mật khẩu của người quản trị khi bạn quên mật khẩu.
echo  Hãy đóng cửa sổ máy chủ trước. Mọi thiết bị sẽ phải đăng nhập lại.
echo.
if defined CLIPCASCADE_NO_PAUSE goto lam
set TRA_LOI=
set /p TRA_LOI= Gõ CO rồi bấm Enter để làm tiếp: 
if /i not "%TRA_LOI%"=="CO" (
  echo  Đã dừng. Chưa có gì thay đổi.
  pause
  exit /b 1
)
:lam
runtime\bin\java.exe -jar ClipCascade-Server-JRE_21.jar reset-admin-password
set KET_QUA=%errorlevel%
if not defined CLIPCASCADE_NO_PAUSE pause
exit /b %KET_QUA%
