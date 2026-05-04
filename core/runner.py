"""Shared capture loop: FPS, events, VPAP, optional video writer, hardware tamper."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Union

import cv2
import numpy as np

from core.event_engine import EventEngine
from core.pipeline import EdgeVisionPipeline
from security.logger import SecureLogger, VPAPLogger, normalize_event_record

_tamper_log_handler: Optional[logging.FileHandler] = None


def _get_tamper_logger(project_root: Path) -> logging.Logger:
    """Dedicated file logger for tamper events → logs/tamper.log."""
    global _tamper_log_handler
    tlog = logging.getLogger("posevision.tamper")
    if _tamper_log_handler is None:
        log_path = project_root / "logs" / "tamper.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        _tamper_log_handler = logging.FileHandler(str(log_path))
        _tamper_log_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
        tlog.addHandler(_tamper_log_handler)
        tlog.setLevel(logging.DEBUG)
    return tlog


def setup_hardware_monitor(
    config: Dict[str, Any],
    project_root: Path,
    event_engine: EventEngine,
    vpap: Optional[Union[VPAPLogger, SecureLogger]],
    pipeline: EdgeVisionPipeline,
    stop_flag: threading.Event,
) -> Optional[Any]:
    """
    Initialize HardwareMonitor from config if ``hardware_security.enabled`` is True.

    Registers a tamper callback that:
      1. Signals the main loop to stop
      2. Emits a TAMPER_DETECTED event via the event engine and VPAP chain
      3. Logs to both console and logs/tamper.log
      4. Runs full zeroization (wipe logs, RAM, optional models, optional shutdown)

    Returns the HardwareMonitor instance (or None when disabled).
    """
    hw_cfg = config.get("hardware_security", {})
    if not hw_cfg.get("enabled", False):
        return None

    from core.hardware_monitor import HardwareMonitor
    from security.zeroization import full_zeroization

    monitor = HardwareMonitor(
        mode=hw_cfg.get("mode", "simulation"),
        gpio_pin=int(hw_cfg.get("gpio_pin", 17)),
        serial_port=str(hw_cfg.get("serial_port", "/dev/ttyUSB0")),
        baudrate=int(hw_cfg.get("baudrate", 115200)),
    )

    zero_cfg = config.get("zeroization", {})
    tlog = _get_tamper_logger(project_root)

    def on_tamper_detected() -> None:
        tlog.critical("TAMPER DETECTED — initiating emergency sequence")

        stop_flag.set()

        tamper_ev = event_engine.emit_tamper_event()
        if vpap is not None:
            pl = tamper_ev.payload if isinstance(tamper_ev.payload, dict) else {"detail": tamper_ev.payload}
            rec_payload = {**pl}
            rec_payload.setdefault("bbox", [0.0, 0.0, 0.0, 0.0])
            rec_payload.setdefault("ppe", {"helmet": False, "vest": False})
            rec_payload.setdefault("posture", "Unknown")
            rec_payload.setdefault("intrusion", False)
            rec = normalize_event_record(
                alert_type=tamper_ev.kind.value,
                person_id=tamper_ev.person_id,
                observation=rec_payload,
            )
            if isinstance(vpap, SecureLogger):
                vpap.append_forced(rec)
            else:
                vpap.append(rec)

        volatile = getattr(pipeline, "volatile_store", None)
        full_zeroization(
            project_root=project_root,
            log_dir=zero_cfg.get("log_dir", "logs/"),
            delete_models=bool(zero_cfg.get("delete_models", False)),
            shutdown_on_tamper=bool(zero_cfg.get("shutdown_on_tamper", False)),
            volatile_store=volatile,
        )

    monitor.register_callback(on_tamper_detected)
    monitor.start()
    return monitor


def run_edge_loop(
    cap: cv2.VideoCapture,
    pipeline: EdgeVisionPipeline,
    event_engine: EventEngine,
    vpap: Optional[Union[VPAPLogger, SecureLogger]],
    *,
    view: bool = True,
    window_name: str = "PoseVision Edge",
    save_video_path: Optional[Path] = None,
    log_debounced: bool = True,
    log_structured: bool = False,
    logger: Optional[logging.Logger] = None,
    config: Optional[Dict[str, Any]] = None,
    project_root: Optional[Path] = None,
) -> None:
    """
    Read frames until stream ends, user presses ``q``, or tamper is detected.

    When ``config`` contains ``hardware_security.enabled: true``, the hardware
    monitor is started and tamper events trigger pipeline halt + zeroization.
    """
    log = logger or logging.getLogger("posevision")
    stop_flag = threading.Event()

    hw_monitor = None
    if config is not None and project_root is not None:
        hw_monitor = setup_hardware_monitor(
            config=config,
            project_root=project_root,
            event_engine=event_engine,
            vpap=vpap,
            pipeline=pipeline,
            stop_flag=stop_flag,
        )

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps_cap = cap.get(cv2.CAP_PROP_FPS) or 30.0

    export_path: Optional[Path] = None
    if save_video_path is not None:
        candidate = Path(save_video_path)
        pg = getattr(pipeline, "privacy_guard", None)
        if pg is None or pg.assert_export_allowed(candidate):
            export_path = candidate

    writer: Optional[cv2.VideoWriter] = None
    if export_path is not None:
        export_path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(
            str(export_path),
            fourcc,
            float(fps_cap),
            (width, height),
        )

    frame_index = 0
    t_prev = time.perf_counter()
    fps_smooth = 0.0

    try:
        while not stop_flag.is_set():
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
                    payload = normalize_event_record(
                        alert_type=d.kind.value,
                        person_id=d.person_id,
                        observation=d.payload,
                    )
                    if isinstance(vpap, SecureLogger):
                        vpap.log_event(payload)
                    else:
                        vpap.append(payload)

            vis = result.annotated_bgr.copy()
            _draw_fps(vis, fps_smooth)

            if writer is not None:
                writer.write(vis)

            if view:
                cv2.imshow(window_name, vis)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

            frame_index += 1

        if stop_flag.is_set():
            log.critical("Pipeline halted by tamper detection")

    finally:
        if hw_monitor is not None:
            hw_monitor.stop()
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


