#!/usr/bin/env python3
"""Visyst local telemetry API, deterministic intelligence and approved actions.

Telemetry is read-only by default. A separate Windows-only process action
manager requires a time-limited proposal and explicit local approval.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, List, Literal, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

import collectors
import lhm_client
import monitor_agent
import intelligence
import ai_assistant
import optimization

logger = logging.getLogger("visyst.server")


class AIHistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1600)


class AIChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1200)
    history: List[AIHistoryMessage] = Field(default_factory=list, max_length=12)


class OptimizationProposalRequest(BaseModel):
    pid: int = Field(gt=0)
    action: Literal["request_close", "lower_priority"]


class OptimizationDecisionRequest(BaseModel):
    proposal_id: str = Field(min_length=16, max_length=128)


class OptimizationRestoreRequest(BaseModel):
    action_id: str = Field(min_length=16, max_length=64)


def _require_approval_header(request: Request) -> None:
    # A custom, non-simple header prevents ordinary cross-origin browser pages
    # from triggering action endpoints; no CORS allow-list is configured.
    if request.headers.get("x-visyst-local-action") != optimization.APPROVAL_HEADER_VALUE:
        raise HTTPException(status_code=403, detail="A local explicit-approval request is required.")




@dataclass(frozen=True)
class ServerSettings:
    lhm_url: str = lhm_client.DEFAULT_LHM_URL
    interval_seconds: float = 2.0
    use_lhm: bool = True
    top_n: int = 8
    probe_latency: bool = True
    latency_interval_seconds: float = 10.0
    latency_host: str = "1.1.1.1"
    latency_port: int = 443
    ai_min_interval_seconds: float = 5.0
    process_interval_seconds: float = 10.0


def _warm_up_collectors() -> None:
    """Prime only the cheap system CPU counter; process scans run on a slower cadence."""
    collectors.psutil.cpu_percent(interval=None)


def _verification_metrics(tick: Dict[str, Any]) -> Dict[str, Any]:
    cpu = tick.get("cpu") if isinstance(tick.get("cpu"), dict) else {}
    ram = tick.get("ram") if isinstance(tick.get("ram"), dict) else {}
    temps = tick.get("temperatures_c") if isinstance(tick.get("temperatures_c"), dict) else {}
    gpu_rows = tick.get("gpu") if isinstance(tick.get("gpu"), list) else []
    gpu = gpu_rows[0] if gpu_rows and isinstance(gpu_rows[0], dict) else {}
    return {
        "timestamp": tick.get("timestamp"),
        "cpu_pct": cpu.get("total_usage_pct"),
        "ram_used_pct": ram.get("used_pct"),
        "cpu_temp_c": temps.get("cpu_package", cpu.get("temperature_c")),
        "gpu_usage_pct": gpu.get("gpu_utilization_pct"),
    }


async def _sampling_loop(app: FastAPI, settings: ServerSettings) -> None:
    previous_network: Optional[dict[str, Any]] = None
    previous_disk: Optional[dict[str, Any]] = None
    latency_result: Optional[dict[str, Any]] = None
    last_latency_probe_at = float("-inf")
    cached_processes: Optional[List[Dict[str, Any]]] = None
    last_process_scan_at = float("-inf")

    try:
        await asyncio.to_thread(_warm_up_collectors)
    except Exception:  # noqa: BLE001
        logger.exception("Collector warm-up failed; continuing with sampling")

    while True:
        started_at = time.monotonic()
        try:
            now = time.monotonic()
            if (
                settings.probe_latency
                and now - last_latency_probe_at >= settings.latency_interval_seconds
            ):
                probe_result = await asyncio.to_thread(
                    collectors.measure_tcp_connect_latency,
                    host=settings.latency_host,
                    port=settings.latency_port,
                )
                # Keep the stable public fields in each telemetry tick. A failed
                # probe reports latency_ms=null; transient exception text is not
                # repeated in every two-second sample.
                latency_result = {
                    key: value for key, value in probe_result.items()
                    if key != "error"
                }
                last_latency_probe_at = time.monotonic()

            scan_processes = (
                cached_processes is None
                or now - last_process_scan_at >= settings.process_interval_seconds
            )
            tick, previous_network, previous_disk = await asyncio.to_thread(
                monitor_agent.build_tick,
                prev_net_sample=previous_network,
                lhm_url=settings.lhm_url,
                use_lhm=settings.use_lhm,
                top_n=settings.top_n,
                prev_disk_sample=previous_disk,
                latency_result=latency_result,
                top_processes_snapshot=None if scan_processes else cached_processes,
            )
            if scan_processes:
                cached_processes = tick.get("top_processes", [])
                last_process_scan_at = time.monotonic()
            tick["intelligence"] = app.state.intelligence_engine.analyze(tick)
            app.state.optimization_manager.record_verification_sample(_verification_metrics(tick))
            app.state.latest_tick = tick

            # Keep only the newest tick for slow clients; stale telemetry is
            # less useful than the current reading and must not build a backlog.
            for queue in tuple(app.state.subscribers):
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(tick)
                except asyncio.QueueFull:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - one failed sample must not kill the API
            logger.exception("Telemetry sampling failed")

        elapsed = time.monotonic() - started_at
        await asyncio.sleep(max(0.0, settings.interval_seconds - elapsed))


def create_app(
    *,
    lhm_url: str = lhm_client.DEFAULT_LHM_URL,
    interval_seconds: float = 2.0,
    use_lhm: bool = True,
    top_n: int = 8,
    probe_latency: bool = True,
    latency_interval_seconds: float = 10.0,
    latency_host: str = "1.1.1.1",
    latency_port: int = 443,
    groq_api_key: Optional[str] = None,
    groq_model: Optional[str] = None,
    ai_min_interval_seconds: float = 5.0,
    process_interval_seconds: float = 10.0,
    optimization_manager: Optional[optimization.OptimizationManager] = None,
) -> FastAPI:
    """Create an isolated app instance, also used by API/WebSocket tests."""
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be greater than zero")
    if top_n <= 0:
        raise ValueError("top_n must be greater than zero")
    if latency_interval_seconds <= 0:
        raise ValueError("latency_interval_seconds must be greater than zero")
    if ai_min_interval_seconds < 0:
        raise ValueError("ai_min_interval_seconds cannot be negative")
    if process_interval_seconds <= 0:
        raise ValueError("process_interval_seconds must be greater than zero")

    settings = ServerSettings(
        lhm_url=lhm_url,
        interval_seconds=interval_seconds,
        use_lhm=use_lhm,
        top_n=top_n,
        probe_latency=probe_latency,
        latency_interval_seconds=latency_interval_seconds,
        latency_host=latency_host,
        latency_port=latency_port,
        ai_min_interval_seconds=ai_min_interval_seconds,
        process_interval_seconds=process_interval_seconds,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.latest_tick = None
        app.state.subscribers = set()
        app.state.intelligence_engine = intelligence.PerformanceIntelligence()
        app.state.ai_assistant = ai_assistant.GroqAssistant(api_key=groq_api_key, model=groq_model)
        app.state.ai_request_lock = asyncio.Lock()
        app.state.ai_last_request_at = float('-inf')
        app.state.optimization_manager = optimization_manager or optimization.OptimizationManager()
        sampler = asyncio.create_task(_sampling_loop(app, settings))
        app.state.sampler_task = sampler
        try:
            yield
        finally:
            sampler.cancel()
            try:
                await sampler
            except asyncio.CancelledError:
                pass

    app = FastAPI(
        title="Visyst Local Telemetry",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        latest = app.state.latest_tick
        return {
            "status": "ok",
            "telemetry_available": latest is not None,
            "lhm_available": (
                latest.get("sources", {}).get("lhm_available")
                if latest is not None
                else None
            ),
        }

    @app.get("/api/telemetry")
    async def latest_telemetry() -> dict[str, Any]:
        latest = app.state.latest_tick
        if latest is None:
            raise HTTPException(
                status_code=503,
                detail="Telemetry sample is not available yet",
            )
        return latest

    @app.websocket("/ws/telemetry")
    async def telemetry_websocket(websocket: WebSocket) -> None:
        await websocket.accept()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1)
        app.state.subscribers.add(queue)
        try:
            latest = app.state.latest_tick
            if latest is not None:
                await websocket.send_json(latest)
            while True:
                tick = await queue.get()
                await websocket.send_json(tick)
        except WebSocketDisconnect:
            pass
        finally:
            app.state.subscribers.discard(queue)



    @app.get("/api/ai/status")
    async def ai_status() -> dict[str, Any]:
        assistant = app.state.ai_assistant
        return {
            "provider": "Groq",
            "configured": assistant.is_configured,
            "model": assistant.model,
            "mode": "on-demand",
        }

    @app.post("/api/ai/chat")
    async def ai_chat(request: AIChatRequest) -> dict[str, Any]:
        assistant = app.state.ai_assistant
        if not assistant.is_configured:
            raise HTTPException(
                status_code=503,
                detail="Groq is not configured. Add GROQ_API_KEY locally and restart Visyst.",
            )
        latest = app.state.latest_tick
        if latest is None:
            raise HTTPException(status_code=503, detail="Live telemetry is not available yet.")
        if app.state.ai_request_lock.locked():
            raise HTTPException(status_code=429, detail="An AI request is already running. Please wait.")
        async with app.state.ai_request_lock:
            now = time.monotonic()
            if now - app.state.ai_last_request_at < settings.ai_min_interval_seconds:
                raise HTTPException(status_code=429, detail="Please wait a few seconds before asking again.")
            app.state.ai_last_request_at = now
            history = [{"role": item.role, "content": item.content} for item in request.history[-8:]]
            try:
                result = await assistant.chat(
                    message=request.message,
                    history=history,
                    telemetry=latest,
                )
            except ai_assistant.GroqAIError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
            except Exception as exc:  # noqa: BLE001 - keep the local API alive on provider errors
                logger.exception("Unexpected Groq assistant failure")
                raise HTTPException(status_code=502, detail="The AI assistant could not complete this request.") from exc
            return {**result, "created_at": latest.get("timestamp")}



    @app.get("/api/optimization/status")
    async def optimization_status() -> dict[str, Any]:
        manager = app.state.optimization_manager
        return {
            "supported": bool(manager.supported_actions),
            "platform": "windows" if manager.is_windows else "unsupported",
            "approval_required": True,
            "pending_count": len(manager.list_pending()),
            "actions": manager.supported_actions,
            "history_persistent": True,
            "verification_delay_seconds": optimization.VERIFICATION_DELAY_SECONDS,
        }

    @app.get("/api/optimization/pending")
    async def optimization_pending() -> dict[str, Any]:
        return {"proposals": app.state.optimization_manager.list_pending()}

    @app.get("/api/optimization/history")
    async def optimization_history() -> dict[str, Any]:
        return {"history": app.state.optimization_manager.list_history()}

    @app.post("/api/optimization/proposals")
    async def optimization_propose(
        request: OptimizationProposalRequest,
        http_request: Request,
    ) -> dict[str, Any]:
        _require_approval_header(http_request)
        latest = app.state.latest_tick
        if latest is None:
            raise HTTPException(status_code=503, detail="Live process telemetry is not available yet.")
        try:
            proposal = await asyncio.to_thread(
                app.state.optimization_manager.create_proposal,
                pid=request.pid,
                action=request.action,
                sampled_processes=latest.get("top_processes", []),
                baseline_metrics=_verification_metrics(latest),
            )
        except optimization.OptimizationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return proposal

    @app.post("/api/optimization/approve")
    async def optimization_approve(
        request: OptimizationDecisionRequest,
        http_request: Request,
    ) -> dict[str, Any]:
        _require_approval_header(http_request)
        try:
            return await asyncio.to_thread(
                app.state.optimization_manager.approve,
                request.proposal_id,
            )
        except optimization.OptimizationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/optimization/cancel")
    async def optimization_cancel(
        request: OptimizationDecisionRequest,
        http_request: Request,
    ) -> dict[str, Any]:
        _require_approval_header(http_request)
        try:
            return app.state.optimization_manager.cancel(request.proposal_id)
        except optimization.OptimizationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/optimization/restore")
    async def optimization_restore(
        request: OptimizationRestoreRequest,
        http_request: Request,
    ) -> dict[str, Any]:
        _require_approval_header(http_request)
        try:
            return await asyncio.to_thread(
                app.state.optimization_manager.restore_priority,
                request.action_id,
            )
        except optimization.OptimizationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return app


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Visyst local read-only telemetry API (FastAPI + WebSocket)"
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP/WebSocket port (default: 8765)")
    parser.add_argument("--interval", type=float, default=2.0, help="Seconds between telemetry samples")
    parser.add_argument(
        "--lhm-url",
        default=lhm_client.DEFAULT_LHM_URL,
        help=f"LHM JSON URL (default: {lhm_client.DEFAULT_LHM_URL})",
    )
    parser.add_argument("--no-lhm", action="store_true", help="Do not query LibreHardwareMonitor")
    parser.add_argument("--top-n", type=int, default=8, help="Number of top processes to report")
    parser.add_argument("--process-interval", type=float, default=10.0, help="Seconds between full process scans")
    parser.add_argument("--no-latency-probe", action="store_true", help="Disable TCP connection latency probe")
    parser.add_argument("--latency-interval", type=float, default=10.0, help="Seconds between TCP latency probes")
    parser.add_argument("--latency-host", default="1.1.1.1", help="Host for TCP latency probe")
    parser.add_argument("--latency-port", type=int, default=443, help="Port for TCP latency probe")
    args = parser.parse_args()

    if args.port < 1 or args.port > 65535:
        parser.error("--port must be between 1 and 65535")
    if args.interval <= 0 or args.top_n <= 0 or args.latency_interval <= 0 or args.process_interval <= 0:
        parser.error("--interval, --top-n, --latency-interval and --process-interval must be greater than zero")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = create_app(
        lhm_url=args.lhm_url,
        interval_seconds=args.interval,
        use_lhm=not args.no_lhm,
        top_n=args.top_n,
        probe_latency=not args.no_latency_probe,
        latency_interval_seconds=args.latency_interval,
        latency_host=args.latency_host,
        latency_port=args.latency_port,
        process_interval_seconds=args.process_interval,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
