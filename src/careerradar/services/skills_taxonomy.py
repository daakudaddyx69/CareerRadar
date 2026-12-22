"""Canonical skill & emerging-role taxonomy (traditional + AI domains).

Shared by profile seeding, job matching, and independent market intelligence.
"""

from __future__ import annotations

import re
from typing import Any

# The 9 core skill domains requested for the user's profile (all seeded with unset proficiency).
USER_PROFILE_SKILL_DOMAINS: list[dict[str, Any]] = [
    {
        "name": "Generative AI",
        "category": "ai_genai",
        "domain_label": "Generative AI",
        "is_ai_skill": True,
        "aliases": [
            "gen ai", "genai", "generative ai", "llm", "llms", "large language model",
            "large language models", "gpt", "gemini", "claude", "rag",
            "retrieval augmented generation", "prompt engineering", "fine-tuning", "openai api",
        ],
    },
    {
        "name": "Agentic AI and AI Agents",
        "category": "ai_agentic",
        "domain_label": "Agentic AI and AI Agents",
        "is_ai_skill": True,
        "aliases": [
            "agentic ai", "ai agent", "ai agents", "autonomous agents", "multi-agent",
            "multi agent", "tool calling", "function calling", "agent framework",
            "langgraph", "crewai", "autogen",
        ],
    },
    {
        "name": "MCP Development and Integrations",
        "category": "ai_mcp",
        "domain_label": "MCP Development and Integrations",
        "is_ai_skill": True,
        "aliases": [
            "mcp", "model context protocol", "fastmcp", "mcp server", "mcp servers",
            "mcp integration", "mcp integrations", "mcp developer",
        ],
    },
    {
        "name": "AI Orchestration and Automation",
        "category": "ai_orchestration",
        "domain_label": "AI Orchestration and Automation",
        "is_ai_skill": True,
        "aliases": [
            "ai orchestration", "ai automation", "workflow automation", "ai workflow",
            "langchain", "llamaindex", "n8n", "zapier", "make.com", "agent orchestration",
        ],
    },
    {
        "name": "AI Development and Configuration",
        "category": "ai_dev_config",
        "domain_label": "AI Development and Configuration",
        "is_ai_skill": True,
        "aliases": [
            "ai development", "ai engineering", "llmops", "ai configuration",
            "vector database", "vector db", "embeddings", "ai evaluation", "guardrails",
        ],
    },
    {
        "name": "Python",
        "category": "programming",
        "domain_label": "Python",
        "is_ai_skill": False,
        "aliases": ["python", "python3", "fastapi", "flask", "django", "pandas", "numpy"],
    },
    {
        "name": "SQL",
        "category": "data_analytics",
        "domain_label": "SQL",
        "is_ai_skill": False,
        "aliases": ["sql", "mysql", "postgresql", "postgres", "sqlite", "tsql", "t-sql", "pl/sql"],
    },
    {
        "name": "Microsoft Excel",
        "category": "data_analytics",
        "domain_label": "Microsoft Excel",
        "is_ai_skill": False,
        "aliases": ["microsoft excel", "ms excel", "excel", "pivot tables", "vlookup", "xlookup", "power query"],
    },
    {
        "name": "Power BI",
        "category": "bi_reporting",
        "domain_label": "Power BI",
        "is_ai_skill": False,
        "aliases": ["power bi", "powerbi", "dax", "power bi service", "power bi desktop"],
    },
]

# Additional market-only skills tracked independently of the user's profile.
EXTRA_MARKET_SKILLS: list[dict[str, Any]] = [
    {"name": "Machine Learning", "category": "ai_ml", "is_ai_skill": True, "aliases": ["machine learning", "ml", "scikit-learn", "xgboost"]},
    {"name": "Deep Learning", "category": "ai_ml", "is_ai_skill": True, "aliases": ["deep learning", "pytorch", "tensorflow", "keras"]},
    {"name": "Tableau", "category": "bi_reporting", "is_ai_skill": False, "aliases": ["tableau"]},
    {"name": "TypeScript", "category": "programming", "is_ai_skill": False, "aliases": ["typescript", "ts"]},
    {"name": "JavaScript", "category": "programming", "is_ai_skill": False, "aliases": ["javascript", "node.js", "nodejs", "react"]},
    {"name": "Java", "category": "programming", "is_ai_skill": False, "aliases": ["java", "spring boot"]},
    {"name": "Docker", "category": "devops_cloud", "is_ai_skill": False, "aliases": ["docker", "containerization"]},
    {"name": "Kubernetes", "category": "devops_cloud", "is_ai_skill": False, "aliases": ["kubernetes", "k8s"]},
    {"name": "AWS", "category": "devops_cloud", "is_ai_skill": False, "aliases": ["aws", "amazon web services", "bedrock"]},
    {"name": "Azure", "category": "devops_cloud", "is_ai_skill": False, "aliases": ["azure", "azure openai"]},
    {"name": "GCP", "category": "devops_cloud", "is_ai_skill": False, "aliases": ["gcp", "google cloud", "vertex ai"]},
    {"name": "Git", "category": "engineering", "is_ai_skill": False, "aliases": ["git", "github", "gitlab"]},
    {"name": "REST API", "category": "engineering", "is_ai_skill": False, "aliases": ["rest api", "restful", "apis", "graphql"]},
    {"name": "dbt", "category": "data_analytics", "is_ai_skill": False, "aliases": ["dbt"]},
    {"name": "Apache Spark", "category": "data_analytics", "is_ai_skill": False, "aliases": ["apache spark", "pyspark", "spark"]},
    {"name": "Snowflake", "category": "data_analytics", "is_ai_skill": False, "aliases": ["snowflake"]},
    {"name": "Databricks", "category": "data_analytics", "is_ai_skill": False, "aliases": ["databricks"]},
    {"name": "Airflow", "category": "data_analytics", "is_ai_skill": False, "aliases": ["airflow", "apache airflow"]},
]

