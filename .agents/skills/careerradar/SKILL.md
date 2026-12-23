---
name: careerradar
description: >-
  Workflow playbook for LinkedIn/multi-board job discovery, skill matching,
  resume tailoring, and application CRM using CareerRadar and job-search MCP tools.
  Use when searching jobs, analyzing resumes, tracking applications, or keeping
  Render deployment storage lean.
---

# CareerRadar & Job Search Workflow

Keep **data, APIs, and persistence** in the MCP server, and handle **workflow orchestration, reasoning, and user guidance** here.

## Storage-Lean Rules (for Render Free Tier)
1. **Check local DB before searching:** Call `filter_saved_jobs` before `search_jobs` so you do not re-fetch or bloat SQLite with duplicate listings.
2. **Avoid redundant resume uploads:** Always call `list_resumes` first. Only call `upload_resume` for a genuinely new file or version, and soft-delete obsolete drafts with `delete_resume`.
3. **Prefer `job-search-mcp` for quick one-off exports:** When the user only wants a fast LinkedIn/JSearch lookup + CSV export without saving to CareerRadar's database, use `job-search` (`search_jobs` -> `export_jobs_to_csv`).

## Standard Job-Hunting Workflow

### 1. Discovery
- Use `list_job_sources` to confirm available connectors (`JSearch v5` for LinkedIn/Indeed/Glassdoor, plus `Remotive`, `Arbeitnow`, `Greenhouse`, `Lever`).
- Run `search_jobs` with focused queries and reasonable page limits.
- Use `get_job_details` only for shortlisted roles, and `extract_public_contacts` to pull publicly listed emails/phones/URLs from descriptions.

### 2. Profile & Honest Matching
- Call `get_user_profile` first; update preferences with `update_user_profile`.
- Only set or update skill proficiency via `upsert_user_skill` when the user explicitly confirms their level—never fabricate unverified skills.
- Run `evaluate_job_match` or `match_saved_jobs` to rank opportunities, and `analyze_market_skills` for demand trends.

### 3. Resume Intelligence
- Check `list_resumes` / `get_resume_details` before uploading.
- Use `correct_resume_extraction` if PDF/DOCX parsing missed fields.
- Run `analyze_resume` for general feedback, `analyze_resume_for_job` for role-specific tailoring, and `compare_resume_versions` when iterating.
- Keep `resume_content_fit_score` and `verified_match_score` distinct when reporting to the user.

### 4. Application CRM & Analytics
- Prevent duplicates by checking `list_applications` before `create_application`.
- Track progress with `update_application_status`, `add_application_event`, `manage_interview`, `manage_follow_up`, and `get_application_dashboard`.
- Use `get_application_analytics`, `get_resume_analytics`, `get_skill_gap_analysis`, `get_role_readiness`, `get_market_career_progress`, and `get_career_recommendations` for insights—always state sample sizes and low-confidence caveats when data is small.

## Guardrails
- Always preserve source URLs and retrieval dates.
- Never submit job applications or contact recruiters/HR without explicit user approval.
