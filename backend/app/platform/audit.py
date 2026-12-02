from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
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
    """Append-only audit writer with SHA-256 hash chaining."""
    last = db.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(1)).scalar_one_or_none()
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
