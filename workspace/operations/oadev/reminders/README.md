# OAdev stall reminders runner (prototype 3)

Decision Q4: the backend exposes `POST /v1/oadev/reminders/run {network}` and an
external runner calls it every 5 minutes. Here that runner is a templated
systemd timer inside WSL, one instance per target (`trial`, `acceptance`, ...).

- `run.sh` — one pass (curl with the workspace token from the environment)
- `oadev-reminders@.service` / `oadev-reminders@.timer` — oneshot service + 5-minute timer;
  instance `%i` reads `/etc/oadev/reminders-%i.env`
- `install.sh <instance> <api-base> <network-id> <token-file> [--enable]`

Thresholds (`OADEV_STALL_HOURS`, `OADEV_REMIND_INTERVAL_HOURS`, `OADEV_REMIND_MAX`)
are read by the **backend**, not by this runner; unset means 24h / 24h / 72h,
every 24h, 3 times (see `app/oadev/stall.py`).

One pass now: `systemctl start oadev-reminders@<instance>.service`.
Logs: `journalctl -u oadev-reminders@<instance>.service`.
Start / stop: `systemctl enable --now` / `disable --now oadev-reminders@<instance>.timer`.
