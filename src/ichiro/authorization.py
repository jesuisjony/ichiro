from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ichiro import spot


class LiveExecutionRefused(PermissionError):
    pass


@dataclass(frozen=True)
class Approval:
    test_id: str
    expires_at: int
    signature: bytes


def approval_message(run_id: str, test_id: str, expires_at: int, payload: dict) -> bytes:
    scope = {
        "strategy": "ichiro",
        "action": "swap",
        "run_id": run_id,
        "test_id": test_id,
        "expires_at": expires_at,
        "payload": payload,
    }
    return json.dumps(scope, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


@dataclass(frozen=True)
class LiveAuthorization:
    run_id: str
    owner: Ed25519PublicKey
    database: Path

    def consume(self, approval: Approval, payload: dict, *, request: dict) -> None:
        if (
            not isinstance(approval, Approval)
            or not isinstance(self.owner, Ed25519PublicKey)
            or not isinstance(self.database, Path)
            or not self.database.is_absolute()
            or not isinstance(self.run_id, str) or not self.run_id.strip()
            or not isinstance(approval.test_id, str) or not approval.test_id.strip()
            or type(approval.expires_at) is not int
            or not isinstance(approval.signature, bytes)
            or payload.get("mode") != "live"
        ):
            raise LiveExecutionRefused("invalid live authorization")
        try:
            message = approval_message(self.run_id, approval.test_id, approval.expires_at, payload)
            self.owner.verify(approval.signature, message)
        except (InvalidSignature, TypeError, ValueError) as exc:
            raise LiveExecutionRefused("invalid live approval") from exc

        try:
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS consumed_tests (test_id TEXT PRIMARY KEY)")
                if time.time() >= approval.expires_at:
                    raise LiveExecutionRefused("expired live approval")
                db.execute("INSERT INTO consumed_tests (test_id) VALUES (?)", (approval.test_id,))
                spot.reserve(db, payload["idempotencyKey"], request)
        except sqlite3.IntegrityError as exc:
            raise LiveExecutionRefused("live test or order already reserved") from exc
        except (sqlite3.Error, ValueError) as exc:
            raise LiveExecutionRefused("live approval store unavailable") from exc
