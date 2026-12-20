"""Shared command and API payload schemas for NOVA JARVIS."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class LanguageCode(str, Enum):
    AUTO = "auto"
    ENGLISH = "en"
    TAMIL = "ta"


class ActionRiskLevel(str, Enum):
    SAFE = "safe"
    CONFIRM_REQUIRED = "confirm_required"


class ToolCallPlan(BaseModel):
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    reason: str = ""


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str = Field(default="default", min_length=1, max_length=128)
    language: LanguageCode = LanguageCode.AUTO
    source: str = Field(default="desktop", max_length=64)
    auto_execute_safe_tools: bool = True


class ChatResponse(BaseModel):
    reply: str
    language: str
    session_id: str
    model: str
    intent: str = "conversation"
    plan: List[str] = Field(default_factory=list)
    tool_executed: Optional[str] = None
    tool_result: Optional[Dict[str, Any]] = None
    requires_confirmation: bool = False
    pending_action_id: Optional[str] = None
    timestamp: str


class ExecuteRequest(BaseModel):
    tool_name: Optional[str] = None
    arguments: Dict[str, Any] = Field(default_factory=dict)
    session_id: str = Field(default="default", min_length=1, max_length=128)
    confirmed: bool = False
    pending_action_id: Optional[str] = None


class ExecuteResponse(BaseModel):
    status: str  # "success" | "confirmation_required" | "rejected" | "failed"
    tool_name: str
    result: Dict[str, Any] = Field(default_factory=dict)
    verified: bool = False
    requires_confirmation: bool = False
    pending_action_id: Optional[str] = None
    message: str


class MemoryMessage(BaseModel):
    id: int
    session_id: str
    role: str
    content: str
    language: str
    source: str
    created_at: str


class TaskItem(BaseModel):
    id: int
    title: str
    due_at: Optional[str] = None
    status: str
    created_at: str


class ActionLogItem(BaseModel):
    id: int
    session_id: str
    tool_name: str
    status: str
    verified: bool
    details: str
    created_at: str


class MemoryResponse(BaseModel):
    session_id: Optional[str]
    messages: List[MemoryMessage] = Field(default_factory=list)
    tasks: List[TaskItem] = Field(default_factory=list)
    recent_actions: List[ActionLogItem] = Field(default_factory=list)
    preferences: Dict[str, str] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: str
    assistant: str
    ollama_reachable: bool
    ollama_url: str
    model: str
    model_installed: bool
    database_ready: bool
    timestamp: str


class VisionRequest(BaseModel):
    prompt: str = Field(default="Describe what you see and answer concisely.", min_length=1, max_length=2000)
    image_base64: str = Field(..., min_length=16)
    session_id: str = Field(default="android-phone", min_length=1, max_length=128)
    language: LanguageCode = LanguageCode.AUTO


class VisionResponse(BaseModel):
    reply: str
    language: str
    extracted_text: str = ""
    vision_backend: str
    timestamp: str
