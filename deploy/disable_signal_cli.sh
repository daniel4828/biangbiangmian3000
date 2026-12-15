#!/bin/bash
# Stop and disable signal-cli.service on the VPS (issue #1741).
# Nothing is deleted: the unit file and ~/.local/share/signal-cli stay where they are.
#
# Run (from the Mac):
#   scp deploy/disable_signal_cli.sh vps-daniel:/tmp/ && ssh -t vps-daniel sudo bash /tmp/disable_signal_cli.sh
#
# Undo:
#   sudo systemctl enable --now signal-cli
set -euo pipefail

echo "== 步骤 1/3：当前状态 =="
# `is-active` / `is-enabled`: ask systemd whether the unit runs now / starts at boot.
systemctl is-active signal-cli || true
systemctl is-enabled signal-cli || true

echo "== 步骤 2/3：停止并取消开机自启（约 1 秒）=="
# `disable --now` = remove the boot-time link AND stop it right now, in one command.
# Idempotent: running it twice is harmless.
systemctl disable --now signal-cli

echo "== 步骤 3/3：检查 =="
# Expected: inactive + disabled.
echo "active:  $(systemctl is-active signal-cli || true)"
echo "enabled: $(systemctl is-enabled signal-cli || true)"
echo
echo "回滚：sudo systemctl enable --now signal-cli"
echo "把以上全部输出发给 Claude。"
