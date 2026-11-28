# -*- coding: utf-8 -*-
"""
Personal settings — a signed-in person's own settings in a workspace, the
same on every device they use (web, desktop app, phone).

GET /v1/personal-settings/{key}?network=   {value, updated_at} (value null when unset)
PUT /v1/personal-settings/{key}            {network, value}

Only known keys are accepted:
  thread_projects   {projects: [{id, name, color}], assignments: {thread: project_id}}
  oadev_ui          {shell?: "new" | "legacy", home_seen_at?: ISO}   (OAdev fork: which UI opens; when home was last seen)
  oadev_project_folders  {folders: [{id, name, collapsed, projects: [project id]}], order: ["p:<id>" | "f:<id>"]}
                    (OAdev fork U11-6: the person's own folders of projects in the rail, like Discord's server folders)

A bare workspace token or an agent has no person to keep settings for: reads
come back empty and writes are refused.
"""

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, Header, Path, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import PersonalSetting
from app.response import ResponseCode, json_response, success_response
from app.routers.network import _resolve_workspace, _verify_workspace_access
from app.services.read_state import person_email

# Synchronous SQLAlchemy sessions: keep handlers as `def` (threadpool).
router = APIRouter(prefix="/v1", tags=["Personal settings"])

KEYS = {"thread_projects", "oadev_ui", "oadev_project_folders"}
MAX_FOLDERS, MAX_IN_FOLDER, MAX_ORDER = 50, 200, 500
MAX_BYTES = 256 * 1024


def _authorize(db, network, x_workspace_token, authorization):
    workspace = _resolve_workspace(db, network)
    if not workspace:
        return None, None, json_response(ResponseCode.NOT_FOUND, "Network not found")
    if not _verify_workspace_access(workspace, x_workspace_token, authorization):
        return None, None, json_response(ResponseCode.UNAUTHORIZED, "Invalid credentials")
    from app.services.visibility import resolve_viewer
    viewer = resolve_viewer(db, workspace, x_workspace_token, authorization)
    return workspace, (person_email(viewer) if viewer.kind == "human" else None), None


def _valid_thread_projects(value: Any) -> bool:
    if not isinstance(value, dict) or not isinstance(value.get("projects"), list) or not isinstance(value.get("assignments", {}), dict):
        return False
    for p in value["projects"]:
        if not (isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("name"), str)
                and isinstance(p.get("color"), int) and not isinstance(p.get("color"), bool)):
            return False
    return all(isinstance(k, str) and isinstance(v, str) for k, v in value.get("assignments", {}).items())


def _valid_oadev_ui(value: Any) -> bool:
    """OAdev fork: {shell?: "new" | "legacy", home_seen_at?: ISO time} — nothing else."""
    if not isinstance(value, dict) or not value or not set(value) <= {"shell", "home_seen_at"}:
        return False
    if "shell" in value and value["shell"] not in ("new", "legacy"):
        return False
    seen = value.get("home_seen_at")
    return seen is None or (isinstance(seen, str) and 0 < len(seen) <= 40)


def _valid_project_folders(value: Any) -> bool:
    """OAdev fork U11-6: {folders: [{id, name (1–40), collapsed, projects: [id]}], order: ["p:id" | "f:id"]};
    a project is in one folder at most."""
    if not isinstance(value, dict) or set(value) - {"folders", "order"}:
        return False
    folders, order = value.get("folders", []), value.get("order", [])
    if not isinstance(folders, list) or not isinstance(order, list) or len(folders) > MAX_FOLDERS or len(order) > MAX_ORDER:
        return False
    seen_ids, seen_projects = set(), set()
    for f in folders:
        if not isinstance(f, dict) or set(f) - {"id", "name", "collapsed", "projects"}:
            return False
        fid, name, projects = f.get("id"), f.get("name"), f.get("projects", [])
        if not (isinstance(fid, str) and 0 < len(fid) <= 40 and fid not in seen_ids):
            return False
        if not (isinstance(name, str) and 0 < len(name.strip()) <= 40) or not isinstance(f.get("collapsed", False), bool):
            return False
        if not isinstance(projects, list) or len(projects) > MAX_IN_FOLDER:
            return False
        for p in projects:
            if not (isinstance(p, str) and 0 < len(p) <= 64) or p in seen_projects:
                return False
            seen_projects.add(p)
        seen_ids.add(fid)
    return all(isinstance(o, str) and len(o) <= 80 and o[:2] in ("p:", "f:") for o in order)


def _serialize(row: Optional[PersonalSetting]) -> dict:
    return {"value": row.value if row else None,
            "updated_at": row.updated_at.isoformat() if row and row.updated_at else None}


@router.get("/personal-settings/{key}")
def get_personal_setting(
    key: str = Path(...),
    network: str = Query(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    if key not in KEYS:
        return json_response(ResponseCode.NOT_FOUND, "Unknown setting")
    workspace, email, error = _authorize(db, network, x_workspace_token, authorization)
    if error is not None:
        return error
    row = db.get(PersonalSetting, (str(workspace.id), email, key)) if email else None
    return success_response({**_serialize(row), "persisted": bool(email)})


@router.put("/personal-settings/{key}")
def put_personal_setting(
    key: str = Path(...),
    network: str = Body(...),
    value: Any = Body(...),
    db: Session = Depends(get_db),
    x_workspace_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    if key not in KEYS:
        return json_response(ResponseCode.NOT_FOUND, "Unknown setting")
    workspace, email, error = _authorize(db, network, x_workspace_token, authorization)
    if error is not None:
        return error
    if not email:
        return json_response(ResponseCode.FORBIDDEN, "Sign in to save personal settings")
    if len(json.dumps(value)) > MAX_BYTES:
        return json_response(ResponseCode.BAD_REQUEST, "Setting is too large")
    if key == "thread_projects" and not _valid_thread_projects(value):
        return json_response(ResponseCode.BAD_REQUEST, "Invalid thread projects")
    if key == "oadev_ui" and not _valid_oadev_ui(value):
        return json_response(ResponseCode.BAD_REQUEST, "Invalid UI setting")
    if key == "oadev_project_folders" and not _valid_project_folders(value):
        return json_response(ResponseCode.BAD_REQUEST, "Invalid project folders")
    row = db.get(PersonalSetting, (str(workspace.id), email, key))
    if row is None:
        row = PersonalSetting(workspace_id=str(workspace.id), user_email=email, key=key, value=value)
        db.add(row)
    else:
        row.value = value
        row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return success_response({**_serialize(row), "persisted": True})
