"""What an approval is about, for people (OAdev fork, notify redesign N3, theme 8, 2026-11-30).

The fork's approvals are upstream rows (ApprovalRequest) with an agent-style `requested_by`. People should see them
by what they are — a plan, a workflow gate, a final check — with a link to the thing to look at, and the person who
asked should hear the outcome:

    kind     what it is                         the person who asked
    plan     a plan (decomposition) to confirm  whoever proposed the plan
    final    the final check of a parent task   the parent task's assignee (when a person)
    gate     a workflow step's gate             the step task's assignee (when a person)

`about(db, approval_id)` answers for one row (None when it is not the fork's); `on_resolved` is upstream's
approval route hook: the person who asked gets a notice (oadev_approval_result) and, when the project asks for it
(notify_settings.approval_result, off by default), #通知 carries the outcome.
"""
import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

LABEL = {"plan": "計画の承認", "final": "最終確認", "gate": "ワークフローのゲート"}


def _person_of_member(db: Session, member_id) -> Optional[str]:
    if not member_id:
        return None
    from app.models import User
    from app.oadev.models import ProjectMember
    m = db.get(ProjectMember, member_id)
    if m is None or m.member_kind != "human" or not m.user_id:
        return None
    return db.execute(select(User.email).where(User.id == m.user_id)).scalar_one_or_none()


def about(db: Session, approval_id: str) -> Optional[dict]:
    from app.oadev.models import OadevTaskDecomposition as Decomp, OadevWorkflowRun, OadevWorkflowStep, ProjectTask
    if not approval_id:
        return None
    d = db.execute(select(Decomp).where(Decomp.approval_id == approval_id)).scalars().first()
    if d is not None:
        parent = db.get(ProjectTask, d.parent_task_id)
        who = (d.decomposed_by or "")
        return {"kind": "plan", "label": f"計画 v{d.version} の承認", "project_id": d.project_id,
                "task_id": d.parent_task_id, "title": parent.title if parent else None,
                "person": who[len("human:"):] if who.startswith("human:") else None}
    d = db.execute(select(Decomp).where(Decomp.final_approval_id == approval_id)).scalars().first()
    if d is not None:
        parent = db.get(ProjectTask, d.parent_task_id)
        return {"kind": "final", "label": LABEL["final"], "project_id": d.project_id, "task_id": d.parent_task_id,
                "title": parent.title if parent else None,
                "person": _person_of_member(db, parent.member_id) if parent else None}
    st = db.execute(select(OadevWorkflowStep).where(OadevWorkflowStep.approval_id == approval_id)).scalars().first()
    if st is not None:
        run = db.get(OadevWorkflowRun, st.run_id)
        t = db.get(ProjectTask, st.task_id) if st.task_id else None
        return {"kind": "gate", "label": LABEL["gate"], "project_id": run.project_id if run else None,
                "task_id": st.task_id, "run_id": st.run_id,
                "title": ((run.snapshot or {}).get("name") if run else None),
                "person": _person_of_member(db, t.member_id) if t else None}
    return None


def on_resolved(db: Session, workspace, a) -> None:
    """Upstream approval route hook, after its commit. Best effort: never fails the decision."""
    try:
        info = about(db, a.id)
        if info is None or not info.get("project_id"):
            return
        from app.oadev import delivery, infonotes
        from app.oadev.models import Project
        project = db.get(Project, info["project_id"])
        if project is None:
            return
        verdict = "承認されました" if a.status == "approved" else "却下されました"
        by = a.resolved_by or ""
        by = by[len("human:"):] if by.startswith("human:") else by
        what = info["label"] + (f"（{info['title']}）" if info.get("title") else "")
        msg = f"判断した人: {by}"
        link = f"/projects/{project.id}/tasks/{info['task_id']}" if info.get("task_id") else f"/projects/{project.id}"
        if info.get("person"):
            infonotes.to_people(db, project.workspace_id, [info["person"]], "oadev_approval_result",
                                f"{what}が{verdict}", msg, project_id=project.id, link=link, skip=by)
            db.commit()
        delivery.post_notice(db, workspace, project, "approval_result", f"【{verdict[:2]}】{what}が{verdict}（{msg}）",
                             {"kind": "approval_result", "approval_id": a.id, "project_id": project.id})
    except Exception:  # noqa: BLE001
        logger.warning("oadev: approval result notice failed", exc_info=True)
        db.rollback()
