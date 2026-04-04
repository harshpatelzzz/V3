"""VPAP: tamper-evident JSON log chain using SHA-256."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Optional

GENESIS_PREV_HASH = "0" * 64


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


class VPAPLogger:
    """
    Append-only log where each record chains ``current_hash = SHA256(prev_hash + event)``.

    Records are stored as JSON Lines (one JSON object per line).
    """

    def __init__(self, log_path: Path) -> None:
        self.log_path = Path(log_path)
        self._prev_hash: str = self._load_tail_hash()

    def _load_tail_hash(self) -> str:
        if not self.log_path.is_file():
            return GENESIS_PREV_HASH
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            for line in reversed(lines):
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                return str(rec.get("current_hash", GENESIS_PREV_HASH))
        except (OSError, json.JSONDecodeError, KeyError):
            pass
        return GENESIS_PREV_HASH

    @property
    def prev_hash(self) -> str:
        return self._prev_hash

    def append(self, event: Dict[str, Any]) -> Dict[str, str]:
        """
        Append one event. Returns the full record including hashes.

        ``event`` must be JSON-serializable.
        """
        canonical = _canonical_json(event)
        combined = (self._prev_hash + canonical).encode("utf-8")
        current_hash = hashlib.sha256(combined).hexdigest()
        record = {
            "prev_hash": self._prev_hash,
            "current_hash": current_hash,
            "event": event,
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")
        self._prev_hash = current_hash
        return record

    def verify_chain(self, max_records: Optional[int] = None) -> bool:
        """
        Verify integrity of the log file (recompute hashes from genesis).

        Returns False if any line is corrupt or the chain breaks.
        """
        if not self.log_path.is_file():
            return True
        expected_prev = GENESIS_PREV_HASH
        count = 0
        with open(self.log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("prev_hash") != expected_prev:
                    return False
                ev = rec["event"]
                canonical = _canonical_json(ev)
                combined = (expected_prev + canonical).encode("utf-8")
                calc = hashlib.sha256(combined).hexdigest()
                if calc != rec.get("current_hash"):
                    return False
                expected_prev = rec["current_hash"]
                count += 1
                if max_records is not None and count >= max_records:
                    break
        return True
