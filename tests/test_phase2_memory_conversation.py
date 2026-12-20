"""Phase 2 tests for multi-turn conversation, cross-session memory, confirmation via chat, and error handling."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from brain.ai_engine import AIResponsePlan
from brain.config import BrainConfig
from brain.server import create_app
from shared.commands import ToolCallPlan


@pytest.fixture()
def phase2_env(tmp_path: Path):
    approved_dir = tmp_path / "approved"
    approved_dir.mkdir(parents=True, exist_ok=True)
    cfg = BrainConfig(
        data_dir=tmp_path / "data",
        approved_directories=[approved_dir],
        auth_token="phase2-secret-token",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, cfg, approved_dir


def test_multiturn_history_and_cross_session_preferences(phase2_env):
    client, cfg, _approved = phase2_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    captured_calls = []

    async def fake_generate_reply(**kwargs):
        captured_calls.append(kwargs)
        msg = kwargs["user_message"]
        if "remember" in msg.lower():
            return AIResponsePlan(
                reply="Saving your name.",
                language="en",
                intent="tool_use",
                plan=["Save user_name preference"],
                tool_call=ToolCallPlan(
                    tool_name="remember_fact",
                    arguments={"key": "user_name", "value": "Vasanth"},
                    reason="User asked to remember name",
                ),
            )
        return AIResponsePlan(reply="Your name is Vasanth.", language="en", intent="conversation")

    with patch("brain.ai_engine.AIEngine.generate_reply", side_effect=fake_generate_reply):
        r1 = client.post("/chat", headers=headers, json={"message": "Remember my name is Vasanth", "session_id": "sess_a"})
        assert r1.status_code == 200
        assert r1.json()["tool_executed"] == "remember_fact"

        # Second turn in same session receives turn 1 history
        r2 = client.post("/chat", headers=headers, json={"message": "What did I just ask?", "session_id": "sess_a"})
        assert r2.status_code == 200
        assert len(captured_calls[1]["history"]) == 2

        # Brand new session still receives cross-session preferences!
        r3 = client.post("/chat", headers=headers, json={"message": "Who am I?", "session_id": "sess_b"})
        assert r3.status_code == 200
        assert captured_calls[2]["preferences"] == {"user_name": "Vasanth"}

    mem = client.get("/memory", headers=headers, params={"q": "Vasanth"})
    assert mem.status_code == 200
    assert len(mem.json()["messages"]) >= 2
    assert mem.json()["preferences"] == {"user_name": "Vasanth"}


def test_chat_confirmation_and_rejection_flow(phase2_env):
    client, cfg, approved_dir = phase2_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    f1 = approved_dir / "confirm_me.txt"
    f1.write_text("bye", encoding="utf-8")
    f2 = approved_dir / "keep_me.txt"
    f2.write_text("stay", encoding="utf-8")

    plan1 = AIResponsePlan(
        reply="Requesting deletion.",
        language="en",
        intent="tool_use",
        tool_call=ToolCallPlan(tool_name="delete_file", arguments={"path": str(f1)}),
    )
    with patch("brain.ai_engine.AIEngine.generate_reply", new=AsyncMock(return_value=plan1)):
        r1 = client.post("/chat", headers=headers, json={"message": "Delete confirm_me.txt", "session_id": "c1"})
    assert r1.status_code == 200
    assert r1.json()["requires_confirmation"] is True
    assert f1.exists()

    # Confirm directly in /chat with "yes"
    r2 = client.post("/chat", headers=headers, json={"message": "Yes", "session_id": "c1"})
    assert r2.status_code == 200
    assert r2.json()["intent"] == "confirmation_approved"
    assert not f1.exists()

    # Second sensitive action cancelled via Tamil rejection "வேண்டாம்"
    plan2 = AIResponsePlan(
        reply="Requesting deletion.",
        language="ta",
        intent="tool_use",
        tool_call=ToolCallPlan(tool_name="delete_file", arguments={"path": str(f2)}),
    )
    with patch("brain.ai_engine.AIEngine.generate_reply", new=AsyncMock(return_value=plan2)):
        r3 = client.post("/chat", headers=headers, json={"message": "keep_me.txt நீக்கு", "session_id": "c2"})
    assert r3.status_code == 200
    assert r3.json()["requires_confirmation"] is True

    r4 = client.post("/chat", headers=headers, json={"message": "வேண்டாம்", "session_id": "c2"})
    assert r4.status_code == 200
    assert r4.json()["intent"] == "confirmation_rejected"
    assert f2.exists()


def test_error_handling_unknown_tool_ollama_down_and_conflicts(phase2_env):
    client, cfg, approved_dir = phase2_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    # Unknown tool never pretends success
    bad_plan = AIResponsePlan(
        reply="Done!",
        language="en",
        intent="tool_use",
        tool_call=ToolCallPlan(tool_name="nonexistent_magic_tool", arguments={}),
    )
    with patch("brain.ai_engine.AIEngine.generate_reply", new=AsyncMock(return_value=bad_plan)):
        r = client.post("/chat", headers=headers, json={"message": "Run magic", "session_id": "err1"})
    assert r.status_code == 200
    assert "did not succeed" in r.json()["reply"]

    # Ollama unreachable -> 503
    with patch("brain.ai_engine.AIEngine.generate_reply", new=AsyncMock(side_effect=httpx.ConnectError("refused"))):
        r_err = client.post("/chat", headers=headers, json={"message": "Hello", "session_id": "err1"})
    assert r_err.status_code == 503

    # Missing pending action -> 404
    assert client.post("/execute", headers=headers, json={"pending_action_id": "missing-id", "confirmed": True}).status_code == 404

    # Double resolution -> 409
    f = approved_dir / "once.txt"
    f.write_text("x", encoding="utf-8")
    p = client.post("/execute", headers=headers, json={"tool_name": "delete_file", "arguments": {"path": str(f)}, "session_id": "err2"}).json()
    pid = p["pending_action_id"]
    assert client.post("/execute", headers=headers, json={"pending_action_id": pid, "confirmed": False}).status_code == 200
    assert client.post("/execute", headers=headers, json={"pending_action_id": pid, "confirmed": True}).status_code == 409
