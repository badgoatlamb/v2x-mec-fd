#!/usr/bin/env bash
# install_sender_ctl.sh：安裝 #23 網頁控制 sender（VM2 sender-ctl.service ＋ VM1 mec-dash 權杖 drop-in）
#
# 在 aelab3 上執行：bash ~/badgoat/car_race/tools/install_sender_ctl.sh
#   1. 同步 ue/sender_ctl.py 到 VM2（只這個檔，不動 sumo_ue_sender.py）
#   2. 權杖：VM2 已有 /etc/v2x/sender_ctl.env 就沿用，沒有就用 secrets.token_hex(16) 產生；
#      寫到 VM2 與 VM1 的 /etc/v2x/sender_ctl.env（600，owner v2x）。權杖只經 ssh stdin 傳，
#      不落在 aelab3、不進 git、不印出來
#   3. VM2：sender-ctl.service（只聽 192.168.113.132:5020、KillMode=process、Restart=on-failure、enable --now）
#   4. VM1：mec-dash drop-in（EnvironmentFile=/etc/v2x/sender_ctl.env）；這步「不」重啟 mec-dash
#      （部署新的 server.py 時再一起重啟，見完成報告）
#   --uninstall-vm2：停止並移除 VM2 的 sender-ctl.service（權杖檔保留）
#
# 不重啟 UERANSIM、不碰 free5GC。動 VM2 前先建快照（見 docs/注意事項.md 第 6 節）。
set -euo pipefail
VM1="v2x@192.168.113.131"
VM2="v2x@192.168.113.132"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # 專案根目錄（tools/ 的上一層）
SSH="ssh -o BatchMode=yes"

if [[ "${1:-}" == "--uninstall-vm2" ]]; then
  $SSH "$VM2" 'sudo systemctl disable --now sender-ctl; sudo rm -f /etc/systemd/system/sender-ctl.service; sudo systemctl daemon-reload'
  echo "已移除 VM2 sender-ctl.service"; exit 0
fi

echo "== 1. 同步 ue/sender_ctl.py 到 VM2"
rsync -a --itemize-changes "$SRC/ue/sender_ctl.py" "$VM2:v2x-mec-fd/ue/"

echo "== 2. 權杖（/etc/v2x/sender_ctl.env）"
TOKEN_LINE="$($SSH "$VM2" 'sudo cat /etc/v2x/sender_ctl.env 2>/dev/null | grep "^SENDER_CTL_TOKEN=" || true')"
if [[ -z "$TOKEN_LINE" ]]; then
  TOKEN_LINE="SENDER_CTL_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(16))')"
  echo "  產生新權杖"
else
  echo "  沿用 VM2 既有權杖"
fi
for H in "$VM2" "$VM1"; do
  printf '%s\n' "$TOKEN_LINE" | $SSH "$H" 'sudo install -d -m 755 /etc/v2x &&
    sudo install -m 600 -o v2x -g v2x /dev/stdin /etc/v2x/sender_ctl.env &&
    echo "  $(hostname)：$(sudo stat -c "%a %U %n" /etc/v2x/sender_ctl.env)"'
done
unset TOKEN_LINE

echo "== 3. VM2 sender-ctl.service"
$SSH "$VM2" 'sudo tee /etc/systemd/system/sender-ctl.service >/dev/null <<EOF
[Unit]
Description=V2X sender control (#23, web buttons start/stop sumo_ue_sender; 192.168.113.132:5020)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=v2x
WorkingDirectory=/home/v2x/v2x-mec-fd
EnvironmentFile=/etc/v2x/sender_ctl.env
# 跟登入 shell（/etc/profile.d/sumo.sh）一樣，sender 才找得到 SUMO
Environment=SUMO_HOME=/home/v2x/v2x-mec-fd/.venv/lib/python3.10/site-packages/sumo
Environment=PATH=/home/v2x/v2x-mec-fd/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=/home/v2x/v2x-mec-fd/.venv/bin/python -m uvicorn ue.sender_ctl:app --host 192.168.113.132 --port 5020 --no-access-log
# sender 在自己的 session；重啟／停止 sender-ctl 只殺主行程，不殺正在跑的 sender
KillMode=process
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now sender-ctl >/dev/null 2>&1
sudo systemctl restart sender-ctl
for _ in $(seq 20); do ss -ltn | grep -q 192.168.113.132:5020 && break; sleep 0.5; done
echo "  sender-ctl：$(systemctl is-active sender-ctl)／$(systemctl is-enabled sender-ctl)"
ss -ltnp | grep 5020 | sed "s/^/  /"'

echo "== 4. VM1 mec-dash drop-in（不重啟）"
$SSH "$VM1" 'sudo install -d /etc/systemd/system/mec-dash.service.d &&
  printf "[Service]\nEnvironmentFile=/etc/v2x/sender_ctl.env\n" | sudo tee /etc/systemd/system/mec-dash.service.d/sender-ctl.conf >/dev/null &&
  sudo systemctl daemon-reload &&
  echo "  $(systemctl cat mec-dash | grep -n EnvironmentFile)"'
