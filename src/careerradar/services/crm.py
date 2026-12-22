"""Phase 3B Application CRM Service.

Reuses existing User, Job, Company, and ResumeVersion records.
Maintains immutable status history & chronological event timelines.
Never auto-marks `no_response` as `rejected`, and never assumes an interview
took place solely because its scheduled date has passed.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from careerradar.db.base import utc_now
from careerradar.db.models import (
    APPLICATION_STATUSES,
    INTERVIEW_OUTCOMES,
    Application,
    ApplicationEvent,
    ApplicationStatusHistory,
    Company,
    FollowUp,
    Interview,
    Job,
    JobListing,
    ResumeVersion,
    User,
)
from careerradar.db.session import get_session_factory, session_scope
from careerradar.services.dedup import normalize_company_name

_VALID_STATUSES = set(APPLICATION_STATUSES)
_VALID_OUTCOMES = set(INTERVIEW_OUTCOMES)
_IN_PROGRESS_STATUSES = {"preparing", "applied", "assessment", "interview", "technical_interview", "hr_interview"}
_INTERVIEW_STATUSES = {"interview", "technical_interview", "hr_interview"}

# Recommended transitions; explicit manual override is available via force=True.
_ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "interested": {"preparing", "applied", "withdrawn", "rejected"},
    "preparing": {"interested", "applied", "withdrawn"},
    "applied": {"assessment", "interview", "technical_interview", "hr_interview", "offer", "rejected", "withdrawn", "no_response"},
    "assessment": {"interview", "technical_interview", "hr_interview", "offer", "rejected", "withdrawn", "no_response"},
    "interview": {"technical_interview", "hr_interview", "assessment", "offer", "rejected", "withdrawn", "no_response"},
    "technical_interview": {"hr_interview", "interview", "offer", "rejected", "withdrawn", "no_response"},
    "hr_interview": {"technical_interview", "interview", "offer", "rejected", "withdrawn", "no_response"},
    "offer": {"accepted", "rejected", "withdrawn"},
    "accepted": {"withdrawn"},
    "rejected": set(),
    "withdrawn": {"interested"},
    "no_response": {"assessment", "interview", "technical_interview", "hr_interview", "offer", "rejected", "withdrawn"},
}


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _get_user(session: Session, user_id: int | None = None) -> User:
    user = (
        session.get(User, user_id)
        if user_id is not None
        else session.scalar(select(User).order_by(User.id.asc()).limit(1))
    )
    if user is None:
        raise ValueError("No CareerRadar user found.")
    return user


def _serialize_app_summary(app: Application) -> dict[str, Any]:
    next_interview = None
    scheduled = [i.scheduled_at for i in app.interviews if i.scheduled_at and i.outcome == "pending"]
    if scheduled:
        next_interview = min(scheduled).isoformat()
    pending_followups = sum(1 for f in app.follow_ups if not f.is_completed)
    return {
        "application_id": app.id,
        "job_id": app.job_id,
        "company_id": app.company_id,
        "company_name": app.company_name,
        "job_title": app.job_title,
        "location": app.location,
        "job_type": app.job_type,
        "status": app.status,
        "resume_version_id": app.resume_version_id,
        "application_url": app.application_url,
        "applied_at": app.applied_at.isoformat() if app.applied_at else None,
        "next_interview_at": next_interview,
        "interview_rounds": len(app.interviews),
        "pending_follow_ups": pending_followups,
        "updated_at": app.updated_at.isoformat() if app.updated_at else None,
    }


def _serialize_app_detail(app: Application) -> dict[str, Any]:
    summary = _serialize_app_summary(app)
    summary.update(
        {
            "company_website": app.company_website,
            "recruiter_name": app.recruiter_name,
            "recruiter_email": app.recruiter_email,
            "contact_notes": app.contact_notes,
            "notes": app.notes,
            "outcome_updated_at": app.outcome_updated_at.isoformat() if app.outcome_updated_at else None,
            "created_at": app.created_at.isoformat() if app.created_at else None,
            "status_history": [
                {
                    "id": h.id,
                    "from_status": h.from_status,
                    "to_status": h.to_status,
                    "reason": h.reason,
                    "changed_at": h.changed_at.isoformat() if h.changed_at else None,
                }
                for h in app.status_history
            ],
            "events": [
                {
                    "id": e.id,
                    "event_type": e.event_type,
                    "description": e.description,
                    "notes": e.notes,
                    "event_at": e.event_at.isoformat() if e.event_at else None,
                }
                for e in app.events
            ],
            "interviews": [
                {
                    "interview_id": i.id,
                    "round_number": i.round_number,
                    "interview_type": i.interview_type,
                    "scheduled_at": i.scheduled_at.isoformat() if i.scheduled_at else None,
                    "location_or_link": i.location_or_link,
                    "interviewer_info": i.interviewer_info,
                    "prep_notes": i.prep_notes,
                    "questions_asked": i.questions_asked,
                    "outcome": i.outcome,
                    "follow_up_notes": i.follow_up_notes,
                }
                for i in app.interviews
            ],
            "follow_ups": [
                {
                    "follow_up_id": f.id,
                    "follow_up_date": f.follow_up_date.isoformat() if f.follow_up_date else None,
                    "follow_up_type": f.follow_up_type,
                    "company_contact": f.company_contact,
                    "notes": f.notes,
                    "next_follow_up_date": f.next_follow_up_date.isoformat() if f.next_follow_up_date else None,
                    "is_completed": f.is_completed,
                    "completed_at": f.completed_at.isoformat() if f.completed_at else None,
                }
                for f in app.follow_ups
            ],
            "reminders_note": "Follow-ups are stored cleanly; automated reminders are NOT active until Phase 4 scheduler is added.",
        }
    )
    return summary


class CRMService:
    def __init__(self, session_factory: sessionmaker[Session] | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    def create_application(
        self,
        *,
        job_id: int | None = None,
        company_name: str | None = None,
        job_title: str | None = None,
        location: str | None = None,
        job_type: str | None = None,
        application_url: str | None = None,
        company_website: str | None = None,
        resume_version_id: int | None = None,
        status: str = "interested",
        applied_at: str | None = None,
        recruiter_name: str | None = None,
        recruiter_email: str | None = None,
        contact_notes: str | None = None,
        notes: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        norm_status = status.strip().lower()
        if norm_status not in _VALID_STATUSES:
            raise ValueError(f"Invalid status '{status}'. Allowed: {sorted(_VALID_STATUSES)}")

        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)

            company_id: int | None = None
            if job_id is not None:
                dup = session.scalar(
                    select(Application).where(Application.user_id == user.id, Application.job_id == job_id)
                )
                if dup is not None:
                    raise ValueError(f"Duplicate prevented: application_id={dup.id} already tracks job_id={job_id}.")
                job = session.scalar(
                    select(Job)
                    .options(joinedload(Job.company), joinedload(Job.listings).joinedload(JobListing.source))
                    .where(Job.id == job_id)
                )
                if job is None:
                    raise ValueError(f"Job id={job_id} not found.")
                company_id = job.company_id
                company_name = company_name or (job.company.name if job.company else "Unknown")
                company_website = company_website or (job.company.website if job.company else None)
                job_title = job_title or job.title
                location = location or job.location
                job_type = job_type or job.opportunity_type
                if not application_url and job.listings:
                    application_url = job.listings[0].original_url
            else:
                if not company_name or not job_title:
                    raise ValueError("Manual applications require both company_name and job_title.")
                # Reuse existing Company record if normalized name matches.
                existing_comp = session.scalar(
                    select(Company).where(Company.normalized_name == normalize_company_name(company_name))
                )
                if existing_comp is not None:
                    company_id = existing_comp.id
                    company_website = company_website or existing_comp.website

            if resume_version_id is not None:
                rv = session.scalar(
                    select(ResumeVersion).where(
                        ResumeVersion.id == resume_version_id, ResumeVersion.user_id == user.id
                    )
                )
                if rv is None:
                    raise ValueError(f"Resume version id={resume_version_id} not found for user.")

            now = utc_now()
            parsed_applied = _parse_dt(applied_at)
            if parsed_applied is None and norm_status == "applied":
                parsed_applied = now

            app = Application(
                user_id=user.id,
                job_id=job_id,
                company_id=company_id,
                resume_version_id=resume_version_id,
                company_name=company_name.strip(),
                company_website=company_website.strip() if company_website else None,
                job_title=job_title.strip(),
                location=location.strip() if location else None,
                job_type=job_type.strip() if job_type else None,
                application_url=application_url.strip() if application_url else None,
                applied_at=parsed_applied,
                status=norm_status,
                recruiter_name=recruiter_name.strip() if recruiter_name else None,
                recruiter_email=recruiter_email.strip() if recruiter_email else None,
                contact_notes=contact_notes.strip() if contact_notes else None,
                notes=notes.strip() if notes else None,
            )
            session.add(app)
            session.flush()

            session.add(
                ApplicationStatusHistory(
                    application_id=app.id,
                    from_status=None,
                    to_status=norm_status,
                    reason="Application created",
                    changed_at=now,
                )
            )
            session.add(
                ApplicationEvent(
                    application_id=app.id,
                    event_type="application_created",
                    description=f"Created from saved job_id={job_id}" if job_id else "Manual application added",
                    notes=f"resume_version_id={resume_version_id}" if resume_version_id else None,
                    event_at=now,
                )
            )
            session.flush()
            loaded = self._load_detail(session, app.id, user.id)
            return _serialize_app_detail(loaded)

    def _load_detail(self, session: Session, application_id: int, user_id: int) -> Application:
        app = session.scalar(
            select(Application)
            .options(
                joinedload(Application.status_history),
                joinedload(Application.events),
                joinedload(Application.interviews),
                joinedload(Application.follow_ups),
            )
            .where(Application.id == application_id, Application.user_id == user_id)
        )
        if app is None:
            raise ValueError(f"Application id={application_id} not found.")
        return app

    def get_application_details(self, application_id: int, user_id: int | None = None) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            return _serialize_app_detail(self._load_detail(session, application_id, user.id))

    def list_applications(
        self,
        *,
        status: str | None = None,
        company: str | None = None,
        job_title: str | None = None,
        location: str | None = None,
        job_type: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        sort_by: str = "updated_at",
        limit: int = 50,
        user_id: int | None = None,
    ) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            stmt = (
                select(Application)
                .options(joinedload(Application.interviews), joinedload(Application.follow_ups))
                .where(Application.user_id == user.id)
            )
            if status:
                stmt = stmt.where(Application.status == status.strip().lower())
            if company:
                stmt = stmt.where(Application.company_name.ilike(f"%{company.strip()}%"))
            if job_title:
                stmt = stmt.where(Application.job_title.ilike(f"%{job_title.strip()}%"))
            if location:
                stmt = stmt.where(Application.location.ilike(f"%{location.strip()}%"))
            if job_type:
                stmt = stmt.where(Application.job_type == job_type.strip().lower())
            if date_from:
                dt_from = _parse_dt(date_from)
                stmt = stmt.where(or_(Application.applied_at >= dt_from, Application.created_at >= dt_from))
            if date_to:
                dt_to = _parse_dt(date_to)
                stmt = stmt.where(or_(Application.applied_at <= dt_to, Application.created_at <= dt_to))

            sort_map = {
                "updated_at": desc(Application.updated_at),
                "applied_at": desc(Application.applied_at),
                "company": Application.company_name.asc(),
                "status": Application.status.asc(),
            }
            stmt = stmt.order_by(sort_map.get(sort_by, desc(Application.updated_at))).limit(min(max(limit, 1), 200))
            apps = session.scalars(stmt).unique().all()
            out = [_serialize_app_summary(a) for a in apps]
            if sort_by == "interview_date":
                out.sort(key=lambda a: (a["next_interview_at"] is None, a["next_interview_at"] or ""))
            return out

    def update_status(
        self,
        application_id: int,
        new_status: str,
        *,
        reason: str | None = None,
        force: bool = False,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        target = new_status.strip().lower()
        if target not in _VALID_STATUSES:
            raise ValueError(f"Invalid status '{new_status}'. Allowed: {sorted(_VALID_STATUSES)}")

        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            app = self._load_detail(session, application_id, user.id)
            prev = app.status
            if prev == target:
                return _serialize_app_detail(app)

            if not force and target not in _ALLOWED_TRANSITIONS.get(prev, set()):
                raise ValueError(
                    f"Transition '{prev}' -> '{target}' is not in default lifecycle rules. "
                    f"Allowed from '{prev}': {sorted(_ALLOWED_TRANSITIONS.get(prev, set()))}. "
                    "Pass force=True only for deliberate manual correction."
                )

            now = utc_now()
            app.status = target
            app.updated_at = now
            if target == "applied" and app.applied_at is None:
                app.applied_at = now
            if target in {"offer", "accepted", "rejected", "withdrawn"}:
                app.outcome_updated_at = now

            session.add(
                ApplicationStatusHistory(
                    application_id=app.id,
                    from_status=prev,
                    to_status=target,
                    reason=reason.strip() if reason else None,
                    changed_at=now,
                )
            )
            session.add(
                ApplicationEvent(
                    application_id=app.id,
                    event_type="status_changed",
                    description=f"Status changed: {prev} -> {target}",
                    notes=reason.strip() if reason else None,
                    event_at=now,
                )
            )
            session.flush()
            return _serialize_app_detail(self._load_detail(session, app.id, user.id))

    def add_event(
        self,
        application_id: int,
        event_type: str,
        *,
        description: str | None = None,
        notes: str | None = None,
        event_at: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            app = self._load_detail(session, application_id, user.id)
            evt = ApplicationEvent(
                application_id=app.id,
                event_type=event_type.strip().lower(),
                description=description.strip() if description else None,
                notes=notes.strip() if notes else None,
                event_at=_parse_dt(event_at) or utc_now(),
            )
            session.add(evt)
            app.updated_at = utc_now()
            session.flush()
            return {
                "event_id": evt.id,
                "application_id": app.id,
                "event_type": evt.event_type,
                "description": evt.description,
                "event_at": evt.event_at.isoformat(),
            }

    def add_or_update_interview(
        self,
        application_id: int,
        *,
        interview_id: int | None = None,
        round_number: int | None = None,
        interview_type: str = "general",
        scheduled_at: str | None = None,
        location_or_link: str | None = None,
        interviewer_info: str | None = None,
        prep_notes: str | None = None,
        questions_asked: str | None = None,
        outcome: str = "pending",
        follow_up_notes: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        norm_outcome = outcome.strip().lower()
        if norm_outcome not in _VALID_OUTCOMES:
            raise ValueError(f"Invalid interview outcome '{outcome}'. Allowed: {sorted(_VALID_OUTCOMES)}")

        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            app = self._load_detail(session, application_id, user.id)

            if interview_id is not None:
                interview = session.scalar(
                    select(Interview).where(Interview.id == interview_id, Interview.application_id == app.id)
                )
                if interview is None:
                    raise ValueError(f"Interview id={interview_id} not found for application_id={application_id}.")
                if round_number is not None:
                    interview.round_number = round_number
                if interview_type:
                    interview.interview_type = interview_type.strip().lower()
                if scheduled_at is not None:
                    interview.scheduled_at = _parse_dt(scheduled_at)
                if location_or_link is not None:
                    interview.location_or_link = location_or_link.strip()
                if interviewer_info is not None:
                    interview.interviewer_info = interviewer_info.strip()
                if prep_notes is not None:
                    interview.prep_notes = prep_notes.strip()
                if questions_asked is not None:
                    interview.questions_asked = questions_asked.strip()
                interview.outcome = norm_outcome
                if follow_up_notes is not None:
                    interview.follow_up_notes = follow_up_notes.strip()
                action = "updated"
            else:
                next_round = round_number or (max((i.round_number for i in app.interviews), default=0) + 1)
                interview = Interview(
                    application_id=app.id,
                    round_number=next_round,
                    interview_type=interview_type.strip().lower(),
                    scheduled_at=_parse_dt(scheduled_at),
                    location_or_link=location_or_link.strip() if location_or_link else None,
                    interviewer_info=interviewer_info.strip() if interviewer_info else None,
                    prep_notes=prep_notes.strip() if prep_notes else None,
                    questions_asked=questions_asked.strip() if questions_asked else None,
                    outcome=norm_outcome,
                    follow_up_notes=follow_up_notes.strip() if follow_up_notes else None,
                )
                session.add(interview)
                session.add(
                    ApplicationEvent(
                        application_id=app.id,
                        event_type="interview_scheduled",
                        description=f"Round {next_round} ({interview.interview_type}) added",
                        event_at=utc_now(),
                    )
                )
                action = "created"

            app.updated_at = utc_now()
            session.flush()
            return {
                "action": action,
                "interview_id": interview.id,
                "application_id": app.id,
                "round_number": interview.round_number,
                "interview_type": interview.interview_type,
                "scheduled_at": interview.scheduled_at.isoformat() if interview.scheduled_at else None,
                "outcome": interview.outcome,
            }

    def add_or_update_follow_up(
        self,
        application_id: int,
        *,
        follow_up_id: int | None = None,
        follow_up_date: str | None = None,
        follow_up_type: str = "email",
        company_contact: str | None = None,
        notes: str | None = None,
        next_follow_up_date: str | None = None,
        is_completed: bool | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            app = self._load_detail(session, application_id, user.id)

            if follow_up_id is not None:
                fu = session.scalar(
                    select(FollowUp).where(FollowUp.id == follow_up_id, FollowUp.application_id == app.id)
                )
                if fu is None:
                    raise ValueError(f"Follow-up id={follow_up_id} not found for application_id={application_id}.")
                if follow_up_date is not None:
                    dt = _parse_dt(follow_up_date)
                    if dt:
                        fu.follow_up_date = dt
                if company_contact is not None:
                    fu.company_contact = company_contact.strip()
                if notes is not None:
                    fu.notes = notes.strip()
                if next_follow_up_date is not None:
                    fu.next_follow_up_date = _parse_dt(next_follow_up_date)
                if is_completed is not None:
                    fu.is_completed = is_completed
                    fu.completed_at = utc_now() if is_completed else None
                action = "updated"
            else:
                if not follow_up_date:
                    raise ValueError("follow_up_date (ISO format) is required when creating a follow-up.")
                fu = FollowUp(
                    application_id=app.id,
                    follow_up_date=_parse_dt(follow_up_date) or utc_now(),
                    follow_up_type=follow_up_type.strip().lower(),
                    company_contact=company_contact.strip() if company_contact else None,
                    notes=notes.strip() if notes else None,
                    next_follow_up_date=_parse_dt(next_follow_up_date),
                    is_completed=bool(is_completed) if is_completed is not None else False,
                )
                session.add(fu)
                session.add(
                    ApplicationEvent(
                        application_id=app.id,
                        event_type="follow_up_added",
                        description=f"Follow-up ({fu.follow_up_type}) recorded for {fu.follow_up_date.date()}",
                        event_at=utc_now(),
                    )
                )
                action = "created"

            app.updated_at = utc_now()
            session.flush()
            return {
                "action": action,
                "follow_up_id": fu.id,
                "application_id": app.id,
                "follow_up_date": fu.follow_up_date.isoformat(),
                "is_completed": fu.is_completed,
                "reminders_active": False,
                "note": "Saved for tracking; automated notifications are planned for Phase 4.",
            }

    def get_dashboard(self, user_id: int | None = None) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            user = _get_user(session, user_id)
            apps = (
                session.scalars(
                    select(Application)
                    .options(joinedload(Application.interviews), joinedload(Application.follow_ups))
                    .where(Application.user_id == user.id)
                )
                .unique()
                .all()
            )
            by_status: dict[str, int] = {}
            interviews_scheduled = 0
            pending_follow_ups = 0
            for app in apps:
                by_status[app.status] = by_status.get(app.status, 0) + 1
                interviews_scheduled += sum(1 for i in app.interviews if i.outcome == "pending")
                pending_follow_ups += sum(1 for f in app.follow_ups if not f.is_completed)

            return {
                "total_applications": len(apps),
                "in_progress": sum(by_status.get(s, 0) for s in _IN_PROGRESS_STATUSES),
                "interviews_scheduled": interviews_scheduled,
                "offers_received": by_status.get("offer", 0),
                "accepted_offers": by_status.get("accepted", 0),
                "rejections": by_status.get("rejected", 0),
                "withdrawn": by_status.get("withdrawn", 0),
                "awaiting_response": by_status.get("applied", 0) + by_status.get("no_response", 0),
                "pending_follow_ups": pending_follow_ups,
                "by_status": by_status,
                "note": "Pending and 'no_response' applications are NEVER counted as rejections.",
            }
