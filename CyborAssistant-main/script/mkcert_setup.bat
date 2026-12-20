@echo off
REM 產生內網 HTTPS 憑證（葉憑證 + CA 都寫到 D:\dev\CyborAssistant\certs）
REM 需要 script\mkcert.exe：到 https://github.com/FiloSottile/mkcert/releases
REM 下載 mkcert-vX.Y.Z-windows-amd64.exe，改名 mkcert.exe 放到自己旁邊。
cd /d "%~dp0"
set CAROOT=D:\dev\CyborAssistant\certs\ca
"%~dp0mkcert.exe" -install
"%~dp0mkcert.exe" 192.168.1.111 localhost 127.0.0.1
echo CERT_DONE
