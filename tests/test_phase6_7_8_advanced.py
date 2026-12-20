"""Phase 6, 7, and 8 tests for device pairing, 'HEY NOVA' wake word, vision/OCR, and advanced tools."""

from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from brain.ai_engine import AIResponsePlan, fast_route_intent
from brain.config import BrainConfig
from brain.server import create_app
from desktop.wakeword import extract_command_after_wake, is_wake_phrase


@pytest.fixture()
def adv_env(tmp_path: Path):
    cfg = BrainConfig(
        data_dir=tmp_path / "data",
        approved_directories=[tmp_path],
        auth_token="phase678-secret-token",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, cfg


def test_device_pairing_endpoint_requires_auth_and_returns_lan_info(adv_env):
    client, cfg = adv_env
    assert client.get("/device/pairing").status_code == 401

    res = client.get("/device/pairing", headers={"X-NOVA-Token": cfg.auth_token})
    assert res.status_code == 200
    body = res.json()
    assert body["port"] == cfg.port
    assert body["token_configured"] is True
    assert body["auth_header"] == "X-NOVA-Token"
    assert len(body["candidate_urls"]) >= 1


def test_wake_word_phrase_matching():
    assert is_wake_phrase("Hey NOVA") is True
    assert is_wake_phrase("Hey, Nova, what time is it?") is True
    assert extract_command_after_wake("Hey Nova, what time is it?") == "what time is it"
    assert extract_command_after_wake("Hey Nova") == ""
    assert is_wake_phrase("ஹே நோவா") is True
    assert is_wake_phrase("Good morning computer") is False
    assert is_wake_phrase("") is False


def test_fast_route_extended_laptop_commands():
    assert fast_route_intent("Battery status", "en").tool_call.tool_name == "get_battery_status"
    assert fast_route_intent("Volume up", "en").tool_call.tool_name == "control_volume"
    assert fast_route_intent("Running apps", "en").tool_call.tool_name == "list_running_apps"
    assert fast_route_intent("Lock screen", "en").tool_call.tool_name == "lock_screen"


def test_vision_endpoint_ocr_fallback_and_no_text_honesty(adv_env):
    client, cfg = adv_env
    headers = {"X-NOVA-Token": cfg.auth_token}
    fake_img_b64 = base64.b64encode(b"\xff\xd8\xff\xe0fake-jpeg-data").decode("ascii")

    # Requires auth
    assert client.post("/vision", json={"prompt": "What is this?", "image_base64": fake_img_b64}).status_code == 401

    # OCR extracts text -> feeds local LLM
    mock_plan = AIResponsePlan(reply="The receipt total is 450 rupees.", language="en")
    with (
        patch("brain.ai_engine.AIEngine.find_vision_model", new=AsyncMock(return_value=None)),
        patch("desktop.automation.ocr_image_windows", return_value="TOTAL: Rs. 450"),
        patch("brain.ai_engine.AIEngine.generate_reply", new=AsyncMock(return_value=mock_plan)),
    ):
        r1 = client.post(
            "/vision",
            headers=headers,
            json={"prompt": "What is the total?", "image_base64": fake_img_b64},
        )
    assert r1.status_code == 200
    assert r1.json()["extracted_text"] == "TOTAL: Rs. 450"
    assert "450" in r1.json()["reply"]

    # No OCR text & no vision model -> honest message without hallucinating
    with (
        patch("brain.ai_engine.AIEngine.find_vision_model", new=AsyncMock(return_value=None)),
        patch("desktop.automation.ocr_image_windows", return_value=""),
    ):
        r2 = client.post(
            "/vision",
            headers=headers,
            json={"prompt": "What object is this?", "image_base64": fake_img_b64},
        )
    assert r2.status_code == 200
    assert r2.json()["vision_backend"] == "windows-ocr:no-text"
    assert "moondream" in r2.json()["reply"].lower()


def test_battery_status_tool(adv_env):
    client, cfg = adv_env
    res = client.post(
        "/execute",
        headers={"X-NOVA-Token": cfg.auth_token},
        json={"tool_name": "get_battery_status", "arguments": {}},
    )
    assert res.status_code == 200
    assert res.json()["status"] == "success"
    assert res.json()["verified"] is True
