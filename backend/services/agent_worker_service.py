from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from uuid import uuid4

import psycopg2

from backend.config import load_config, resolve_database_config_path
from backend.core.agent_state import (
    CardStatus,
    RepositoryScope,
    RunPhase,
    RunStatus,
    active_card_status_for_phase,
    coerce_repository_scope,
    queued_card_status_for_phase,
    require_card_transition,
    require_resolved_repository_scope,
    require_run_completion_status,
)
from backend.core.agent_worker import (
    AgentLeaseLostError,
    ClaimedRun,
    DeploymentSource,
    ExecutionResult,
    review_execution_allowance,
)
from backend.notifications.notifications import (
    agent_status_notification,
    insert_notification,
)
from backend.services.agent_service import (
    _insert_event,
    _insert_message,
    _row_to_dict,
    _rows_to_dicts,
)


logger = logging.getLogger("remihub.agent_worker_service")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_CONFIG = PROJECT_ROOT / "config" / "config.ini"


class AgentQueueStateError(RuntimeError):
    pass


WORKER_DATABASE_IDENTITIES = {
    "qa": (
        "remihub_qa",
        "remihub_qa_agent_worker",
        "remihub_qa_agent_worker",
    ),
    "production": (
        "remihub",
        "remihub_agent_worker",
        "remihub_agent_worker",
    ),
}


def get_db_conn(*, connect_timeout: int | None = None):
    database_config_path = resolve_database_config_path(DEFAULT_DATABASE_CONFIG)
    config = load_config(str(database_config_path))["Database"]
    connection_options = {"connect_timeout": connect_timeout} if connect_timeout is not None else {}
    return psycopg2.connect(
        user=config["user"],
        password=config["password"],
        host=config["host"],
        port=config["port"],
        database=config["database"],
        **connection_options,
    )


def put_db_conn(conn) -> None:
    conn.close()


def verify_worker_identity(environment: str) -> tuple[str, str, str]:
    normalized_environment = environment.strip().lower()
    try:
        expected = WORKER_DATABASE_IDENTITIES[normalized_environment]
    except KeyError as exc:
        raise ValueError("environment must be qa or production") from exc

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), session_user, current_user;")
            identity = cur.fetchone()

        if identity != expected:
            raise AgentQueueStateError(
                "Agent worker database identity mismatch: "
                f"expected {expected!r}, received {identity!r}"
            )

        return identity
    finally:
        conn.rollback()
        put_db_conn(conn)


def _lease_interval_sql() -> str:
    return "(%s * INTERVAL '1 second')"


def _validate_positive_seconds(value: int, *, field: str) -> int:
    if value < 1:
        raise ValueError(f"{field} must be at least 1")
    return value


