# OAdev token-usage collector (prototype 6)

Reads the agents' own CLI logs on the host where they run and reports
**token counts only** (never message content) to `POST /v1/oadev/usage`.

- Sessions: only those in the connector's maps
  `~/.openagents/sessions/<workspace>_<agent>[_codex].json`. Direct CLI use
  by a person on the same machine is not counted. Older sessions are kept in
  the state file, because the maps only hold the current one per channel.
- Claude Code: `~/.claude/projects/*/<session>.jsonl` (+ `subagents/`),
  keyed by `message.id` (one response spans several lines with the same
  usage; summing lines would roughly double the count).
- Codex: `~/.codex/sessions/**/rollout-*-<session>.jsonl`, `token_count`
  events, `last_token_usage` keyed by `<session>:<ordinal>`; repeated
  events (running total unchanged) are skipped; cached input is moved out
  of `input_tokens` into `cache_read_tokens`.
- Not collected yet: Antigravity and other adapters; the backend's own
  router-LLM calls (needs an upstream change).

The server keeps the first value per `(source, external_id)` and answers
`duplicate` / `conflict`, so re-running is safe.

Install (root, inside WSL):

    sudo ./install.sh trial http://127.0.0.1:8080 <network-id> <token-file> /mnt/c/Users/<user> --enable

The reporter name sent is `usage-collector` (`OADEV_USAGE_REPORTER`); the
backend accepts it only if listed in `OADEV_USAGE_REPORTERS` (default
`usage-collector`). Dry run: `OADEV_USAGE_DRY_RUN=1 python3 collect.py`.
