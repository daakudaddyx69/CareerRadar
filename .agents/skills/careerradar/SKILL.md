---
name: careerradar
description: >-
  Workflow playbook for LinkedIn/multi-board job discovery, skill matching,
  resume tailoring, and application CRM using CareerRadar and job-search MCP tools.
  Use when searching jobs, analyzing resumes, tracking applications, or keeping
  Render deployment storage and RapidAPI quota lean.
---

# CareerRadar & Job Search Workflow

Keep **data, APIs, and persistence** in the MCP server, and handle **workflow orchestration, reasoning, and user guidance** here.

## Storage & Quota-Lean Rules (Render Free Tier + JSearch 200 req/month)
1. **Local DB first (`0` API calls):** Always call `filter_saved_jobs` or `match_saved_jobs` before calling `search_jobs`, so repeated browsing does not re-fetch or bloat SQLite.
2. **Unlimited-first default (bypass JSearch by default):** When calling `search_jobs`, default to `sources=["remotive", "arbeitnow", "greenhouse", "lever"]`. These 4 connectors are free and unlimited.
3. **JSearch budget guard (200/month ≈ 5–6/day):** Only include `jsearch` when the user explicitly asks for LinkedIn/Indeed/Glassdoor or when unlimited connectors return too few matches. Always keep `num_pages=1`, use `date_posted` (`today`, `3days`, or `week`) plus `country` (default `in`), and only call `get_job_details` on shortlisted roles.
4. **Scaling to 100+ companies/day:** High-volume daily browsing should rely on `target_companies.json` (`greenhouse` + `lever` boards) + `remotive` + `arbeitnow` + local DB cache (`filter_saved_jobs`), not JSearch.
5. **Avoid redundant resume uploads:** Always call `list_resumes` first. Only call `upload_resume` for a genuinely new file or version, and soft-delete obsolete drafts with `delete_resume`.
6. **Quick one-off lookups:** When the user only wants a fast lookup + CSV export without saving to CareerRadar's DB, use `job-search` (`search_jobs`, `find_company_emails`, `export_jobs_to_csv`).

## Standard Job-Hunting Workflow

### 1. Discovery
- Use `list_job_sources` to confirm available connectors (`Remotive`, `Arbeitnow`, `Greenhouse`, `Lever`, `JSearch v5`).
- Run `search_jobs` with focused queries, `num_pages=1`, and unlimited sources first.
- Use `get_job_details` only for shortlisted roles, and `extract_public_contacts` to pull publicly listed emails/phones/URLs from descriptions (or `find_company_emails` via `job-search` for domain HR contacts).

### 2. Profile & Honest Matching
- Call `get_user_profile` first; update preferences with `update_user_profile`.
- Only set or update skill proficiency via `upsert_user_skill` when the user explicitly confirms their level—never fabricate unverified skills.
- Run `evaluate_job_match` or `match_saved_jobs` to rank opportunities, and `analyze_market_skills` for demand trends.

### 3. Resume Intelligence
- Check `list_resumes` / `get_resume_details` before uploading.
- Use `update_resume_metadata` to keep version labels/notes organized, and `correct_resume_extraction` if PDF/DOCX parsing missed fields.
- Run `analyze_resume` for general feedback, `analyze_resume_for_job` for role-specific tailoring, and `compare_resume_versions` when iterating.
- Keep `resume_content_fit_score` and `verified_match_score` distinct when reporting to the user.

### 4. Application CRM & Analytics
- Prevent duplicates by checking `list_applications` before `create_application`.
- Inspect full history with `get_application_details` and track progress via `update_application_status`, `add_application_event`, `manage_interview`, `manage_follow_up`, and `get_application_dashboard`.
- Use `get_application_analytics`, `get_resume_analytics`, `get_skill_gap_analysis`, `get_role_readiness`, `get_market_career_progress`, and `get_career_recommendations` for insights—always state sample sizes and low-confidence caveats when data is small.

## Guardrails
- Always preserve source URLs and retrieval dates.
- Never submit job applications or contact recruiters/HR without explicit user approval.
