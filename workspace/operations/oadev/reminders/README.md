# OAdev stall reminders runner (prototype 3)

Decision Q4: the backend exposes `POST /v1/oadev/reminders/run {network}` and an
external runner calls it every 5 minutes. Here that runner is a systemd timer
inside WSL.

- `run.sh` — one pass (curl with the workspace token from the environment)
- `oadev-reminders.service` / `.timer` — oneshot service + 5-minute timer
- `install.sh <api-base> <network-id> <token-file>` — installs to
  `/usr/local/lib/oadev`, writes `/etc/oadev/reminders.env` (mode 600) and enables the timer

Thresholds (`OADEV_STALL_HOURS`, `OADEV_REMIND_INTERVAL_HOURS`, `OADEV_REMIND_MAX`)
are read by the **backend**, not by this runner; see `app/oadev/stall.py`.

Logs: `journalctl -u oadev-reminders.service`. Stop: `systemctl disable --now oadev-reminders.timer`.
