"""Shared capture loop: FPS, events, VPAP, optional video writer."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from core.event_engine import EventEngine
from core.pipeline import EdgeVisionPipeline
from security.logger import VPAPLogger


def run_edge_loop(
    cap: cv2.VideoCapture,
    pipeline: EdgeVisionPipeline,
    event_engine: EventEngine,
    vpap: Optional[VPAPLogger],
    *,
    view: bool = True,
    window_name: str = "PoseVision Edge",
    save_video_path: Optional[Path] = None,
    log_debounced: bool = True,
    log_structured: bool = False,
    logger: Optional[logging.Logger] = None,
) -> None:
    """
    Read frames until stream ends or user presses ``q``.

    Optionally writes annotated MP4 to ``save_video_path`` (opt-in; privacy policy).
    """
    log = logger or logging.getLogger("posevision")

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps_cap = cap.get(cv2.CAP_PROP_FPS) or 30.0
    writer: Optional[cv2.VideoWriter] = None
    if save_video_path is not None:
        save_video_path = Path(save_video_path)
        save_video_path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(
            str(save_video_path),
            fourcc,
            float(fps_cap),
            (width, height),
        )

    frame_index = 0
    t_prev = time.perf_counter()
    fps_smooth = 0.0

    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                break

            t_now = time.perf_counter()
            dt = t_now - t_prev
            t_prev = t_now
            if dt > 1e-6:
                fps_smooth = 0.9 * fps_smooth + 0.1 * (1.0 / dt)

            result = pipeline.process_frame(frame, frame_index=frame_index)
            deb = event_engine.process_frame(frame_index, result.structured_events)

            if log_structured and result.structured_events:
                for ev in result.structured_events:
                    log.info("frame_event %s", ev)

            for d in deb:
                if log_debounced:
                    log.warning(
                        "ALERT %s person=%s %s",
                        d.kind.value,
                        d.person_id,
                        d.payload,
                    )
                if vpap is not None:
                    vpap.append(
                        {
                            "alert_type": d.kind.value,
                            "person_id": d.person_id,
                            "observation": d.payload,
                        }
                    )

            vis = result.annotated_bgr.copy()
            _draw_fps(vis, fps_smooth)

            if writer is not None:
                writer.write(vis)

            if view:
                cv2.imshow(window_name, vis)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

            frame_index += 1
    finally:
        if writer is not None:
            writer.release()
        cap.release()
        if view:
            cv2.destroyAllWindows()


def _draw_fps(frame: np.ndarray, fps: float) -> None:
    label = f"FPS: {fps:.1f}"
    cv2.putText(
        frame,
        label,
        (12, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (0, 255, 0),
        2,
        cv2.LINE_AA,
    )


