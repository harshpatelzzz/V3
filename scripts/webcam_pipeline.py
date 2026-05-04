"""
Webcam pipeline: PoseVision Edge (PPE + pose + tripwire + VPAP).

Frames stay in RAM except optional explicit ``--save-video`` export.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2

from core.config_loader import load_config
from core.event_engine import EventEngine
from core.pipeline import build_pipeline_from_config
from core.runner import run_edge_loop
from security.logger import SecureLogger, VPAPLogger


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="PoseVision Edge — webcam")
    p.add_argument(
        "--config",
        type=Path,
        default=ROOT / "config" / "config.yaml",
        help="Path to config.yaml",
    )
    p.add_argument("--source", type=int, default=None, help="Camera index (default from config)")
    p.add_argument("--ppe-weights", type=Path, help="Override PPE model path")
    p.add_argument("--pose-weights", type=Path, help="Override pose model path")
    p.add_argument(
        "--save-video",
        type=Path,
        default=None,
        help="Optional path to save annotated stream (opt-in)",
    )
    p.add_argument(
        "--vpap-log",
        type=Path,
        default=None,
        help="VPAP JSONL log path",
    )
    p.add_argument("--no-view", action="store_true", help="Do not show preview window")
    p.add_argument("--log-structured", action="store_true", help="Log per-frame JSON events")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    cfg = load_config(args.config)
    if args.ppe_weights:
        cfg.setdefault("models", {})["ppe_weights"] = str(args.ppe_weights)
    if args.pose_weights:
        cfg.setdefault("models", {})["pose_weights"] = str(args.pose_weights)

    cam = cfg.get("camera", {})
    src = args.source if args.source is not None else cam.get("source", 0)
    try:
        src = int(src)
    except (TypeError, ValueError):
        src = 0

    log_cfg = cfg.get("logging", {})
    if bool(log_cfg.get("secure", False)):
        log_path = args.vpap_log or (ROOT / log_cfg.get("log_file", "logs/secure_log.jsonl"))
        vpap = SecureLogger(
            Path(log_path),
            debounce_seconds=float(log_cfg.get("debounce_seconds", 2.0)),
        )
    else:
        legacy = args.vpap_log or (ROOT / log_cfg.get("vpap_log_path", "logs/vpap_events.jsonl"))
        vpap = VPAPLogger(Path(legacy))

    (ROOT / "logs").mkdir(parents=True, exist_ok=True)
    log_format = "%(asctime)s [%(levelname)s] %(message)s"
    root_log = logging.getLogger()
    root_log.setLevel(logging.INFO)
    root_log.handlers.clear()
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter(log_format))
    root_log.addHandler(sh)
    fh = logging.FileHandler(ROOT / "logs" / "posevision_console.log", encoding="utf-8")
    fh.setFormatter(logging.Formatter(log_format))
    root_log.addHandler(fh)

    pipeline = build_pipeline_from_config(ROOT, cfg)
    debounce = int(cfg.get("event_engine", {}).get("debounce_frames", 15))
    event_engine = EventEngine(debounce_frames=debounce)

    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        logging.error("Cannot open camera source %s", src)
        sys.exit(1)

    save = args.save_video
    if save is None and cfg.get("privacy", {}).get("allow_video_export"):
        save = ROOT / "assets" / "outputs" / "webcam_session.mp4"

    run_edge_loop(
        cap,
        pipeline,
        event_engine,
        vpap,
        view=not args.no_view,
        window_name="PoseVision Edge — Webcam",
        save_video_path=save,
        log_debounced=True,
        log_structured=args.log_structured,
        config=cfg,
        project_root=ROOT,
    )


if __name__ == "__main__":
    main()
