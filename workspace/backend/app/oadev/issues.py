"""Project Issues and Issue-linked tasks (OAdev fork, U3-U4; Kie's decision (a), 2026-11-27).

    GET  /v1/projects/{pid}/issues?network=&repo=&state=open|closed
    POST /v1/projects/{pid}/issues/start   {network, repo, number, member_id, title?, note?,
                                            create_channel?, category_id?, client_request_id?}

GitHub Issues of the project's repositories (projects.repos), read-only: this
module never writes to GitHub. The token comes from the environment
(OADEV_GITHUB_TOKEN, else GITHUB_TOKEN); the API base from OADEV_GITHUB_API
(default https://api.github.com, so GitHub Enterprise works too). Without a
token the list says `connected: false` and still shows the tasks already
linked to issues; everything else keeps working.

"Starting" an issue makes the Issue-linked task through the ordinary task
creation (same checks, same idempotency key), with issue_ref {repo, number,
url}. One task per (project, repo, number): a unique index stops a second one,
and a repeat (or a racing request) gets the existing task back.
"""

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Optional

from fastapi import Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.oadev.models import Project, ProjectTask
from app.oadev.projects_router import _load_project, router
from app.response import ResponseCode, json_response, success_response

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
MAX_REPOS = 20
CACHE_SECONDS = 60
_cache: dict = {}


