# CareerRadar

AI-Powered Job Hunting, Career Intelligence & Market Research MCP Server.

## Build Rule
1. **Phase 1 — Foundation & Core Job Discovery** *(current)*
2. **Phase 2 — Intelligence & Prioritization** (matching, priority levels, side-by-side comparison, recruiter/company intel, dual-mode market & skill engine)
3. **Phase 3 — Career Management** (resume intelligence, Application CRM, analytics)
4. **Phase 4 — Automation & Daily Career Briefing** (background scheduler, delta-only daily briefings, alerts, monthly market reports)

## Quick Setup (Windows 11 PowerShell)

```powershell
cd C:\Users\mradi\.gemini\antigravity\scratch\CareerRadar
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

## Run Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
