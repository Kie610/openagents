#!/bin/sh
# Install one reminder-timer instance (run as root inside WSL).
#   sudo ./install.sh <instance> <api-base> <network-id> <token-file> [--enable]
# e.g. instance "trial" for kie-trial, "acceptance" for the oadev-p1 stack.
# The token file holds only the workspace token; it is copied into a
# root-only env file and never printed. Without --enable the timer is
# installed but not started (run one pass with: systemctl start oadev-reminders@<instance>.service).
set -eu
INSTANCE="$1"; API="$2"; NETWORK="$3"; TOKEN_FILE="$4"; ENABLE="${5:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
install -d -m 755 /usr/local/lib/oadev
install -m 755 "$HERE/run.sh" /usr/local/lib/oadev/reminders-run.sh
install -d -m 700 /etc/oadev
umask 077
{ echo "OADEV_API=$API"; echo "OADEV_NETWORK=$NETWORK"; printf 'OADEV_TOKEN=%s\n' "$(tr -d '\r\n' < "$TOKEN_FILE")"; } > "/etc/oadev/reminders-$INSTANCE.env"
chmod 600 "/etc/oadev/reminders-$INSTANCE.env"
install -m 644 "$HERE/oadev-reminders@.service" /etc/systemd/system/oadev-reminders@.service
install -m 644 "$HERE/oadev-reminders@.timer" /etc/systemd/system/oadev-reminders@.timer
systemctl daemon-reload
if [ "$ENABLE" = "--enable" ]; then
  systemctl enable --now "oadev-reminders@$INSTANCE.timer"
  systemctl list-timers "oadev-reminders@$INSTANCE.timer" --no-pager
fi
