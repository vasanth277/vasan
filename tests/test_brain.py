"""Phase 1 tests for NOVA JARVIS AI Brain endpoints, memory, tools, and security."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from brain.ai_engine import AIResponsePlan, detect_language, strip_thinking
from brain.config import BrainConfig
from brain.server import create_app
from shared.commands import LanguageCode, ToolCallPlan


@pytest.fixture()
def test_env(tmp_path: Path):
    approved_dir = tmp_path / "approved"
    approved_dir.mkdir(parents=True, exist_ok=True)
    cfg = BrainConfig(
        data_dir=tmp_path / "data",
        approved_directories=[approved_dir],
        auth_token="test-secret-token-12345",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, cfg, approved_dir


def test_language_detection_and_strip_thinking():
    assert detect_language("Hello NOVA", LanguageCode.AUTO) == "en"
    assert detect_language("வணக்கம் நோவா, நேரம் என்ன?", LanguageCode.AUTO) == "ta"
    assert strip_thinking("<think>internal thoughts</think>Good morning, sir.") == "Good morning, sir."
    assert strip_thinking("internal reasoning without opening tag</think>\n\nHello. I am Nova Jarvis.") == "Hello. I am Nova Jarvis."


def test_health_endpoint(test_env):
    client, _cfg, _approved = test_env
    with patch("brain.ai_engine.AIEngine.check_ollama", new=AsyncMock(return_value=(True, True))):
        res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    assert body["database_ready"] is True
    assert body["ollama_reachable"] is True
    assert body["model_installed"] is True


def test_auth_required_for_protected_endpoints(test_env):
    client, _cfg, _approved = test_env
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    assert client.post("/execute", json={"tool_name": "get_current_time"}).status_code == 401
    assert client.get("/memory").status_code == 401


def test_chat_conversation_and_memory_persistence(test_env):
    client, cfg, _approved = test_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    mock_plan = AIResponsePlan(
        reply="வணக்கம்! நான் நோவா ஜார்விஸ். உங்களுக்கு எப்படி உதவலாம்?",
        language="ta",
        intent="conversation",
        plan=[],
        tool_call=None,
    )
    with patch("brain.ai_engine.AIEngine.generate_reply", new=AsyncMock(return_value=mock_plan)):
        res = client.post(
            "/chat",
            headers=headers,
            json={"message": "வணக்கம் நோவா", "session_id": "s1"},
        )
    assert res.status_code == 200
    data = res.json()
    assert data["language"] == "ta"
    assert "நோவா" in data["reply"]

    mem_res = client.get("/memory", headers=headers, params={"session_id": "s1"})
    assert mem_res.status_code == 200
    messages = mem_res.json()["messages"]
    assert len(messages) == 2
    assert messages[0]["role"] == "user"
    assert messages[1]["role"] == "assistant"


def test_execute_safe_tools_and_task_verification(test_env):
    client, cfg, _approved = test_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    time_res = client.post(
        "/execute",
        headers=headers,
        json={"tool_name": "get_current_time", "arguments": {}, "session_id": "s2"},
    )
    assert time_res.status_code == 200
    assert time_res.json()["status"] == "success"
    assert time_res.json()["verified"] is True

    add_res = client.post(
        "/execute",
        headers=headers,
        json={"tool_name": "add_task", "arguments": {"title": "Test NOVA Phase 1"}, "session_id": "s2"},
    )
    assert add_res.status_code == 200
    assert add_res.json()["verified"] is True

    mem_res = client.get("/memory", headers=headers, params={"session_id": "s2"})
    assert any(t["title"] == "Test NOVA Phase 1" for t in mem_res.json()["tasks"])


def test_sensitive_delete_requires_confirmation_and_sandbox(test_env, tmp_path: Path):
    client, cfg, approved_dir = test_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    target_file = approved_dir / "temp_note.txt"
    target_file.write_text("delete me", encoding="utf-8")

    # Step 1: Without confirmation -> blocked with pending_action_id
    res1 = client.post(
        "/execute",
        headers=headers,
        json={"tool_name": "delete_file", "arguments": {"path": str(target_file)}, "session_id": "s3"},
    )
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["status"] == "confirmation_required"
    assert body1["requires_confirmation"] is True
    assert target_file.exists()

    # Step 2: Confirm with pending_action_id -> deleted and verified
    res2 = client.post(
        "/execute",
        headers=headers,
        json={"pending_action_id": body1["pending_action_id"], "confirmed": True},
    )
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["status"] == "success"
    assert body2["verified"] is True
    assert not target_file.exists()

    # Step 3: Path outside approved directory -> rejected
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("protected", encoding="utf-8")
    res3 = client.post(
        "/execute",
        headers=headers,
        json={
            "tool_name": "delete_file",
            "arguments": {"path": str(outside_file)},
            "confirmed": True,
            "session_id": "s3",
        },
    )
    assert res3.status_code == 200
    assert res3.json()["status"] == "failed"
    assert outside_file.exists()


def test_chat_tool_use_flow(test_env):
    client, cfg, _approved = test_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    mock_plan = AIResponsePlan(
        reply="Checking system status.",
        language="en",
        intent="tool_use",
        plan=["Check CPU and memory"],
        tool_call=ToolCallPlan(tool_name="get_system_status", arguments={}, reason="User asked status"),
    )
    with patch("brain.ai_engine.AIEngine.generate_reply", new=AsyncMock(return_value=mock_plan)):
        res = client.post(
            "/chat",
            headers=headers,
            json={"message": "What is my system status?", "session_id": "s4"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["tool_executed"] == "get_system_status"
    assert "ram_total_gb" in body["tool_result"]
