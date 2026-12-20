"""FastAPI server for the NOVA JARVIS AI Brain."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

import asyncio
import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status

from brain.ai_engine import AIEngine, detect_language
from brain.config import BrainConfig, get_config
from brain.memory import MemoryStore
from brain.tools import ToolExecutor
from shared.commands import (
    ActionLogItem,
    ChatRequest,
    ChatResponse,
    ExecuteRequest,
    ExecuteResponse,
    HealthResponse,
    MemoryMessage,
    MemoryResponse,
    TaskItem,
    VisionRequest,
    VisionResponse,
)
from shared.pairing import build_pairing_info
from shared.security import require_auth, write_audit_log


_CONFIRM_PHRASES = {"yes", "confirm", "approve", "proceed", "ok", "okay", "do it", "yes please", "ஆம்", "சரி"}
_REJECT_PHRASES = {"no", "cancel", "stop", "abort", "reject", "decline", "never mind", "வேண்டாம்", "ரத்து"}


def _resolve_pending(
    memory: MemoryStore,
    tools: ToolExecutor,
    pending_id: str,
    confirmed: bool,
) -> ExecuteResponse:
    """Resolve a pending sensitive action, either executing or cancelling it."""
    pending = memory.get_pending_action(pending_id)
    if not pending:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pending action ID not found.")
    if pending["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Pending action '{pending_id}' already resolved as '{pending['status']}'.",
        )

    tool_name = pending["tool_name"]
    arguments = pending["arguments"]
    session_id = pending["session_id"]

    if not confirmed:
        memory.resolve_pending_action(pending_id, "rejected")
        memory.log_action(
            session_id=session_id,
            tool_name=tool_name,
            status="rejected",
            verified=True,
            details="User declined sensitive action.",
        )
        return ExecuteResponse(
            status="rejected",
            tool_name=tool_name,
            result={},
            verified=True,
            requires_confirmation=False,
            pending_action_id=pending_id,
            message=f"Action '{tool_name}' was cancelled by user.",
        )

    memory.resolve_pending_action(pending_id, "approved")
    return tools.execute(
        tool_name=tool_name,
        arguments=arguments,
        session_id=session_id,
        confirmed=True,
        pending_action_id=pending_id,
    )


def create_app(config: Optional[BrainConfig] = None) -> FastAPI:
    """Create and configure the NOVA JARVIS FastAPI application."""
    runtime_config = config or get_config()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.config = runtime_config
        app.state.memory = MemoryStore(runtime_config.db_path)
        app.state.tools = ToolExecutor(runtime_config, app.state.memory)
        app.state.ai = AIEngine(runtime_config)
        warmup_task = asyncio.create_task(app.state.ai.warm_up())
        try:
            yield
        finally:
            warmup_task.cancel()

    app = FastAPI(
        title="NOVA JARVIS AI Brain",
        version="0.1.0",
        description="Local, privacy-first personal AI assistant backend powered by Ollama and Qwen3 4B.",
        lifespan=lifespan,
    )

    @app.get("/health", response_model=HealthResponse)
    async def health(request: Request) -> HealthResponse:
        ai: AIEngine = request.app.state.ai
        memory: MemoryStore = request.app.state.memory
        cfg: BrainConfig = request.app.state.config
        ollama_ok, model_ok = await ai.check_ollama()
        db_ok = memory.health_check()
        overall = "healthy" if (ollama_ok and model_ok and db_ok) else "degraded"
        return HealthResponse(
            status=overall,
            assistant=cfg.assistant_name,
            ollama_reachable=ollama_ok,
            ollama_url=cfg.ollama_base_url,
            model=cfg.ollama_model,
            model_installed=model_ok,
            database_ready=db_ok,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    @app.post("/chat", response_model=ChatResponse, dependencies=[Depends(require_auth)])
    async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
        ai: AIEngine = request.app.state.ai
        memory: MemoryStore = request.app.state.memory
        tools: ToolExecutor = request.app.state.tools
        cfg: BrainConfig = request.app.state.config

        history = memory.get_history(session_id=payload.session_id, limit=cfg.memory_context_limit)
        detected_lang = detect_language(payload.message, payload.language)
        memory.add_message(
            session_id=payload.session_id,
            role="user",
            content=payload.message,
            language=detected_lang,
            source=payload.source,
        )

        # Handle direct voice/text confirmation or cancellation when an action is awaiting approval.
        normalized = payload.message.strip().lower().rstrip(".!")
        pending = memory.get_latest_pending_action(payload.session_id)
        if pending and (normalized in _CONFIRM_PHRASES or normalized in _REJECT_PHRASES):
            confirmed = normalized in _CONFIRM_PHRASES
            exec_res = _resolve_pending(memory, tools, pending["id"], confirmed=confirmed)
            memory.add_message(
                session_id=payload.session_id,
                role="assistant",
                content=exec_res.message,
                language=detected_lang,
                source="brain",
            )
            return ChatResponse(
                reply=exec_res.message,
                language=detected_lang,
                session_id=payload.session_id,
                model=cfg.ollama_model,
                intent="confirmation_approved" if confirmed else "confirmation_rejected",
                plan=[f"{'Confirm' if confirmed else 'Cancel'} pending action {pending['tool_name']}"],
                tool_executed=exec_res.tool_name,
                tool_result=exec_res.result,
                requires_confirmation=False,
                pending_action_id=pending["id"],
                timestamp=datetime.now(timezone.utc).isoformat(),
            )

        try:
            ai_plan = await ai.generate_reply(
                user_message=payload.message,
                history=history,
                tools=tools.list_tool_descriptions(),
                requested_language=payload.language,
                preferences=memory.list_preferences(),
            )
        except httpx.HTTPError as exc:
            write_audit_log(
                cfg.audit_log_path,
                event="ollama_error",
                session_id=payload.session_id,
                status_value="failed",
                verified=False,
                details={"error": str(exc)},
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Local Ollama service error: {exc}. Ensure Ollama is running and model '{cfg.ollama_model}' is pulled.",
            ) from exc

        reply_text = ai_plan.reply
        tool_executed_name: Optional[str] = None
        tool_result_data: Optional[dict] = None
        requires_confirmation = False
        pending_action_id: Optional[str] = None

        if ai_plan.tool_call is not None:
            tc = ai_plan.tool_call
            exec_res = tools.execute(
                tool_name=tc.tool_name,
                arguments=tc.arguments,
                session_id=payload.session_id,
                confirmed=False,
            )
            tool_executed_name = tc.tool_name
            tool_result_data = exec_res.result
            requires_confirmation = exec_res.requires_confirmation
            pending_action_id = exec_res.pending_action_id
            if exec_res.requires_confirmation:
                reply_text = (
                    f"{exec_res.message} Approve action ID {exec_res.pending_action_id} to proceed."
                )
            elif exec_res.status == "success":
                reply_text = exec_res.message
            else:
                reply_text = f"Action '{tc.tool_name}' did not succeed: {exec_res.message}"

        memory.add_message(
            session_id=payload.session_id,
            role="assistant",
            content=reply_text,
            language=ai_plan.language,
            source="brain",
        )

        return ChatResponse(
            reply=reply_text,
            language=ai_plan.language,
            session_id=payload.session_id,
            model=cfg.ollama_model,
            intent=ai_plan.intent,
            plan=ai_plan.plan,
            tool_executed=tool_executed_name,
            tool_result=tool_result_data,
            requires_confirmation=requires_confirmation,
            pending_action_id=pending_action_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    @app.post("/execute", response_model=ExecuteResponse, dependencies=[Depends(require_auth)])
    async def execute(payload: ExecuteRequest, request: Request) -> ExecuteResponse:
        memory: MemoryStore = request.app.state.memory
        tools: ToolExecutor = request.app.state.tools

        if payload.pending_action_id:
            return _resolve_pending(memory, tools, payload.pending_action_id, confirmed=payload.confirmed)

        if not payload.tool_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Either 'tool_name' or a valid 'pending_action_id' must be provided.",
            )

        return tools.execute(
            tool_name=payload.tool_name,
            arguments=dict(payload.arguments),
            session_id=payload.session_id,
            confirmed=payload.confirmed,
            pending_action_id=None,
        )

    @app.get("/memory", response_model=MemoryResponse, dependencies=[Depends(require_auth)])
    async def get_memory(
        request: Request,
        session_id: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None, min_length=1, max_length=200),
        limit: int = Query(default=20, ge=1, le=200),
    ) -> MemoryResponse:
        memory: MemoryStore = request.app.state.memory
        raw_messages = (
            memory.search_messages(query=q, session_id=session_id, limit=limit)
            if q
            else memory.get_history(session_id=session_id, limit=limit)
        )
        messages = [MemoryMessage(**m) for m in raw_messages]
        tasks = [TaskItem(**t) for t in memory.list_tasks(limit=limit)]
        actions = [ActionLogItem(**a) for a in memory.get_recent_actions(session_id=session_id, limit=limit)]
        return MemoryResponse(
            session_id=session_id,
            messages=messages,
            tasks=tasks,
            recent_actions=actions,
            preferences=memory.list_preferences(),
        )

    @app.get("/device/pairing", dependencies=[Depends(require_auth)])
    async def get_device_pairing(request: Request) -> dict:
        cfg: BrainConfig = request.app.state.config
        return build_pairing_info(cfg.port, cfg.auth_token)

    @app.post("/vision", response_model=VisionResponse, dependencies=[Depends(require_auth)])
    async def vision(payload: VisionRequest, request: Request) -> VisionResponse:
        ai: AIEngine = request.app.state.ai
        memory: MemoryStore = request.app.state.memory
        cfg: BrainConfig = request.app.state.config

        try:
            reply, lang, extracted, backend = await ai.analyze_vision(
                prompt=payload.prompt,
                image_base64=payload.image_base64,
                requested_language=payload.language,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Vision analysis failed: {exc}",
            ) from exc

        memory.add_message(
            session_id=payload.session_id,
            role="user",
            content=f"[Camera] {payload.prompt}",
            language=lang,
            source="camera",
        )
        memory.add_message(
            session_id=payload.session_id,
            role="assistant",
            content=reply,
            language=lang,
            source="vision",
        )
        write_audit_log(
            cfg.audit_log_path,
            event="vision_analyzed",
            session_id=payload.session_id,
            status_value="ok",
            verified=True,
            details={"backend": backend, "ocr_chars": len(extracted)},
        )
        return VisionResponse(
            reply=reply,
            language=lang,
            extracted_text=extracted,
            vision_backend=backend,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    cfg = get_config()
    uvicorn.run("brain.server:app", host=cfg.host, port=cfg.port, reload=False)
