"""Migration tests: the schema upgrades, downgrades, matches the models, and enforces its rules."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy.engine import Connection, Engine

from nexops.db.models import Base

pytestmark = pytest.mark.db

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


@pytest.fixture
def migrated(database_url: str, engine: Engine) -> Iterator[Engine]:
    cfg = _alembic_config(database_url)
    command.upgrade(cfg, "head")
    yield engine
    command.downgrade(cfg, "base")


def test_upgrade_downgrade_upgrade_round_trip(database_url: str, engine: Engine) -> None:
    cfg = _alembic_config(database_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    with engine.connect() as conn:
        tables = set(sa.inspect(conn).get_table_names())
    assert tables <= {"alembic_version"}, f"tables left after downgrade: {tables}"
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")


def test_models_match_migrations(migrated: Engine) -> None:
    with migrated.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models and migrations differ: {diff}"


def test_pgvector_extension_and_hnsw_indexes(migrated: Engine) -> None:
    with migrated.connect() as conn:
        ext = conn.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname='vector'")).scalar()
        indexes = set(
            conn.execute(
                sa.text("SELECT indexname FROM pg_indexes WHERE indexdef ILIKE '%USING hnsw%'")
            ).scalars()
        )
    assert ext == 1
    assert {"ix_kb_chunks_embedding_hnsw", "ix_ticket_embeddings_hnsw"} <= indexes


def test_every_business_table_has_tenant_id(migrated: Engine) -> None:
    global_tables = {
        "tenants",
        "permissions",
        "role_permissions",
        "user_roles",
        "assignment_group_members",
        "prompt_versions",
        "model_versions",
        "alembic_version",
        # Byte copies of stored files, addressed by storage key. Access is checked on the owning
        # row (attachment, KB document, model version), which carries the tenant.
        "stored_blobs",
    }
    with migrated.connect() as conn:
        insp = sa.inspect(conn)
        missing = [
            t
            for t in insp.get_table_names()
            if t not in global_tables
            and "tenant_id" not in {c["name"] for c in insp.get_columns(t)}
        ]
    assert missing == []


# --- rules enforced by the database itself -------------------------------------------------


def _seed_tenant_and_users(conn: Connection) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    tenant, alice, bob = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    conn.execute(
        sa.text(
            "INSERT INTO tenants (id, name, slug, is_active) VALUES (:id, 'Acme', :slug, true)"
        ),
        {"id": tenant, "slug": f"acme-{tenant.hex[:8]}"},
    )
    for uid, email in ((alice, "alice@example.com"), (bob, "bob@example.com")):
        conn.execute(
            sa.text(
                "INSERT INTO users (id, tenant_id, email, full_name, status, failed_login_count) "
                "VALUES (:id, :t, :e, 'Test User', 'active', 0)"
            ),
            {"id": uid, "t": tenant, "e": email},
        )
    return tenant, alice, bob


def test_audit_log_is_append_only(migrated: Engine) -> None:
    with migrated.begin() as conn:
        tenant, alice, _ = _seed_tenant_and_users(conn)
        conn.execute(
            sa.text(
                "INSERT INTO audit_logs (id, tenant_id, actor_id, actor_type, action, entity_type, "
                "created_at) VALUES (:id, :t, :a, 'user', 'ticket.create', 'ticket', now())"
            ),
            {"id": uuid.uuid4(), "t": tenant, "a": alice},
        )
    for statement in ("UPDATE audit_logs SET action = 'tampered'", "DELETE FROM audit_logs"):
        with pytest.raises(sa.exc.DBAPIError, match="append-only"), migrated.begin() as conn:
            conn.execute(sa.text(statement))


def _seed_workflow(conn: Connection, tenant: uuid.UUID) -> uuid.UUID:
    wf = uuid.uuid4()
    conn.execute(
        sa.text(
            "INSERT INTO automation_workflows (id, tenant_id, key, name, description, risk_level, "
            "params_schema, requires_approval, required_permission, integration_key, enabled) "
            "VALUES (:id, :t, 'restart_service', 'Restart service', 'x', 'medium', '{}', true, "
            "'automation.request', 'simulated_env', true)"
        ),
        {"id": wf, "t": tenant},
    )
    return wf


def test_requester_cannot_approve_own_request(migrated: Engine) -> None:
    with migrated.begin() as conn:
        tenant, alice, _ = _seed_tenant_and_users(conn)
        wf = _seed_workflow(conn, tenant)
    with pytest.raises(sa.exc.IntegrityError, match="no_self_approval"), migrated.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO approval_requests (id, tenant_id, workflow_id, requested_by_id, "
                "requested_via, params, justification, status, approver_id, decided_at, "
                "expires_at, idempotency_key) VALUES (:id, :t, :w, :a, 'user', '{}', 'why', "
                "'approved', :a, now(), now() + interval '1 day', :k)"
            ),
            {"id": uuid.uuid4(), "t": tenant, "w": wf, "a": alice, "k": uuid.uuid4().hex},
        )


def test_approved_request_must_record_approver(migrated: Engine) -> None:
    with migrated.begin() as conn:
        tenant, alice, _ = _seed_tenant_and_users(conn)
        wf = _seed_workflow(conn, tenant)
    with pytest.raises(sa.exc.IntegrityError, match="decision_recorded"), migrated.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO approval_requests (id, tenant_id, workflow_id, requested_by_id, "
                "requested_via, params, justification, status, expires_at, idempotency_key) "
                "VALUES (:id, :t, :w, :a, 'user', '{}', 'why', 'approved', "
                "now() + interval '1 day', :k)"
            ),
            {"id": uuid.uuid4(), "t": tenant, "w": wf, "a": alice, "k": uuid.uuid4().hex},
        )


def test_ticket_check_constraints_reject_invalid_values(migrated: Engine) -> None:
    with migrated.begin() as conn:
        tenant, alice, _ = _seed_tenant_and_users(conn)
    with (
        pytest.raises(sa.exc.IntegrityError, match="ck_tickets_priority"),
        migrated.begin() as conn,
    ):
        conn.execute(
            sa.text(
                "INSERT INTO tickets (id, tenant_id, title, description, status, priority, "
                "severity, source, requester_id, sla_paused_seconds, sla_breached, "
                "escalation_level, is_synthetic) VALUES (:id, :t, 'x', 'y', 'new', 'P9', "
                "'low', 'portal', :a, 0, false, 0, false)"
            ),
            {"id": uuid.uuid4(), "t": tenant, "a": alice},
        )


def test_kb_chunk_full_text_vector_is_generated(migrated: Engine) -> None:
    with migrated.begin() as conn:
        tenant, _alice, _ = _seed_tenant_and_users(conn)
        article = uuid.uuid4()
        conn.execute(
            sa.text(
                "INSERT INTO kb_articles (id, tenant_id, title, status, visibility, is_synthetic) "
                "VALUES (:id, :t, 'VPN guide', 'published', 'all', false)"
            ),
            {"id": article, "t": tenant},
        )
        conn.execute(
            sa.text(
                "INSERT INTO kb_chunks (id, tenant_id, article_id, chunk_index, content, "
                "token_count, meta, injection_flagged) VALUES (:id, :t, :a, 0, "
                "'Reconnect the VPN client after restarting the laptop', 9, '{}', false)"
            ),
            {"id": uuid.uuid4(), "t": tenant, "a": article},
        )
        hit = conn.execute(
            sa.text("SELECT count(*) FROM kb_chunks WHERE search_vector @@ plainto_tsquery('vpn')")
        ).scalar()
    assert hit == 1
