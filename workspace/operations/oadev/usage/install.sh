#!/bin/sh
# Install one usage-collector instance (run as root inside WSL on the agents' host).
#   sudo ./install.sh <instance> <api-base> <network-id> <token-file> <agents-home> [--enable]
# e.g. sudo ./install.sh trial http://127.0.0.1:8080 8da03bd6-... /root/oadev-token /mnt/c/Users/Kie --enable
# The token file holds only the workspace token; it is copied into a
# root-only env file and never printed. Without --enable nothing runs
# until: systemctl start oadev-usage@<instance>.service
set -eu
INSTANCE="$1"; API="$2"; NETWORK="$3"; TOKEN_FILE="$4"; AGENTS_HOME="$5"; ENABLE="${6:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
install -d -m 755 /usr/local/lib/oadev
install -m 755 "$HERE/collect.py" /usr/local/lib/oadev/usage-collect.py
install -d -m 700 /etc/oadev /var/lib/oadev
umask 077
{ echo "OADEV_API=$API"; echo "OADEV_NETWORK=$NETWORK"; echo "OADEV_HOME=$AGENTS_HOME";
  printf 'OADEV_TOKEN=%s\n' "$(tr -d '\r\n' < "$TOKEN_FILE")"; } > "/etc/oadev/usage-$INSTANCE.env"
chmod 600 "/etc/oadev/usage-$INSTANCE.env"
install -m 644 "$HERE/oadev-usage@.service" /etc/systemd/system/oadev-usage@.service
install -m 644 "$HERE/oadev-usage@.timer" /etc/systemd/system/oadev-usage@.timer
systemctl daemon-reload
if [ "$ENABLE" = "--enable" ]; then
  systemctl enable --now "oadev-usage@$INSTANCE.timer"
  systemctl list-timers "oadev-usage@$INSTANCE.timer" --no-pager
fi
