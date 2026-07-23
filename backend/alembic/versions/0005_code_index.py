"""code graph, chunks with embeddings, summary cache"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "code_nodes",
        sa.Column("repo_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False),
        sa.Column("authored_share", sa.Float(), nullable=False),
        sa.Column("centrality", sa.Float(), nullable=False),
        sa.Column("hotspot_rank", sa.Integer()),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["repo_id"], ["repos.id"], name=op.f("fk_code_nodes_repo_id_repos"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_nodes")),
    )
    op.create_index(op.f("ix_code_nodes_repo_id_path"), "code_nodes", ["repo_id", "path"])
    op.create_table(
        "code_edges",
        sa.Column("repo_id", sa.Uuid(), nullable=False),
        sa.Column("src_node_id", sa.Uuid(), nullable=False),
        sa.Column("dst_node_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dst_node_id"],
            ["code_nodes.id"],
            name=op.f("fk_code_edges_dst_node_id_code_nodes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["repo_id"], ["repos.id"], name=op.f("fk_code_edges_repo_id_repos"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["src_node_id"],
            ["code_nodes.id"],
            name=op.f("fk_code_edges_src_node_id_code_nodes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_edges")),
    )
    op.create_index(op.f("ix_code_edges_dst_node_id"), "code_edges", ["dst_node_id"])
    op.create_index(op.f("ix_code_edges_repo_id"), "code_edges", ["repo_id"])
    op.create_index(op.f("ix_code_edges_src_node_id"), "code_edges", ["src_node_id"])
    op.create_table(
        "code_chunks",
        sa.Column("repo_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.Uuid()),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("authored_share", sa.Float(), nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("embedding", Vector(768), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["node_id"],
            ["code_nodes.id"],
            name=op.f("fk_code_chunks_node_id_code_nodes"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["repo_id"], ["repos.id"], name=op.f("fk_code_chunks_repo_id_repos"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_chunks")),
    )
    op.create_index(
        "ix_code_chunks_embedding_hnsw",
        "code_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(op.f("ix_code_chunks_node_id"), "code_chunks", ["node_id"])
    op.create_index(op.f("ix_code_chunks_repo_id_path"), "code_chunks", ["repo_id", "path"])
    op.create_table(
        "summary_cache",
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.Integer(), nullable=False),
        sa.Column("model_tier", sa.String(length=16), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_summary_cache")),
        sa.UniqueConstraint(
            "content_hash",
            "prompt_version",
            "model_tier",
            name=op.f("uq_summary_cache_content_hash_prompt_version_model_tier"),
        ),
    )


def downgrade() -> None:
    op.drop_table("summary_cache")
    op.drop_table("code_chunks")
    op.drop_table("code_edges")
    op.drop_table("code_nodes")
