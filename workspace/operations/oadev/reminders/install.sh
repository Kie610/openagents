#!/bin/sh
# Install the reminder timer (run as root inside WSL).
#   sudo ./install.sh <api-base> <network-id> <token-file>
# token-file holds only the workspace token; it is copied into a root-only
# env file and never printed.
set -eu
API="$1"; NETWORK="$2"; TOKEN_FILE="$3"
HERE="$(cd "$(dirname "$0")" && pwd)"
install -d -m 755 /usr/local/lib/oadev
install -m 755 "$HERE/run.sh" /usr/local/lib/oadev/reminders-run.sh
install -d -m 700 /etc/oadev
umask 077
{ echo "OADEV_API=$API"; echo "OADEV_NETWORK=$NETWORK"; printf 'OADEV_TOKEN=%s\n' "$(tr -d '\r\n' < "$TOKEN_FILE")"; } > /etc/oadev/reminders.env
chmod 600 /etc/oadev/reminders.env
install -m 644 "$HERE/oadev-reminders.service" /etc/systemd/system/oadev-reminders.service
install -m 644 "$HERE/oadev-reminders.timer" /etc/systemd/system/oadev-reminders.timer
systemctl daemon-reload
systemctl enable --now oadev-reminders.timer
systemctl list-timers oadev-reminders.timer --no-pager
