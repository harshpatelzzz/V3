"""FastAPI server: ingest VPAP events, attestation, and hardware security status."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from security.attestation import generate_attestation_report
from security.logger import VPAPLogger

DEFAULT_LOG = ROOT / "logs" / "vpap_events.jsonl"

app = FastAPI(title="PoseVision Edge API", version="1.0.0")

_vpap: VPAPLogger | None = None
_hw_monitor: Optional[Any] = None


def get_vpap() -> VPAPLogger:
    global _vpap
    if _vpap is None:
        path = Path(os.environ.get("POSEVISION_VPAP_LOG", str(DEFAULT_LOG)))
        _vpap = VPAPLogger(path)
    return _vpap


def set_hardware_monitor(monitor: Any) -> None:
    """Called at startup to share the HardwareMonitor instance with the API."""
    global _hw_monitor
    _hw_monitor = monitor


@app.post("/event")
def post_event(body: Dict[str, Any]) -> Dict[str, Any]:
    """Append a client-supplied event to the VPAP hash chain."""
    try:
        rec = get_vpap().append(body)
        return {"status": "ok", "record": rec}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/attestation")
def get_attestation() -> Dict[str, Any]:
    """Return SHA-256 integrity report for models and pipeline scripts."""
    cfg_att = os.environ.get("POSEVISION_ATTEST_GLOB_MODELS")
    models = None
    scripts = None
    if cfg_att:
        models = [cfg_att]
    return generate_attestation_report(ROOT, model_globs=models, script_globs=scripts)


@app.get("/security/status")
def security_status() -> Dict[str, Any]:
    """Return hardware tamper detection status."""
    if _hw_monitor is None:
        return {
            "tamper_detected": False,
            "hardware_security_enabled": False,
            "last_event": None,
        }

    status = _hw_monitor.get_status()
    return {
        "tamper_detected": status["tamper_detected"],
        "hardware_security_enabled": True,
        "mode": status["mode"],
        "monitor_running": status["monitor_running"],
        "last_event": status["last_tamper_time"],
    }


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


def main() -> None:
    import uvicorn

    host = os.environ.get("POSEVISION_API_HOST", "127.0.0.1")
    port = int(os.environ.get("POSEVISION_API_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
