# CareerRadar

AI-Powered Job Hunting, Career Intelligence, Resume Analysis & Application Management MCP Server (FastMCP + SQLAlchemy + Alembic + SQLite WAL).

## Roadmap & Current Status

| Phase | Status | Scope |
| :--- | :--- | :--- |
| **Phase 1 — Foundation & Discovery** | ✅ Implemented & Live-Tested | 5 legitimate connectors (`Remotive`, `Arbeitnow`, `Greenhouse`, `Lever`, `JSearch v5`), cross-platform dedup, `change_hash` deltas, public contact parser |
| **Phase 2A — AI Skills Profile & Matching** | ✅ Implemented & Tested | 9 AI/traditional skill domains (proficiency unset by default), alias dedup, honest matching, dual-mode Market Intelligence |
| **Phase 2 Hardening — Milestone 1** | ✅ Implemented & Migrated | Alembic versioned migrations (`0001`–`0004`), DB `CHECK` constraints, SQLite backup & WAL/FK safety |
| **Phase 2 Hardening — Milestones 2–6** | ⏳ Pending | `cache_ttl_minutes`/`force_refresh`, stale expiry, `remove_skill`/`clear_proficiency`, Matching v2 required/preferred weights, `compare_opportunities`, Market v2 segments/deltas |
| **Phase 3A — Resume Intelligence** | ✅ Implemented & Tested | Secure PDF/DOCX uploads (`pypdf`, `python-docx`), immutable versioning, extraction + manual corrections, fresher-safe & job-specific analysis, soft-delete |
| **Phase 3B — Application CRM** | ✅ Implemented & Tested | 12-status lifecycle, duplicate prevention, immutable history, timeline events, multi-round interviews, follow-ups, CRM dashboard |
| **Phase 3C — Career Analytics** | ✅ Implemented & Tested | Mature-denominator conversion rates, resume correlations, skill gaps, role readiness, market progress, evidence-backed recommendations |
| **Phase 4 — Automation & Daily Briefing** | ⏳ Planned | Separate background scheduler (APScheduler), delta-only Daily Career Briefing, alerts, reminders, monthly reports |

## Setup (Windows 11 PowerShell)

```powershell
cd C:\Users\mradi\.gemini\antigravity\scratch\CareerRadar
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
# Add optional RAPIDAPI_KEY in .env for JSearch v5 (LinkedIn/Indeed/Glassdoor index)
.\.venv\Scripts\python.exe -m alembic -c alembic.ini upgrade head
```

## Verify

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe tests\smoke_mcp.py
```

## MCP Tools (34 Total)

- **Discovery (5):** `search_jobs`, `get_job_details`, `filter_saved_jobs`, `list_job_sources`, `extract_public_contacts`
- **Profile, Matching & Market (6):** `get_user_profile`, `update_user_profile`, `upsert_user_skill`, `evaluate_job_match`, `match_saved_jobs`, `analyze_market_skills`
- **Resume Intelligence (9):** `upload_resume`, `list_resumes`, `get_resume_details`, `update_resume_metadata`, `correct_resume_extraction`, `compare_resume_versions`, `analyze_resume`, `analyze_resume_for_job`, `delete_resume`
- **Application CRM (8):** `create_application`, `list_applications`, `get_application_details`, `update_application_status`, `add_application_event`, `manage_interview`, `manage_follow_up`, `get_application_dashboard`
- **Career Analytics (6):** `get_application_analytics`, `get_resume_analytics`, `get_skill_gap_analysis`, `get_role_readiness`, `get_market_career_progress`, `get_career_recommendations`

## Key Design & Safety Rules

- **No unauthorized scraping** or automatic applications/emails.
- **No fabricated data:** unconfirmed skills stay `NULL` and are excluded from `verified_match_score`.
- **Distinct scores:** `resume_content_fit_score` is never merged with `JobMatch.verified_match_score`.
- **Honest analytics:** pending/`no_response` applications are never counted as rejections; sample sizes and limitations are always reported.
- **Document security:** `.pdf`/`.docx` only, MIME + magic-byte validation, 5 MB limit, DOCX zip-bomb ceiling, UUID filenames under gitignored `data/resumes/`, zero PII logging.

## Known Limitations

- LinkedIn, Naukri.com, Indeed, and Wellfound lack public search APIs; discovery relies on JSearch v5 + Remotive/Arbeitnow/Greenhouse/Lever.
- Scanned/image-only PDFs have no OCR (`parsing_status="partial"`).
- Automated follow-up reminders and scheduled briefings await Phase 4.
- Small local job/application samples yield `low` confidence; avoid treating trends or resume correlations as causal.
