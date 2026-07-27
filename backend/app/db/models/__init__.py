"""Import every model here so Alembic sees the full metadata."""

from app.db.models.interview import EvalLabel, Interview, Report, Score, Turn
from app.db.models.llm_call import LLMCall
from app.db.models.project import Claim, Project, Resume
from app.db.models.repo import CodeChunk, CodeEdge, CodeNode, Repo, RepoJob, SummaryCache
from app.db.models.user import RefreshToken, Role, User

__all__ = [
    "Claim",
    "CodeChunk",
    "CodeEdge",
    "CodeNode",
    "EvalLabel",
    "Interview",
    "LLMCall",
    "Project",
    "RefreshToken",
    "Repo",
    "RepoJob",
    "Report",
    "Resume",
    "Role",
    "Score",
    "SummaryCache",
    "Turn",
    "User",
]
