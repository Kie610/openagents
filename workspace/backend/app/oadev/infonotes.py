"""Notices a person should get but did not (OAdev fork, notify redesign N2, 2026-11-30).

Usability test 2 found these missing: the person who asked for a task never heard it was done; members never heard
their project was closed; nobody was told they had been added to a project or made a role's representative. Each is
now a notice (blue, no number) in the person's inbox — upstream's notification record, so its read state and the
read routes are upstream's — never a red "needs you" item.

    kind                    when                                   to
    oadev_task_done         a task one asked for is done           the person who asked (not when they did it themselves)
    oadev_project_closed    a project is closed / reopened         its people (not the one who did it)
    oadev_member_added      someone is added to a project          that person (not when they added themselves)
    oadev_role_assigned     someone becomes a role's representative  that person (not when they did it themselves)

`action_ref` carries `project:<id>` so the inbox can place the notice under its project.
"""
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

KINDS = ("oadev_task_done", "oadev_project_closed", "oadev_member_added", "oadev_role_assigned",
         "oadev_approval_result")   # the last: N3, app.oadev.approvalinfo
SOURCE = "system:projects"


def _emails_of(db: Session, members: Iterable) -> list:
    from app.models import User
    ids = [m.user_id for m in members if getattr(m, "member_kind", None) == "human" and m.user_id]
    return [e for (e,) in db.execute(select(User.email).where(User.id.in_(ids))).all()] if ids else []


def to_people(db: Session, workspace_id, emails: Iterable[str], kind: str, title: str, message: str, *,
              project_id: str, link: Optional[str] = None, channel: Optional[str] = None,
              skip: Optional[str] = None) -> int:
    """Add one notice per person (the caller commits). `skip` is the email of whoever did it."""
    from app.models import NotificationRecord
    skip_l = (skip or "").strip().lower()
    n = 0
    for e in dict.fromkeys(x for x in emails if x):
        if e.strip().lower() == skip_l:
            continue
        db.add(NotificationRecord(workspace_id=str(workspace_id), created_by=SOURCE, title=title[:300],
                                  message=message[:2000], recipient_email=e, kind=kind, priority="normal",
                                  channel_name=channel, link_url=link, action_ref=f"project:{project_id}"))
        n += 1
    return n


def task_done(db: Session, ctx, project, task) -> int:
    """A finished task: the person who asked for it hears so (with the report, if there was one)."""
    req = task.requested_by or ""
    if not req.startswith("human:"):
        return 0
    from app.oadev import decomposition as dec
    if dec.item_of_task(db, task.id) is not None:   # a sub-task: the parent's assignee verifies it (a red row)
        return 0
    who = task.assignee_label or ""
    return to_people(db, project.workspace_id, [req[len("human:"):]], "oadev_task_done",
                     f"依頼した「{task.title}」が終わりました",
                     f"担当: {who}" if who else "完了しました",
                     project_id=project.id, link=f"/projects/{project.id}/tasks/{task.id}",
                     skip=ctx.viewer.email)


def project_closed(db: Session, ctx, project, *, reopened: bool = False, note: Optional[str] = None) -> int:
    from app.oadev.models import ProjectMember
    members = db.execute(select(ProjectMember).where(ProjectMember.project_id == project.id)).scalars().all()
    what = "再開されました" if reopened else "閉じられました"
    msg = f"{ctx.viewer.email or ctx.viewer.label} が{'再開' if reopened else '閉じ'}ました" + (f"（メモ: {note}）" if note else "")
    return to_people(db, project.workspace_id, _emails_of(db, members), "oadev_project_closed",
                     f"プロジェクト「{project.name}」が{what}", msg, project_id=project.id,
                     link=f"/projects/{project.id}", skip=ctx.viewer.email)


def member_added(db: Session, ctx, project, member) -> int:
    return to_people(db, project.workspace_id, _emails_of(db, [member]), "oadev_member_added",
                     f"プロジェクト「{project.name}」のメンバーになりました",
                     f"{ctx.viewer.email or ctx.viewer.label} が追加しました", project_id=project.id,
                     link=f"/projects/{project.id}", skip=ctx.viewer.email)


def role_assigned(db: Session, ctx, project, unit, member) -> int:
    return to_people(db, project.workspace_id, _emails_of(db, [member]), "oadev_role_assigned",
                     f"プロジェクト「{project.name}」の役「{unit.name}」の代表になりました",
                     f"@{unit.handle} と書かれた投稿があなたに届きます", project_id=project.id,
                     link=f"/projects/{project.id}/team?tab=org", skip=ctx.viewer.email)
