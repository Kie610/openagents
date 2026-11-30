"""OAdev fork (U8): nobody checks their own work, on every path.

Prototype 9 §10 (Kie): the assignee of a decomposed parent never does its
final check, and a sub-task's assignee never verifies it. The agent-level
routes in decomposition.py already refuse the assignee. A person-level final
check, though, is an upstream approval: `POST /v1/approvals/{id}/approve`
decides it through `can_resolve`, which looks only at roles. This module is
the check that route calls before resolving (a small hook in
app/routers/approvals.py), so the rule holds there too.

The assignee is read at decision time, not when the gate opened, so a parent
reassigned while its final check waits is judged by its current assignee.
"""
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import User
from app.oadev.models import ProjectMember, ProjectTask

SELF_FINAL_CHECK = "The parent task's own assignee cannot do its final check"
SELF_GATE = "The step's own assignee cannot approve its gate"
SELF_PLAN = "Whoever proposed a plan cannot approve it"


def is_member_person(db: Session, member: Optional[ProjectMember], email: Optional[str]) -> bool:
    """Is this person (by email) the given human project member?"""
    if member is None or member.member_kind != "human" or not email:
        return False
    uid = db.execute(select(User.id).where(func.lower(User.email) == email.strip().lower())).scalars().first()
    return uid is not None and uid == member.user_id


def approval_veto(db: Session, approval, actor_email: Optional[str]) -> Optional[str]:
    """A reason to refuse this person's decision on this approval, or None.

    Plan approvals (not by their proposer, N1), the final-check approvals of decomposed parents and workflow gates
    are judged here;
    every other approval is left to upstream as it is."""
    from app.oadev.decomposition import Decomp
    # N1 (usability test 2, theme 11): the person who proposed a plan does not approve it
    plan = db.execute(select(Decomp).where(Decomp.approval_id == approval.id)).scalars().first()
    if plan is not None:
        mine = bool(actor_email) and (plan.decomposed_by or "").lower() == f"human:{actor_email.strip().lower()}"
        return SELF_PLAN if mine else None
    d = db.execute(select(Decomp).where(Decomp.final_approval_id == approval.id)).scalars().first()
    if d is not None:
        parent = db.get(ProjectTask, d.parent_task_id)
        pm = db.get(ProjectMember, parent.member_id) if parent is not None and parent.member_id else None
        return SELF_FINAL_CHECK if is_member_person(db, pm, actor_email) else None
    # U9: a workflow gate — the step's own assignee does not approve it either
    from app.oadev.models import OadevWorkflowStep as WfStep
    step = db.execute(select(WfStep).where(WfStep.approval_id == approval.id)).scalars().first()
    if step is not None and step.task_id:
        t = db.get(ProjectTask, step.task_id)
        pm = db.get(ProjectMember, t.member_id) if t is not None and t.member_id else None
        return SELF_GATE if is_member_person(db, pm, actor_email) else None
    return None
