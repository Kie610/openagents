# Skills manifest (OAdev fork, prototype 11)

The skills repository stays the source of truth. After the mirror is synced,
`build_manifest.py` reads the checkout and pushes a manifest to
`POST /v1/oadev/skills/sync`. The backend never fetches from GitHub or from
the mirror, so it needs no repository credentials, and self-hosted setups work
the same way.

## Run

```sh
# build only (writes the manifest, prints a report)
python3 build_manifest.py ~/workspace/ai-agent-skills --out /tmp/skills-manifest.json

# build and push (the token is read from the environment and never printed)
OADEV_TOKEN=... python3 build_manifest.py ~/workspace/ai-agent-skills \
  --post https://<backend>/v1/oadev/skills/sync --network <workspace-id> --agent bit
```

- Standard library only (Python 3.8+).
- The manifest is a few MB (about 3.3MB for the current repository). A proxy
  with a 1MB body limit answers 413: post to the backend directly (`:8000`)
  or through a route that allows larger bodies (on the trial stack `/wsapi`,
  `client_max_body_size 70m`), not through the default `:8080` route.
- `--commit` defaults to `git rev-parse HEAD` of the checkout.
- `--prefix S=skills` overrides a map prefix if the definitions in
  `global/common.md` are not picked up. The report prints the prefixes it
  used and any path it could not resolve (`unresolved`).
- `--confirm-mass-archive` is needed when the sync would archive more than
  half of the active skills (for example after a large move in the repo).

## What goes in

- Every `SKILL.md` except under `archive/` and `docs/` (reported as `excluded`).
- Per skill: `source_path` (the folder; unique, since names repeat), the
  frontmatter `name` / `description`, the whole `SKILL.md`, and the folder's
  other files with sha256 / size. File text is included only when it is UTF-8
  and at most 256KB. Larger or binary files are listed with path and sha only,
  and are read from the repository when needed.
- `content_sha256` over SKILL.md and the files (the same definition as
  `app/oadev/skills.py`); the server recomputes it.
- `on_map` / `when`: reachable from the "スキルマップ" table of
  `global/common.md`, or from the sub-maps it leads to (`MAP.md`, and the
  `INDEX.md` a map links to). A row's condition cell becomes `when` for every
  skill the row names; a skill named only in a map's running text ("read
  `P/poteto-mode/SKILL.md` first") is on the map with that sentence as `when`.
- Prefixes are read from the maps in both forms used there: `` `S` = `D:/…/ai-agent-skills/skills` ``
  (absolute paths inside the repository become relative; outside ones, like
  `A`, are reported as `outside_repo`) and chained ones such as
  `` `PB` = `P/poteto-mode/playbooks` ``. Other `.md` files (playbooks) are
  reported as `not_a_skill`.
- phases / roles are not in the repository. They are a base-side overlay set
  with `PUT /v1/oadev/skills/{id}` (admin or bit), and sync leaves them alone.

## Checks to read in the report

`skill_md_found`, `excluded`, `in_manifest`, `on_map` (should match the count
of skills named by the maps), `files_path_sha_only`, `unresolved`,
`problems`, `manifest_bytes`. Sending the same manifest twice must give only
`unchanged`.

Tests: `workspace/backend/tests/test_oadev_skills.py` (`TestBuilder` runs the
builder on a repository laid out like the real one).