def token() -> Optional[str]:
    return (os.environ.get("OADEV_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip() or None


def api_base() -> str:
    return (os.environ.get("OADEV_GITHUB_API") or "https://api.github.com").rstrip("/")


def clean_repo(value) -> Optional[str]:
    v = str(value or "").strip().removeprefix("https://github.com/").strip("/")
    return v if REPO_RE.match(v) else None


def issue_url(repo: str, number: int) -> str:
    return f"https://github.com/{repo}/issues/{number}"


def ref_of(t: ProjectTask) -> Optional[dict]:
    if not t.issue_repo or t.issue_number is None:
        return None
    return {"repo": t.issue_repo, "number": t.issue_number, "url": t.issue_url or issue_url(t.issue_repo, t.issue_number)}


def validate(project: Project, issue: dict):
    """(repo, number, url) of an issue of this project's repositories, or an error response."""
    if not isinstance(issue, dict):
        return None, json_response(ResponseCode.BAD_REQUEST, "issue must be {repo, number}")
    repo = clean_repo(issue.get("repo"))
    try:
        number = int(issue.get("number"))
    except (TypeError, ValueError):
        number = 0
    if not repo or number <= 0:
        return None, json_response(ResponseCode.BAD_REQUEST, "issue needs repo (owner/name) and a positive number")
    if repo.lower() not in {r.lower() for r in (project.repos or [])}:
        return None, json_response(ResponseCode.BAD_REQUEST, "repo is not one of this project's repositories")
    repo = next(r for r in project.repos if r.lower() == repo.lower())
    return (repo, number, issue_url(repo, number)), None


def existing(db: Session, project: Project, repo: str, number: int) -> Optional[ProjectTask]:
    return db.execute(select(ProjectTask).where(ProjectTask.project_id == project.id, ProjectTask.issue_repo == repo,
                                                ProjectTask.issue_number == number)).scalar_one_or_none()


# ----------------------------------------------------------------------------- GitHub (read-only)

def _get(path: str, params: dict) -> object:
    q = "&".join(f"{k}={urllib.request.quote(str(v))}" for k, v in params.items())
    req = urllib.request.Request(f"{api_base()}{path}?{q}", headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {token()}",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "openagents-workspace",
    })
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def fetch_issues(repo: str, state: str) -> list:
    """Issues (not pull requests) of one repository, cached briefly. Raises on GitHub errors."""
    key = (repo, state)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    rows = _get(f"/repos/{repo}/issues", {"state": state, "per_page": 100, "sort": "updated"})
    out = [{
        "repo": repo, "number": i["number"], "title": i.get("title") or "", "state": i.get("state"),
        "labels": [lb.get("name") for lb in (i.get("labels") or []) if isinstance(lb, dict)],
        "user": (i.get("user") or {}).get("login"), "created_at": i.get("created_at"), "updated_at": i.get("updated_at"),
        "url": i.get("html_url") or issue_url(repo, i["number"]), "excerpt": (i.get("body") or "")[:500],
    } for i in rows if isinstance(i, dict) and "pull_request" not in i]
    _cache[key] = (time.time(), out)
    return out


def fetch_title(repo: str, number: int) -> Optional[str]:
    if not token():
        return None
    for (r, _s), (_t, rows) in _cache.items():
        if r == repo:
            for i in rows:
                if i["number"] == number:
                    return i["title"]
    try:
        return (_get(f"/repos/{repo}/issues/{number}", {}) or {}).get("title")
    except Exception:  # noqa: BLE001 — a title is a convenience; the task is made anyway
        return None


# ----------------------------------------------------------------------------- routes

def _task_brief(t: ProjectTask) -> dict:
    return {"id": t.id, "title": t.title, "status": t.status, "assignee": t.assignee_label}


@router.get("/projects/{project_id}/issues")
def list_issues(project_id: str, network: str = Query(...), repo: Optional[str] = Query(None),
                state: str = Query("open"), db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    ctx, project, err = _load_project(db, network, x_workspace_token, authorization, project_id)
    if err:
        return err
    if state not in ("open", "closed", "all"):
        return json_response(ResponseCode.BAD_REQUEST, "state must be open, closed or all")
    repos = list(project.repos or [])
    wanted = [r for r in repos if not repo or r.lower() == repo.lower()]
    linked = db.execute(select(ProjectTask).where(ProjectTask.project_id == project.id,
                                                  ProjectTask.issue_repo.isnot(None))).scalars().all()
    by_issue = {(t.issue_repo.lower(), t.issue_number): t for t in linked}
    connected = token() is not None
    items, errors = [], []
    if connected:
        for r in wanted:
            try:
                items += fetch_issues(r, state)
            except urllib.error.HTTPError as e:
                errors.append({"repo": r, "status": e.code})
            except Exception as e:  # noqa: BLE001
                errors.append({"repo": r, "status": None, "error": type(e).__name__})
    else:
        # not connected: the issues we already know through their tasks
        items = [{"repo": t.issue_repo, "number": t.issue_number, "title": t.title, "state": None, "labels": [],
                  "user": None, "created_at": None, "updated_at": None, "url": t.issue_url, "excerpt": ""}
                 for t in linked if not repo or t.issue_repo.lower() == repo.lower()]
    for i in items:
        t = by_issue.get((i["repo"].lower(), i["number"]))
        i["task"] = _task_brief(t) if t else None
    return success_response({"connected": connected, "repos": repos, "items": items, "errors": errors})


class IssueStart(BaseModel):
    network: str
    repo: str
    number: int
    member_id: str
    title: Optional[str] = None
    note: Optional[str] = None
    create_channel: bool = True
    category_id: Optional[str] = None
    client_request_id: Optional[str] = None


@router.post("/projects/{project_id}/issues/start")
def start_issue(project_id: str, body: IssueStart, db: Session = Depends(get_db),
                x_workspace_token: Optional[str] = Header(None), authorization: Optional[str] = Header(None)):
    """Make the Issue-linked task (or return the one that already stands for this issue)."""
    from app.oadev import tasks
    ctx, project, err = _load_project(db, body.network, x_workspace_token, authorization, project_id)
    if err:
        return err
    ref, err = validate(project, {"repo": body.repo, "number": body.number})
    if err:
        return err
    repo, number, _url = ref
    title = (body.title or "").strip() or fetch_title(repo, number) or f"{repo}#{number}"
    return tasks.create_task(project.id, tasks.TaskCreate(
        network=body.network, title=title, member_id=body.member_id, note=body.note,
        create_channel=body.create_channel, category_id=body.category_id,
        client_request_id=body.client_request_id, issue={"repo": repo, "number": number},
    ), db, x_workspace_token, authorization)
