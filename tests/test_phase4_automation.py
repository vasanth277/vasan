"""Phase 4 tests for Windows automation, sandboxing, confirmation gates, and fast intent routing."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from brain.config import BrainConfig
from brain.server import create_app


@pytest.fixture()
def phase4_env(tmp_path: Path):
    approved_dir = tmp_path / "approved"
    approved_dir.mkdir(parents=True, exist_ok=True)
    cfg = BrainConfig(
        data_dir=tmp_path / "data",
        approved_directories=[approved_dir],
        auth_token="phase4-secret-token",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        yield client, cfg, approved_dir


def test_open_application_and_website_validation(phase4_env):
    client, cfg, _approved = phase4_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    ok_app = client.post(
        "/execute",
        headers=headers,
        json={"tool_name": "open_application", "arguments": {"app_name": "notepad", "dry_run": True}},
    )
    assert ok_app.status_code == 200
    assert ok_app.json()["status"] == "success"

    bad_app = client.post(
        "/execute",
        headers=headers,
        json={"tool_name": "open_application", "arguments": {"app_name": "evil_binary.exe", "dry_run": True}},
    )
    assert bad_app.status_code == 200
    assert bad_app.json()["status"] == "failed"

    ok_web = client.post(
        "/execute",
        headers=headers,
        json={"tool_name": "open_website", "arguments": {"target": "youtube", "dry_run": True}},
    )
    assert ok_web.status_code == 200
    assert ok_web.json()["result"]["url"] == "https://www.youtube.com"

    bad_web = client.post(
        "/execute",
        headers=headers,
        json={"tool_name": "open_website", "arguments": {"target": "javascript:alert(1)", "dry_run": True}},
    )
    assert bad_web.status_code == 200
    assert bad_web.json()["status"] == "failed"


def test_folder_create_search_read_copy_and_organize(phase4_env, tmp_path: Path):
    client, cfg, approved_dir = phase4_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    # Create folder
    sub = approved_dir / "workspace"
    r_mkdir = client.post("/execute", headers=headers, json={"tool_name": "create_folder", "arguments": {"path": str(sub)}})
    assert r_mkdir.json()["status"] == "success"
    assert sub.is_dir()

    # Write files and read document
    note = sub / "notes.txt"
    note.write_text("NOVA JARVIS Phase 4 automation document test.", encoding="utf-8")
    pic = sub / "diagram.png"
    pic.write_bytes(b"png")

    r_read = client.post("/execute", headers=headers, json={"tool_name": "read_document", "arguments": {"path": str(note)}})
    assert r_read.json()["status"] == "success"
    assert "Phase 4 automation" in r_read.json()["result"]["content"]

    r_search = client.post("/execute", headers=headers, json={"tool_name": "search_files", "arguments": {"query": "notes"}})
    assert r_search.json()["result"]["count"] == 1

    # Organize files into Documents/ and Images/
    r_org = client.post("/execute", headers=headers, json={"tool_name": "organize_files", "arguments": {"directory": str(sub)}})
    assert r_org.json()["status"] == "success"
    assert (sub / "Documents" / "notes.txt").exists()
    assert (sub / "Images" / "diagram.png").exists()

    # Sandbox enforcement: reading outside approved_dir fails
    outside = tmp_path / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")
    r_deny = client.post("/execute", headers=headers, json={"tool_name": "read_document", "arguments": {"path": str(outside)}})
    assert r_deny.json()["status"] == "failed"


def test_internet_search_and_sensitive_install_confirmation(phase4_env):
    client, cfg, _approved = phase4_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    # Internet search with mocked DuckDuckGo HTML response
    html = '<div class="result"><a class="result__a" href="https://example.com">Example Title</a><a class="result__snippet">Sample snippet text.</a></div>'

    class _FakeResp:
        text = html

        def raise_for_status(self):
            return None

    with patch("desktop.automation.httpx.post", return_value=_FakeResp()):
        r_net = client.post("/execute", headers=headers, json={"tool_name": "search_internet", "arguments": {"query": "python"}})
    assert r_net.json()["status"] == "success"
    assert r_net.json()["result"]["count"] == 1

    # install_software requires confirmation before running
    r_inst1 = client.post(
        "/execute",
        headers=headers,
        json={"tool_name": "install_software", "arguments": {"package_id": "Git.Git", "dry_run": True}},
    )
    assert r_inst1.json()["requires_confirmation"] is True
    pid = r_inst1.json()["pending_action_id"]

    r_inst2 = client.post("/execute", headers=headers, json={"pending_action_id": pid, "confirmed": True})
    assert r_inst2.json()["status"] == "success"


def test_fast_route_instant_chat_without_llm(phase4_env):
    client, cfg, _approved = phase4_env
    headers = {"X-NOVA-Token": cfg.auth_token}

    # Even if Ollama is unreachable, fast deterministic commands execute immediately (<50ms)
    r = client.post("/chat", headers=headers, json={"message": "What time is it?", "session_id": "fast1"})
    assert r.status_code == 200
    assert r.json()["tool_executed"] == "get_current_time"