def _normalize_deployment_environment(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized not in {"qa", "production"}:
        raise ValueError("deployment_environment must be qa or production")
    return normalized


def _normalized_metadata(value: object) -> dict:
    return dict(value) if isinstance(value, dict) else {}


def _merge_metadata(existing: object, updates: dict | None) -> dict:
    merged = _normalized_metadata(existing)
    merged.update(dict(updates or {}))
    return merged


def _failure_metadata(existing: object) -> dict:
    metadata = _normalized_metadata(existing)
    pipeline = metadata.get("deployment_pipeline")
    if isinstance(pipeline, dict):
        return {"deployment_pipeline": pipeline}
    return {k: metadata[k] for k in ("review_cycle", "review_attempt", "review_findings",
                                     "human_review_handoffs", "review_source", "correction_allowance", "review_executions", "review_execution_allowance", "refresh_base", "eligibility_attempt", "eligibility_correction", "eligibility_source_run_id") if k in metadata}


def _deployment_source_from_row(row: dict) -> DeploymentSource | None:
    values = (
        row.get("deployment_approval_id"),
        row.get("implementation_run_id"),
        row.get("implementation_result_metadata"),
    )
    if not any(value is not None for value in values):
        return None
    if not all(value is not None for value in values):
        raise AgentQueueStateError(
            f"Deployment context is incomplete for run {row['id']}"
        )
    if not isinstance(row["implementation_result_metadata"], dict):
        raise AgentQueueStateError(
            f"Implementation result metadata is invalid for run {row['id']}"
        )
    return DeploymentSource(
        approval_id=row["deployment_approval_id"],
        implementation_run_id=row["implementation_run_id"],
        implementation_result_metadata=row["implementation_result_metadata"],
    )


def _claimed_run_from_row(row: dict, messages: list[dict]) -> ClaimedRun:
    return ClaimedRun(
        id=row["id"],
        card_id=row["card_id"],
        phase=RunPhase(row["phase"]),
        card_status=CardStatus(row["active_card_status"]),
        card_revision=row["card_revision"],
        attempt_count=row["attempt_count"],
        lease_token=row["lease_token"],
        worker_id=row["worker_id"],
        title=row["title"],
        description=row["description"],
        repository_scope=coerce_repository_scope(row["repository_scope"]),
        base_branch=row["base_branch"],
        feature_branch=row["feature_branch"],
        worktree_path=row["worktree_path"],
        codex_thread_id=row["codex_thread_id"],
        deployment_source=_deployment_source_from_row(row),
        result_metadata=_normalized_metadata(row.get("result_metadata")),
        messages=tuple(messages),
    )


def _validate_candidate(row: dict) -> tuple[RunPhase, CardStatus, CardStatus]:
    phase = RunPhase(row["phase"])
    current_card_status = CardStatus(row["card_status"])
    queued_card_status = queued_card_status_for_phase(phase)
    active_card_status = active_card_status_for_phase(phase)
    run_status = RunStatus(row["run_status"])

    if run_status is RunStatus.QUEUED:
        expected = queued_card_status
    elif run_status is RunStatus.BLOCKED:
        expected = CardStatus.BLOCKED
        if row["resume_status"] != queued_card_status.value:
            raise AgentQueueStateError(
                f"Blocked run {row['id']} has an invalid resume status"
            )
    else:
        expected = active_card_status

    if current_card_status is not expected:
        raise AgentQueueStateError(
            f"Run {row['id']} is {run_status.value} while card "
            f"{row['card_id']} is {current_card_status.value}; expected "
            f"{expected.value}"
        )

    if phase is RunPhase.REVIEW:
        source = _normalized_metadata(row.get("result_metadata")).get("review_source", {})
        if (str(row.get("review_cycle")) != source.get("review_cycle")
            or row.get("review_attempt") != source.get("review_attempt")
            or type(row.get("review_attempt")) is not int or row["review_attempt"] < 1):
            raise AgentQueueStateError("Review claim has inconsistent durable attempt identity")
    if phase is RunPhase.DEPLOYMENT:
        if _deployment_source_from_row(row) is None:
            raise AgentQueueStateError(
                f"Deployment context is missing for run {row['id']}"
            )

    if current_card_status is not active_card_status:
        require_card_transition(current_card_status, active_card_status)

    return phase, current_card_status, active_card_status


def claim_next_run(
    *,
    worker_id: str,
    lease_seconds: int,
    allowed_phases: frozenset[RunPhase],
    allowed_repository_scopes: frozenset[RepositoryScope] = frozenset(RepositoryScope),
    deployment_environment: str | None = None,
) -> ClaimedRun | None:
    normalized_deployment_environment = _normalize_deployment_environment(
        deployment_environment
    )
    normalized_worker_id = worker_id.strip()
    if not normalized_worker_id:
        raise ValueError("worker_id must not be blank")
    if len(normalized_worker_id) > 200:
        raise ValueError("worker_id must be at most 200 characters")
    lease_seconds = _validate_positive_seconds(
        lease_seconds,
        field="lease_seconds",
    )
    normalized_phases = sorted(
        {
            phase.value if isinstance(phase, RunPhase) else RunPhase(phase).value
            for phase in allowed_phases
        }
    )
    if not normalized_phases:
        raise ValueError("allowed_phases must not be empty")
    normalized_scopes = sorted(
        {
            scope.value
            if isinstance(scope, RepositoryScope)
            else RepositoryScope(scope).value
            for scope in allowed_repository_scopes
        }
    )
    if not normalized_scopes:
        raise ValueError("allowed_repository_scopes must not be empty")
    all_scopes = sorted(scope.value for scope in RepositoryScope)
    scope_predicate = (
        ""
        if normalized_scopes == all_scopes
        else "AND cards.repository_scope = ANY(%s)"
    )
    deployment_environment_predicate = ""
    if normalized_deployment_environment == "qa":
        deployment_environment_predicate = """
                  AND (
                    runs.phase <> 'deployment'
                    OR cards.repository_scope <> 'backend'
                    OR COALESCE(
                        runs.result_metadata #>> '{deployment_pipeline,stage}',
                        ''
                    ) <> 'qa_succeeded'
                  )
        """
    elif normalized_deployment_environment == "production":
        deployment_environment_predicate = """
                  AND (
                    runs.phase <> 'deployment'
                    OR cards.repository_scope <> 'backend'
                    OR runs.result_metadata #>> '{deployment_pipeline,stage}'
                       = 'qa_succeeded'
                  )
        """
    query_parameters: list[object] = [normalized_phases]
    if scope_predicate:
        query_parameters.append(normalized_scopes)

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT runs.id,
                       runs.card_id,
                       runs.phase,
                       runs.status AS run_status,
                       runs.card_revision,
                       runs.attempt_count,
                       runs.result_metadata,
                       runs.review_cycle,
                       runs.review_attempt,
                       runs.worker_id AS previous_worker_id,
                       runs.lease_expires_at AS previous_lease_expires_at,
                       cards.status AS card_status,
                       cards.repository_scope,
                       cards.resume_status,
                       cards.title,
                       cards.description,
                       cards.base_branch,
                       cards.feature_branch,
                       cards.worktree_path,
                       cards.codex_thread_id,
                       deployment_approval.id AS deployment_approval_id,
                       implementation_run.id AS implementation_run_id,
                       CASE WHEN independent_review.id IS NOT NULL THEN
                           implementation_run.result_metadata || jsonb_build_object(
                               'independent_review', independent_review.result_metadata -> 'independent_review')
                       ELSE implementation_run.result_metadata END AS implementation_result_metadata
                FROM agent.runs AS runs
                JOIN agent.cards AS cards
                  ON cards.id = runs.card_id
                LEFT JOIN LATERAL (
                    SELECT events.payload
                    FROM agent.events AS events
                    WHERE events.card_id = runs.card_id
                      AND events.event_type IN (
                          'card.deployment_approved',
                          'card.deployment_retry_bound'
                      )
                      AND events.payload ->> 'run_id' = runs.id::text
                    ORDER BY events.created_at DESC, events.id DESC
                    LIMIT 1
                ) AS deployment_binding
                  ON runs.phase = 'deployment'
                LEFT JOIN agent.approvals AS deployment_approval
                  ON runs.phase = 'deployment'
                 AND deployment_approval.id::text =
                     deployment_binding.payload ->> 'approval_id'
                 AND deployment_approval.card_id = runs.card_id
                 AND deployment_approval.approval_type = 'deployment'
                 AND deployment_approval.decision = 'approved'
                 AND deployment_approval.card_revision = runs.card_revision
                LEFT JOIN agent.runs AS implementation_run
                  ON runs.phase = 'deployment'
                 AND implementation_run.id::text =
                     deployment_binding.payload ->> 'implementation_run_id'
                 AND implementation_run.card_id = runs.card_id
                 AND implementation_run.phase = 'implementation'
                 AND implementation_run.status = 'succeeded'
                 AND implementation_run.card_revision = runs.card_revision
                LEFT JOIN LATERAL (
                    SELECT review_run.id, review_run.result_metadata
                    FROM agent.runs AS review_run
                    WHERE review_run.card_id = runs.card_id
                      AND review_run.card_revision = runs.card_revision
                      AND review_run.phase = 'review' AND review_run.status = 'succeeded'
                      AND (review_run.result_metadata #>> '{{independent_review,decision}}' = 'approve' OR (review_run.result_metadata #>> '{{independent_review,decision}}' IS NULL AND review_run.result_metadata #>> '{{independent_review,verdict}}' = 'pass'))
                      AND review_run.result_metadata #>> '{{independent_review,implementation_run_id}}' = implementation_run.id::text
                      AND review_run.result_metadata #>> '{{independent_review,candidate_digest}}' = implementation_run.result_metadata ->> 'candidate_digest'
                    ORDER BY review_run.created_at DESC, review_run.id DESC LIMIT 1
                ) AS independent_review ON runs.phase = 'deployment'
                WHERE runs.phase = ANY(%s)
                  {scope_predicate}
                  {deployment_environment_predicate}
                  AND (
                    runs.status <> 'blocked'
                    OR runs.phase <> 'deployment'
                    OR (runs.result_metadata #>> '{{deployment_recovery,retryable}}')
                       IS DISTINCT FROM 'false'
                  )
                  AND (
                    (
                        runs.status = 'queued'
                        AND runs.available_at <= CURRENT_TIMESTAMP
                    ) OR (
                        runs.status = 'blocked'
                        AND runs.available_at <= CURRENT_TIMESTAMP
                    ) OR (
                        runs.status IN ('claimed', 'running')
                        AND runs.lease_expires_at <= CURRENT_TIMESTAMP
                    )
                )
                ORDER BY
                    CASE
                        WHEN runs.status IN ('claimed', 'running') THEN 0
                        WHEN runs.status = 'blocked' THEN 1
                        ELSE 2
                    END,
                    runs.available_at,
                    runs.created_at,
                    runs.id
                FOR UPDATE OF runs, cards SKIP LOCKED
                LIMIT 1
                """,
                tuple(query_parameters),
            )
            row = _row_to_dict(cur, cur.fetchone())

            if row is None:
                conn.rollback()
                return None

            phase, previous_card_status, active_card_status = _validate_candidate(row)
            previous_run_status = RunStatus(row["run_status"])
            lease_token = str(uuid4())
            attempt_count = row["attempt_count"] + (
                0 if previous_run_status is RunStatus.BLOCKED else 1
            )

            cur.execute(
                f"""
                UPDATE agent.runs
                SET status = %s,
                    worker_id = %s,
                    lease_token = %s,
                    lease_expires_at = CURRENT_TIMESTAMP + {_lease_interval_sql()},
                    attempt_count = %s,
                    last_heartbeat_at = CURRENT_TIMESTAMP,
                    available_at = CURRENT_TIMESTAMP,
                    blocked_reason = NULL,
                    started_at = NULL,
                    finished_at = NULL,
                    error_message = NULL,
                    result_message_id = NULL,
                    result_metadata = %s::jsonb
                WHERE id = %s
                """,
                (
                    RunStatus.CLAIMED.value,
                    normalized_worker_id,
                    lease_token,
                    lease_seconds,
                    attempt_count,
                    json.dumps(
                        _normalized_metadata(row.get("result_metadata")),
                        sort_keys=True,
                    ),
                    row["id"],
                ),
            )

            cur.execute(
                """
                UPDATE agent.cards
                SET status = %s,
                    resume_status = NULL,
                    blocked_reason = NULL,
                    blocked_until = NULL
                WHERE id = %s
                """,
                (active_card_status.value, row["card_id"]),
            )

            event_type = (
                "run.reclaimed"
                if previous_run_status in {RunStatus.CLAIMED, RunStatus.RUNNING}
                else "run.claimed"
            )
            _insert_event(
                cur,
                card_id=row["card_id"],
                event_type=event_type,
                actor_type="worker",
                actor_user_id=None,
                payload={
                    "attempt_count": attempt_count,
                    "from_card_status": previous_card_status.value,
                    "from_run_status": previous_run_status.value,
                    "run_id": row["id"],
                    "worker_id": normalized_worker_id,
                },
            )

            cur.execute(
                """
                SELECT id,
                       card_id,
                       author_type,
                       content,
                       created_by,
                       client_message_id,
                       created_at
                FROM agent.messages
                WHERE card_id = %s
                ORDER BY created_at, id
                """,
                (row["card_id"],),
            )
            messages = _rows_to_dicts(cur, cur.fetchall())

            claimed_row = {
                **row,
                "phase": phase.value,
                "active_card_status": active_card_status.value,
                "attempt_count": attempt_count,
                "lease_token": lease_token,
                "worker_id": normalized_worker_id,
            }

        conn.commit()
        return _claimed_run_from_row(claimed_row, messages)
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def _lock_owned_run(cur, claim: ClaimedRun, *, statuses: tuple[str, ...]) -> dict:
    cur.execute(
        """
        SELECT runs.id,
               runs.card_id,
               runs.phase,
               runs.status AS run_status,
               cards.status AS card_status,
               cards.repository_scope,
               cards.revision,
               runs.card_revision,
               runs.review_cycle,
               runs.review_attempt
        FROM agent.runs AS runs
        JOIN agent.cards AS cards
          ON cards.id = runs.card_id
        WHERE runs.id = %s
          AND runs.card_id = %s
          AND runs.worker_id = %s
          AND runs.lease_token = %s
          AND runs.status = ANY(%s)
          AND runs.lease_expires_at > CURRENT_TIMESTAMP
        FOR UPDATE OF runs, cards
        """,
        (
            claim.id,
            claim.card_id,
            claim.worker_id,
            claim.lease_token,
            list(statuses),
        ),
    )
    row = _row_to_dict(cur, cur.fetchone())

    if row is None:
        raise AgentLeaseLostError(
            f"Lease lost for agent run {claim.id} owned by {claim.worker_id}"
        )

    if row.get("revision", claim.card_revision) != claim.card_revision or row.get("card_revision", claim.card_revision) != claim.card_revision:
        raise AgentLeaseLostError("Card revision changed while run was active")

    if row["phase"] != claim.phase.value:
        raise AgentQueueStateError(f"Run phase changed for {claim.id}")
    if claim.phase is RunPhase.REVIEW:
        source = claim.result_metadata.get("review_source", {})
        if (str(row.get("review_cycle")) != source.get("review_cycle")
            or row.get("review_attempt") != source.get("review_attempt")):
            raise AgentLeaseLostError("Review attempt identity changed while run was active")

    return row


def start_run(claim: ClaimedRun, *, lease_seconds: int) -> None:
    lease_seconds = _validate_positive_seconds(
        lease_seconds,
        field="lease_seconds",
    )
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            _lock_owned_run(cur, claim, statuses=(RunStatus.CLAIMED.value,))
            cur.execute(
                f"""
                UPDATE agent.runs
                SET status = %s,
                    started_at = CURRENT_TIMESTAMP,
                    last_heartbeat_at = CURRENT_TIMESTAMP,
                    lease_expires_at = CURRENT_TIMESTAMP + {_lease_interval_sql()}
                WHERE id = %s
                """,
                (RunStatus.RUNNING.value, lease_seconds, claim.id),
            )
            _insert_event(
                cur,
                card_id=claim.card_id,
                event_type="run.started",
                actor_type="worker",
                actor_user_id=None,
                payload={
                    "attempt_count": claim.attempt_count,
                    "run_id": claim.id,
                    "worker_id": claim.worker_id,
                },
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def heartbeat_run(claim: ClaimedRun, *, lease_seconds: int) -> None:
    lease_seconds = _validate_positive_seconds(
        lease_seconds,
        field="lease_seconds",
    )
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE agent.runs
                SET last_heartbeat_at = CURRENT_TIMESTAMP,
                    lease_expires_at = CURRENT_TIMESTAMP + {_lease_interval_sql()}
                WHERE id = %s
                  AND card_id = %s
                  AND worker_id = %s
                  AND lease_token = %s
                  AND status IN ('claimed', 'running')
                  AND lease_expires_at > CURRENT_TIMESTAMP
                """,
                (
                    lease_seconds,
                    claim.id,
                    claim.card_id,
                    claim.worker_id,
                    claim.lease_token,
                ),
            )

            if cur.rowcount != 1:
                raise AgentLeaseLostError(
                    f"Lease lost for agent run {claim.id} owned by {claim.worker_id}"
                )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def persist_codex_thread_id(claim: ClaimedRun, *, thread_id: str) -> None:
    normalized_thread_id = thread_id.strip()
    if not normalized_thread_id:
        raise ValueError("thread_id must not be blank")
    if len(normalized_thread_id) > 500:
        raise ValueError("thread_id must be at most 500 characters")

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            _lock_owned_run(
                cur,
                claim,
                statuses=(RunStatus.RUNNING.value,),
            )
            cur.execute(
                """
                UPDATE agent.cards
                SET codex_thread_id = %s
                WHERE id = %s
                  AND (
                      codex_thread_id IS NULL
                      OR codex_thread_id = %s
                  )
                """,
                (
                    normalized_thread_id,
                    claim.card_id,
                    normalized_thread_id,
                ),
            )
            if cur.rowcount != 1:
                raise AgentQueueStateError(
                    f"Card {claim.card_id} already has a different Codex thread"
                )
            _insert_event(
                cur,
                card_id=claim.card_id,
                event_type="codex.thread_attached",
                actor_type="worker",
                actor_user_id=None,
                payload={
                    "run_id": claim.id,
                    "thread_id": normalized_thread_id,
                    "worker_id": claim.worker_id,
                },
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def rollover_codex_thread_id(
    claim: ClaimedRun,
    *,
    old_thread_id: str,
    new_thread_id: str,
    reason: str,
) -> None:
    normalized_old_thread_id = old_thread_id.strip()
    normalized_new_thread_id = new_thread_id.strip()
    normalized_reason = reason.strip()
    if not normalized_old_thread_id:
        raise ValueError("old_thread_id must not be blank")
    if not normalized_new_thread_id:
        raise ValueError("new_thread_id must not be blank")
    if normalized_old_thread_id == normalized_new_thread_id:
        raise ValueError("new_thread_id must differ from old_thread_id")
    if len(normalized_old_thread_id) > 500 or len(normalized_new_thread_id) > 500:
        raise ValueError("Codex thread ids must be at most 500 characters")
    if not normalized_reason:
        raise ValueError("reason must not be blank")
    if len(normalized_reason) > 200:
        raise ValueError("reason must be at most 200 characters")

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            _lock_owned_run(
                cur,
                claim,
                statuses=(RunStatus.RUNNING.value,),
            )
            cur.execute(
                """
                UPDATE agent.cards
                SET codex_thread_id = %s
                WHERE id = %s
                  AND codex_thread_id = %s
                """,
                (
                    normalized_new_thread_id,
                    claim.card_id,
                    normalized_old_thread_id,
                ),
            )
            if cur.rowcount != 1:
                raise AgentQueueStateError(
                    f"Card {claim.card_id} no longer owns Codex thread "
                    f"{normalized_old_thread_id}"
                )
            _insert_event(
                cur,
                card_id=claim.card_id,
                event_type="codex.thread_rolled_over",
                actor_type="worker",
                actor_user_id=None,
                payload={
                    "card_revision": claim.card_revision,
                    "new_thread_id": normalized_new_thread_id,
                    "old_thread_id": normalized_old_thread_id,
                    "phase": claim.phase.value,
                    "reason": normalized_reason,
                    "run_id": claim.id,
                    "worker_id": claim.worker_id,
                },
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def persist_implementation_workspace(
    claim: ClaimedRun,
    *,
    feature_branch: str,
    worktree_path: str,
) -> None:
    if claim.phase is not RunPhase.IMPLEMENTATION:
        raise AgentQueueStateError(
            "Implementation workspace metadata requires an implementation run"
        )
    normalized_branch = feature_branch.strip()
    normalized_path = worktree_path.strip()
    if not normalized_branch:
        raise ValueError("feature_branch must not be blank")
    if len(normalized_branch) > 500:
        raise ValueError("feature_branch must be at most 500 characters")
    if not normalized_path:
        raise ValueError("worktree_path must not be blank")
    if len(normalized_path) > 2000:
        raise ValueError("worktree_path must be at most 2000 characters")

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            _lock_owned_run(
                cur,
                claim,
                statuses=(RunStatus.RUNNING.value,),
            )
            cur.execute(
                """
                UPDATE agent.cards
                SET feature_branch = %s,
                    worktree_path = %s
                WHERE id = %s
                  AND (
                      (feature_branch IS NULL AND worktree_path IS NULL)
                      OR (feature_branch = %s AND worktree_path = %s)
                  )
                """,
                (
                    normalized_branch,
                    normalized_path,
                    claim.card_id,
                    normalized_branch,
                    normalized_path,
                ),
            )
            if cur.rowcount != 1:
                raise AgentQueueStateError(
                    f"Card {claim.card_id} already has a different implementation "
                    "workspace"
                )
            _insert_event(
                cur,
                card_id=claim.card_id,
                event_type="implementation.workspace_attached",
                actor_type="worker",
                actor_user_id=None,
                payload={
                    "feature_branch": normalized_branch,
                    "run_id": claim.id,
                    "worker_id": claim.worker_id,
                    "worktree_path": normalized_path,
                },
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def complete_run(claim: ClaimedRun, result: ExecutionResult) -> None:
    message = result.message.strip()
    if not message:
        raise ValueError("Agent completion message must not be blank")
    if len(message) > 20000:
        raise ValueError("Agent completion message must be at most 20000 characters")

    metadata_payload = _merge_metadata(claim.result_metadata, result.metadata)
    # Human authority comes only from the API-created queue record, never executor output.
    metadata_payload.pop("human_review_handoffs", None)
    if claim.phase is RunPhase.IMPLEMENTATION:
        metadata_payload["human_review_handoffs"] = claim.result_metadata.get("human_review_handoffs", [])
        metadata_payload["review_cycle"] = claim.result_metadata.get("review_cycle", claim.id)
        metadata_payload["review_attempt"] = claim.result_metadata.get("review_attempt", 1)
        from backend.core.codex_review import correction_limit
        metadata_payload["correction_allowance"] = claim.result_metadata.get("correction_allowance", correction_limit())
    elif claim.phase is RunPhase.REVIEW:
        metadata_payload["review_source"] = claim.result_metadata["review_source"]
    deployment_pipeline = metadata_payload.get("deployment_pipeline")
    qa_handoff = (
        claim.phase is RunPhase.DEPLOYMENT
        and claim.repository_scope is RepositoryScope.BACKEND
        and isinstance(deployment_pipeline, dict)
        and deployment_pipeline.get("stage") == "qa_succeeded"
    )
    if qa_handoff:
        target_status = CardStatus.DEPLOYMENT_QUEUED
    else:
        _, target_status = require_run_completion_status(
            claim.phase,
            result.card_status,
        )
    run_completion_status = (
        RunStatus.QUEUED if qa_handoff else RunStatus.SUCCEEDED
    )
    finished_at_sql = "NULL" if qa_handoff else "CURRENT_TIMESTAMP"
    completed_scope: RepositoryScope | None = None
    if claim.phase is RunPhase.PLANNING:
        if result.repository_scope is None:
            raise AgentQueueStateError(
                "Planning completion requires a resolved repository scope"
            )
        try:
            completed_scope = require_resolved_repository_scope(
                result.repository_scope
            )
        except ValueError as exc:
            raise AgentQueueStateError(
                "Planning completion requires a resolved repository scope"
            ) from exc
        metadata_payload["repository_scope"] = completed_scope.value

    if claim.phase is RunPhase.IMPLEMENTATION:
        from backend.core.codex_review import verify_candidate
        verify_candidate(metadata_payload, run_id=claim.id, revision=claim.card_revision, live=True)
        if claim.repository_scope is RepositoryScope.BACKEND:
            from pathlib import Path
            from backend.core.agent_deployment import GitBackendDeploymentManager
            ws = metadata_payload["workspace"]
            effective = GitBackendDeploymentManager.deployment_eligibility(
                tuple(ws["changed_files"]), Path(ws["worktree_path"]), Path(ws["artifact_patch"]).read_bytes())
            if effective != metadata_payload.get("deployment_eligibility"):
                raise AgentQueueStateError("Deployment eligibility evidence changed")
            correcting = not effective["eligible"]
            if correcting and (any(i["remediation"] != "implementer" for i in effective["issues"])
                               or claim.result_metadata.get("eligibility_attempt", 0) >= 3):
                raise AgentQueueStateError("Deployment eligibility requires operator remediation")
            expected_status = CardStatus.IMPLEMENTATION_QUEUED if correcting else CardStatus.REVIEW_QUEUED
            if target_status is not expected_status:
                raise AgentQueueStateError("Deployment eligibility handoff mismatch")
    elif claim.phase is RunPhase.REVIEW:
        from backend.core.codex_review import review_target, parse_verdict
        evidence = metadata_payload.get("independent_review", {})
        source = claim.result_metadata["review_source"]
        expected = {
            "review_cycle": source["review_cycle"], "review_attempt": source["review_attempt"],
            "implementation_run_id": source["implementation_run_id"],
            "card_revision": claim.card_revision,
            "candidate_digest": source["implementation_metadata"]["candidate_digest"],
        }
        if any(evidence.get(k) != v for k, v in expected.items()):
            raise AgentQueueStateError("Independent review result identity mismatch")
        parse_verdict(json.dumps({k: evidence.get(k) for k in ("decision", "summary", "findings")}))
        from backend.core.codex_review import correction_limit
        allowance = source.get("correction_allowance", correction_limit())
        if evidence.get("correction_allowance") != allowance:
            raise AgentQueueStateError("Review correction allowance changed")
        if review_target(evidence.get("decision"), source["review_attempt"], allowance=allowance) is not target_status:
            raise AgentQueueStateError("Independent review result status mismatch")
        if target_status is CardStatus.REVIEW_READY:
            from backend.core.codex_review import parse_verdict, verify_candidate
            parse_verdict(json.dumps({k: evidence.get(k) for k in ("decision", "summary", "findings")}))
            if not evidence.get("thread_id") or not evidence.get("turn_id") or not evidence.get("validation_evidence"):
                raise AgentQueueStateError("Independent review pass evidence is missing")
            verify_candidate(source["implementation_metadata"], run_id=source["implementation_run_id"],
                             revision=claim.card_revision, live=True)
    metadata = json.dumps(metadata_payload, sort_keys=True)

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            row = _lock_owned_run(
                cur,
                claim,
                statuses=(RunStatus.RUNNING.value,),
            )
            if qa_handoff:
                if CardStatus(row["card_status"]) is not CardStatus.DEPLOYING:
                    raise AgentQueueStateError(
                        "QA deployment handoff requires an active deployment card"
                    )
            else:
                require_card_transition(row["card_status"], target_status)
            message_id = _insert_message(
                cur,
                card_id=claim.card_id,
                author_type="agent",
                content=message,
                created_by=None,
                client_message_id=None,
            )
            cur.execute(
                f"""
                UPDATE agent.runs
                SET status = %s,
                    lease_token = NULL,
                    lease_expires_at = NULL,
                    blocked_reason = NULL,
                    finished_at = {finished_at_sql},
                    error_message = NULL,
                    result_message_id = %s,
                    result_metadata = %s::jsonb
                WHERE id = %s
                """,
                (
                    run_completion_status.value,
                    message_id,
                    metadata,
                    claim.id,
                ),
            )
            card_assignments = [
                "status = %s",
                "resume_status = NULL",
                "blocked_reason = NULL",
                "blocked_until = NULL",
            ]
            card_values: list[object] = [target_status.value]
            if completed_scope is not None:
                card_assignments.append("repository_scope = %s")
                card_values.append(completed_scope.value)
                if completed_scope is RepositoryScope.ANDROID:
                    card_assignments.append("base_branch = %s")
                    card_values.append("master")
            if target_status is CardStatus.BLOCKED:
                card_assignments = ["status = %s", "resume_status = %s", "blocked_reason = %s", "blocked_until = 'infinity'::timestamptz"]
                card_values = [target_status.value, CardStatus.REVIEW_QUEUED.value, "Independent review requires human attention"]
            card_values.append(claim.card_id)
            cur.execute(
                f"""
                UPDATE agent.cards
                SET {', '.join(card_assignments)}
                WHERE id = %s
                """,
                tuple(card_values),
            )
            if claim.phase in {RunPhase.IMPLEMENTATION, RunPhase.REVIEW}:
                _review_handoff(cur, claim, metadata_payload, target_status, message_id)
            event_payload = {
                "attempt_count": claim.attempt_count,
                "result_message_id": message_id,
                "run_id": claim.id,
                "to_card_status": target_status.value,
                "worker_id": claim.worker_id,
            }
            if qa_handoff:
                event_payload["deployment_pipeline"] = deployment_pipeline
            if completed_scope is not None:
                event_payload["repository_scope"] = completed_scope.value
                if completed_scope is RepositoryScope.ANDROID:
                    event_payload["base_branch"] = "master"
            _insert_event(
                cur,
                card_id=claim.card_id,
                event_type=(
                    "run.qa_succeeded"
                    if qa_handoff
                    else "run.succeeded"
                ),
                actor_type="worker",
                actor_user_id=None,
                payload=event_payload,
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)

    notification = agent_status_notification(
        card_id=claim.card_id,
        run_id=claim.id,
        card_title=claim.title,
        phase=claim.phase.value,
        status=target_status.value,
        metadata=metadata_payload,
    )
    if notification is not None:
        try:
            insert_notification(notification)
        except Exception:
            logger.exception(
                "Failed to insert agent status notification: card=%s run=%s status=%s",
                claim.card_id,
                claim.id,
                target_status.value,
            )


def block_run(
    claim: ClaimedRun,
    *,
    reason: str,
    retry_after_seconds: int,
    metadata: dict | None = None,
) -> None:
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise ValueError("A blocked run requires a reason")
    if len(normalized_reason) > 2000:
        raise ValueError("A blocked-run reason must be at most 2000 characters")
    retry_after_seconds = _validate_positive_seconds(
        retry_after_seconds,
        field="retry_after_seconds",
    )
    metadata_payload = json.dumps(
        _merge_metadata(claim.result_metadata, metadata),
        sort_keys=True,
    )
    recovery = json.loads(metadata_payload).get("deployment_recovery")
    permanent_deployment = (
        claim.phase is RunPhase.DEPLOYMENT
        and isinstance(recovery, dict)
        and recovery.get("retryable") is False
    )
    resume_status = queued_card_status_for_phase(claim.phase)

    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            row = _lock_owned_run(
                cur,
                claim,
                statuses=(RunStatus.CLAIMED.value, RunStatus.RUNNING.value),
            )
            require_card_transition(row["card_status"], CardStatus.BLOCKED)
            cur.execute(
                f"""
                UPDATE agent.runs
                SET status = %s,
                    lease_token = NULL,
                    lease_expires_at = NULL,
                    available_at = CASE WHEN %s THEN 'infinity'::timestamptz
                        ELSE CURRENT_TIMESTAMP + {_lease_interval_sql()} END,
                    blocked_reason = %s,
                    result_metadata = %s::jsonb,
                    finished_at = NULL
                WHERE id = %s
                """,
                (
                    RunStatus.BLOCKED.value,
                    permanent_deployment,
                    retry_after_seconds,
                    normalized_reason,
                    metadata_payload,
                    claim.id,
                ),
            )
            cur.execute(
                f"""
                UPDATE agent.cards
                SET status = %s,
                    resume_status = %s,
                    blocked_reason = %s,
                    blocked_until = CASE WHEN %s THEN 'infinity'::timestamptz
                        ELSE CURRENT_TIMESTAMP + {_lease_interval_sql()} END
                WHERE id = %s
                """,
                (
                    CardStatus.BLOCKED.value,
                    resume_status.value,
                    normalized_reason,
                    permanent_deployment,
                    retry_after_seconds,
                    claim.card_id,
                ),
            )
            _insert_event(
                cur,
                card_id=claim.card_id,
                event_type="run.blocked",
                actor_type="worker",
                actor_user_id=None,
                payload={
                    "reason": normalized_reason,
                    "retry_after_seconds": None if permanent_deployment else retry_after_seconds,
                    "retryable": not permanent_deployment,
                    "run_id": claim.id,
                    "worker_id": claim.worker_id,
                    "metadata": _merge_metadata(claim.result_metadata, metadata),
                },
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


def fail_run(claim: ClaimedRun, *, error_message: str) -> None:
    normalized_error = error_message.strip() or "Agent worker failed"
    normalized_error = normalized_error[:10000]

    failure = _failure_metadata(claim.result_metadata)
    is_review = claim.phase is RunPhase.REVIEW
    automatic_retry = False
    if is_review:
        allowance = review_execution_allowance(failure)
        automatic_retry = claim.attempt_count < allowance
        failure["review_execution_allowance"] = allowance
        failure["review_executions"] = list(failure.get("review_executions", [])) + [{
            "attempt_count": claim.attempt_count, "error": normalized_error,
            "state": "failed", "retryable": True, "worker_id": claim.worker_id}]
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            row = _lock_owned_run(
                cur,
                claim,
                statuses=(RunStatus.CLAIMED.value, RunStatus.RUNNING.value),
            )
            require_card_transition(row["card_status"], CardStatus.FAILED)
            _insert_message(
                cur,
                card_id=claim.card_id,
                author_type="system",
                content=f"Agent worker failed: {normalized_error}",
                created_by=None,
                client_message_id=None,
            )
            cur.execute(
                """
                UPDATE agent.runs
                SET status = %s,
                    lease_token = NULL,
                    lease_expires_at = NULL,
                    blocked_reason = NULL,
                    finished_at = CURRENT_TIMESTAMP,
                    error_message = %s,
                    result_message_id = NULL,
                    result_metadata = %s::jsonb
                WHERE id = %s
                """,
                (
                    RunStatus.FAILED.value,
                    normalized_error,
                    json.dumps(failure, sort_keys=True),
                    claim.id,
                ),
            )
            cur.execute(
                """
                UPDATE agent.cards
                SET status = %s,
                    resume_status = NULL,
                    blocked_reason = NULL,
                    blocked_until = NULL
                WHERE id = %s
                """,
                (CardStatus.FAILED.value, claim.card_id),
            )
            _insert_event(
                cur,
                card_id=claim.card_id,
                event_type="run.failed",
                actor_type="worker",
                actor_user_id=None,
                payload={
                    "attempt_count": claim.attempt_count,
                    "error": normalized_error,
                    "run_id": claim.id,
                    "worker_id": claim.worker_id,
                },
            )
            if automatic_retry:
                delay = int(os.environ.get("REMIHUB_REVIEW_RETRY_SECONDS", "30"))
                if not 1 <= delay <= 86400:
                    raise ValueError("Review retry delay must be 1-86400 seconds")
                cur.execute("""UPDATE agent.runs SET status = 'queued', worker_id = NULL,
                    available_at = CURRENT_TIMESTAMP + (%s * INTERVAL '1 second')
                    WHERE id = %s""", (delay, claim.id))
                cur.execute("UPDATE agent.cards SET status = 'review_queued' WHERE id = %s", (claim.card_id,))
                _insert_event(cur, card_id=claim.card_id, event_type="review.execution_retry_queued",
                    actor_type="worker", actor_user_id=None,
                    payload={"run_id": claim.id, "attempt_count": claim.attempt_count,
                             "error": normalized_error, "retry_after_seconds": delay})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_db_conn(conn)


class DatabaseAgentQueue:
    def __init__(
        self,
        *,
        environment: str,
        deployment_environment: str | None = None,
    ):
        self.environment = environment
        self.deployment_environment = _normalize_deployment_environment(
            deployment_environment
        )

    def verify_identity(self) -> tuple[str, str, str]:
        return verify_worker_identity(self.environment)

    def claim_next_run(
        self,
        *,
        worker_id: str,
        lease_seconds: int,
        allowed_phases: frozenset[RunPhase],
        allowed_repository_scopes: frozenset[RepositoryScope] = frozenset(RepositoryScope),
        deployment_environment: str | None = None,
    ) -> ClaimedRun | None:
        return claim_next_run(
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            allowed_phases=allowed_phases,
            allowed_repository_scopes=allowed_repository_scopes,
            deployment_environment=(
                deployment_environment
                if deployment_environment is not None
                else self.deployment_environment
            ),
        )

    def start_run(self, claim: ClaimedRun, *, lease_seconds: int) -> None:
        start_run(claim, lease_seconds=lease_seconds)

    def heartbeat_run(self, claim: ClaimedRun, *, lease_seconds: int) -> None:
        heartbeat_run(claim, lease_seconds=lease_seconds)

    def persist_codex_thread_id(
        self,
        claim: ClaimedRun,
        *,
        thread_id: str,
    ) -> None:
        persist_codex_thread_id(claim, thread_id=thread_id)

    def rollover_codex_thread_id(
        self,
        claim: ClaimedRun,
        *,
        old_thread_id: str,
        new_thread_id: str,
        reason: str,
    ) -> None:
        rollover_codex_thread_id(
            claim,
            old_thread_id=old_thread_id,
            new_thread_id=new_thread_id,
            reason=reason,
        )

    def persist_implementation_workspace(
        self,
        claim: ClaimedRun,
        *,
        feature_branch: str,
        worktree_path: str,
    ) -> None:
        persist_implementation_workspace(
            claim,
            feature_branch=feature_branch,
            worktree_path=worktree_path,
        )

    def complete_run(self, claim: ClaimedRun, result: ExecutionResult) -> None:
        complete_run(claim, result)

    def block_run(
        self,
        claim: ClaimedRun,
        *,
        reason: str,
        retry_after_seconds: int,
        metadata: dict | None = None,
    ) -> None:
        block_run(
            claim,
            reason=reason,
            retry_after_seconds=retry_after_seconds,
            metadata=metadata,
        )

    def fail_run(self, claim: ClaimedRun, *, error_message: str) -> None:
        fail_run(claim, error_message=error_message)


def _review_handoff(cur, claim, metadata, target_status, message_id):
    """Called only inside the owned-run completion transaction, after releasing its active slot."""
    if claim.phase is RunPhase.IMPLEMENTATION:
        cycle = metadata["review_cycle"]
        attempt = metadata["review_attempt"]
        from backend.core.codex_review import review_target
        review_target("approve", attempt)
        source = {"review_cycle": cycle, "review_attempt": attempt,
                  "correction_allowance": metadata["correction_allowance"],
                  "implementation_run_id": claim.id, "implementation_metadata": metadata,
                  "human_review_handoffs": claim.result_metadata.get("human_review_handoffs", [])}
        next_metadata = {"review_source": source}
        next_phase = RunPhase.REVIEW
        if target_status is CardStatus.IMPLEMENTATION_QUEUED:
            next_phase = RunPhase.IMPLEMENTATION
            next_metadata = {"review_cycle": cycle, "review_attempt": attempt,
                "correction_allowance": metadata["correction_allowance"],
                "eligibility_attempt": claim.result_metadata.get("eligibility_attempt", 0) + 1,
                "eligibility_correction": metadata["deployment_eligibility"],
                "eligibility_source_run_id": claim.id,
                "human_review_handoffs": claim.result_metadata.get("human_review_handoffs", [])}
    else:
        evidence = metadata["independent_review"]
        _insert_event(cur, card_id=claim.card_id, event_type="review.verdict",
                      actor_type="worker", actor_user_id=None, payload=evidence)
        if target_status is not CardStatus.IMPLEMENTATION_QUEUED:
            return
        from backend.core.codex_review import blocking_findings
        cycle = evidence["review_cycle"]
        attempt = evidence["review_attempt"] + 1
        next_metadata = {"review_cycle": cycle, "review_attempt": attempt,
                         "review_findings": blocking_findings(evidence["findings"]),
                         "refresh_base": True,
                         "correction_allowance": evidence["correction_allowance"],
                         "human_review_handoffs": claim.result_metadata.get("review_source", {}).get("human_review_handoffs", [])}
        next_phase = RunPhase.IMPLEMENTATION
    # Preserve the authorizing principal; the reviewer never inserts an approval.
    cur.execute("SELECT requested_by FROM agent.runs WHERE id = %s", (claim.id,))
    requested_by = _row_to_dict(cur, cur.fetchone())["requested_by"]
    run_id = str(uuid4())
    cur.execute("""INSERT INTO agent.runs
        (id, card_id, phase, status, card_revision, requested_by, input_message_id,
         result_metadata, review_cycle, review_attempt)
        VALUES (%s, %s, %s, 'queued', %s, %s, %s, %s::jsonb, %s, %s)""",
        (run_id, claim.card_id, next_phase.value, claim.card_revision, requested_by,
         message_id, json.dumps(next_metadata, sort_keys=True), cycle, attempt))
    _insert_event(cur, card_id=claim.card_id, event_type=("review.queued" if next_phase is RunPhase.REVIEW else
                              "implementation.eligibility_correction_queued" if claim.phase is RunPhase.IMPLEMENTATION else "review.correction_queued"),
                  actor_type="worker", actor_user_id=None,
                  payload={"run_id": run_id, "review_cycle": cycle, "review_attempt": attempt,
                           "implementation_revision": claim.card_revision})
