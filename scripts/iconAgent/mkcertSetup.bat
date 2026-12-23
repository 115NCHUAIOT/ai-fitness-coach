@echo off
REM 產生內網 HTTPS 憑證（與 CyborAssistant 共用同一組憑證與 CA：D:\dev\CyborAssistant\certs）
REM 需要 D:\dev\CyborAssistant\script\mkcert.exe：到
REM   https://github.com/FiloSottile/mkcert/releases
REM 下載 mkcert-vX.Y.Z-windows-amd64.exe，改名 mkcert.exe 放到該目錄。
cd /d D:\
set CAROOT=D:\dev\CyborAssistant\certs\ca
D:\dev\CyborAssistant\script\mkcert.exe -install
D:\dev\CyborAssistant\script\mkcert.exe 192.168.1.111 localhost 127.0.0.1
echo CERT_DONE
