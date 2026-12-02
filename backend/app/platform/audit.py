from __future__ import annotations

from datetime import timezone
import hashlib
import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import AuditLog, utcnow


def append_audit_log(
    db: Session,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    actor: str = "system",
    version_id: str | None = None,
    before_json: dict[str, Any] | None = None,
    after_json: dict[str, Any] | None = None,
) -> AuditLog:
    """Append-only audit writer with SHA-256 hash chaining (advisory-locked on PostgreSQL)."""
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(918273645)"))
    last = db.execute(select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(1)).scalar_one_or_none()
    prev_hash = last.entry_hash if last else "GENESIS"
    now = utcnow()
    payload_str = json.dumps(
        {
            "prev": prev_hash,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "version_id": version_id,
            "action": action,
            "actor": actor,
            "before": before_json,
            "after": after_json,
            "ts": now.isoformat(),
        },
        sort_keys=True,
        default=str,
    )
    entry_hash = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()

    entry = AuditLog(
        entity_type=entity_type,
        entity_id=entity_id,
        version_id=version_id,
        action=action,
        actor=actor,
        before_json=before_json,
        after_json=after_json,
        prev_entry_hash=prev_hash,
        entry_hash=entry_hash,
        created_at=now,
    )
    db.add(entry)
    return entry


def verify_audit_hash_chain(db: Session) -> dict[str, Any]:
    """Verify SHA-256 tamper-evident linkage across all audit_logs (supports DAG branches if pre-lock concurrency forked)."""
    rows = db.execute(select(AuditLog).order_by(AuditLog.created_at.asc(), AuditLog.id.asc())).scalars().all()
    if not rows:
        return {"valid": True, "checked_entries": 0, "concurrent_forks": 0, "broken_entry_id": None, "reason": None}

    by_prev: dict[str, list[AuditLog]] = {}
    for r in rows:
        by_prev.setdefault(r.prev_entry_hash or "", []).append(r)

    # BFS from GENESIS so linear chains and any historical concurrent branches are all validated
    queue: list[AuditLog] = list(by_prev.get("GENESIS", []))
    visited_ids: set[str] = set()
    ordered: list[AuditLog] = []
    fork_count = max(0, len(queue) - 1)
    while queue:
        entry = queue.pop(0)
        if entry.id in visited_ids:
            continue
        visited_ids.add(entry.id)
        ordered.append(entry)
        children = by_prev.get(entry.entry_hash, [])
        if len(children) > 1:
            fork_count += len(children) - 1
        queue.extend(children)

    if len(ordered) != len(rows):
        unlinked = [r for r in rows if r.id not in visited_ids]
        first_bad = unlinked[0]
        return {
            "valid": False,
            "checked_entries": len(ordered),
            "concurrent_forks": fork_count,
            "broken_entry_id": first_bad.id,
            "reason": f"Broken prev_entry_hash linkage at entry {first_bad.id}",
        }

    for idx, entry in enumerate(ordered):
        ts_val = (
            entry.created_at.replace(tzinfo=timezone.utc)
            if entry.created_at.tzinfo is None
            else entry.created_at
        )
        payload_str = json.dumps(
            {
                "prev": entry.prev_entry_hash,
                "entity_type": entry.entity_type,
                "entity_id": entry.entity_id,
                "version_id": entry.version_id,
                "action": entry.action,
                "actor": entry.actor,
                "before": entry.before_json,
                "after": entry.after_json,
                "ts": ts_val.isoformat(),
            },
            sort_keys=True,
            default=str,
        )
        recomputed = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()
        if recomputed != entry.entry_hash:
            return {
                "valid": False,
                "checked_entries": idx,
                "concurrent_forks": fork_count,
                "broken_entry_id": entry.id,
                "reason": "entry_hash content mismatch",
            }

    return {
        "valid": True,
        "checked_entries": len(ordered),
        "concurrent_forks": fork_count,
        "broken_entry_id": None,
        "reason": None,
    }