# Suggested target roles (stored as hints, never restricting discovery or market research).
DEFAULT_PREFERRED_ROLES: list[str] = [
    "Data Analyst",
    "Business Analyst",
    "Python Developer",
    "AI/ML Intern",
    "GenAI Developer",
    "AI Automation Specialist",
    "AI Agent Developer",
    "MCP Developer",
    "AI Workflow Automation Specialist",
]

# Role-family detection patterns (broader than user's preferred roles for independent tracking).
ROLE_FAMILY_PATTERNS: list[tuple[str, str]] = [
    ("MCP Developer", r"\b(mcp|model context protocol)\b"),
    ("AI Agent Developer", r"\b(ai agent|agentic ai|multi[\s\-]?agent)\b"),
    ("AI Workflow Automation Specialist", r"\b(ai workflow|workflow automation|ai automation)\b"),
    ("GenAI Developer", r"\b(gen\s?ai|generative ai|llm engineer|llm developer|forward deployed ai)\b"),
    ("AI/ML Intern", r"\b(ai|ml|machine learning|gen\s?ai|llm|data science)\b.*\b(interns?|internship|trainee)\b|\b(interns?|internship)\b.*\b(ai|ml|machine learning|gen\s?ai|llm|data science)\b"),
    ("Python Developer Intern", r"\bpython\b.*\b(interns?|internship|trainee)\b|\b(interns?|internship)\b.*\bpython\b"),
    ("Machine Learning Engineer", r"\b(machine learning engineer|ml engineer|mlops)\b"),
    ("Data Engineer", r"\b(data engineer|analytics engineer|etl developer)\b"),
    ("BI Developer", r"\b(bi developer|business intelligence|power bi developer)\b"),
    ("Data Analyst", r"\b(data analyst|decision scientist|data analytics)\b"),
    ("Business Analyst", r"\b(business analyst|product analyst)\b"),
    ("Python Developer", r"\b(python developer|python backend|fastapi|django)\b"),
    ("Full Stack / Software Engineer", r"\b(full[\s\-]?stack|software engineer|backend engineer|rails engineer|developer)\b"),
]

# Market intelligence thematic clusters tracked independently.
INDEPENDENT_AI_CLUSTERS: dict[str, list[str]] = {
    "GenAI": ["Generative AI"],
    "Agentic AI": ["Agentic AI and AI Agents"],
    "AI Orchestration": ["AI Orchestration and Automation"],
    "MCP Ecosystem": ["MCP Development and Integrations"],
    "AI Automation": ["AI Orchestration and Automation", "AI Development and Configuration"],
}


def all_taxonomy_skills() -> list[dict[str, Any]]:
    return [*USER_PROFILE_SKILL_DOMAINS, *EXTRA_MARKET_SKILLS]


def normalize_skill_key(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#./\- ]", " ", name.lower())).strip()


def _alias_matches(haystack: str, alias: str) -> bool:
    escaped = re.escape(alias.lower())
    # Use word boundaries where the alias starts/ends with alphanumeric chars.
    prefix = r"\b" if alias[0].isalnum() else ""
    suffix = r"\b" if alias[-1].isalnum() else ""
    return bool(re.search(f"{prefix}{escaped}{suffix}", haystack))


def extract_skills_from_text(
    text: str, extra_tags: list[str] | None = None
) -> list[dict[str, Any]]:
    """Detect canonical skills from job title/description/tags without fabricating skills."""
    parts = [text or ""]
    if extra_tags:
        parts.extend(extra_tags)
    haystack = " ".join(parts).lower()
    if not haystack.strip():
        return []

    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for skill in all_taxonomy_skills():
        aliases = skill.get("aliases") or [skill["name"]]
        if any(_alias_matches(haystack, alias) for alias in aliases):
            key = skill["name"].lower()
            if key not in seen:
                seen.add(key)
                found.append(
                    {
                        "name": skill["name"],
                        "category": skill["category"],
                        "is_ai_skill": bool(skill.get("is_ai_skill")),
                    }
                )
    return found


def detect_role_family(title: str, description: str = "") -> str:
    combined = f"{title} {description[:500]}"
    for role_label, pattern in ROLE_FAMILY_PATTERNS:
        if re.search(pattern, combined, flags=re.IGNORECASE):
            return role_label
    return "Other"
