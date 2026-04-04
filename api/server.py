"""FastAPI server: ingest VPAP events and expose attestation report."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI, HTTPException
# Project root: parent of api/
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from security.attestation import generate_attestation_report
from security.logger import VPAPLogger

DEFAULT_LOG = ROOT / "logs" / "vpap_events.jsonl"

app = FastAPI(title="PoseVision Edge API", version="1.0.0")

_vpap: VPAPLogger | None = None


def get_vpap() -> VPAPLogger:
    global _vpap
    if _vpap is None:
        path = Path(os.environ.get("POSEVISION_VPAP_LOG", str(DEFAULT_LOG)))
        _vpap = VPAPLogger(path)
    return _vpap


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
