"""Local AI engine powered by Ollama + Qwen3 4B with English and Tamil support."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

from brain.config import BrainConfig
from shared.commands import LanguageCode, ToolCallPlan

_TAMIL_CHAR_RE = re.compile(r"[\u0B80-\u0BFF]")
_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def detect_language(text: str, requested: LanguageCode = LanguageCode.AUTO) -> str:
    """Detect whether the input is Tamil or English."""
    if requested != LanguageCode.AUTO:
        return requested.value
    if _TAMIL_CHAR_RE.search(text):
        return "ta"
    return "en"


def strip_thinking(text: str) -> str:
    """Remove any <think>...</think> or template-prefixed ...</think> reasoning text from Qwen3."""
    cleaned = _THINK_TAG_RE.sub("", text)
    if "</think>" in cleaned.lower():
        # Ollama's Qwen3 chat template may open <think> in the prompt, leaving only </think> in the completion.
        idx = cleaned.lower().rfind("</think>")
        cleaned = cleaned[idx + len("</think>") :]
    if "<think>" in cleaned.lower():
        idx = cleaned.lower().find("<think>")
        cleaned = cleaned[:idx]
    return cleaned.strip()


def fast_route_intent(user_message: str, language: str) -> Optional[AIResponsePlan]:
    """Match unambiguous direct voice commands instantaneously (<1ms) before invoking the LLM."""
    text = user_message.strip()
    low = text.lower().rstrip(".?! ")

    if low in {"what time is it", "what is the time", "what is the current time", "current time", "tell me the time", "time"}:
        return AIResponsePlan(
            reply="Checking the current time.",
            language=language,
            intent="tool_use",
            plan=["Fetch local time"],
            tool_call=ToolCallPlan(tool_name="get_current_time", arguments={}, reason="Direct time query"),
        )

    if low in {"system status", "what is my system status", "check system status", "cpu status", "ram status"}:
        return AIResponsePlan(
            reply="Checking system status.",
            language=language,
            intent="tool_use",
            plan=["Read CPU, RAM, and disk metrics"],
            tool_call=ToolCallPlan(tool_name="get_system_status", arguments={}, reason="Direct system status query"),
        )

    if low in {"list tasks", "list my tasks", "show my tasks", "what are my tasks", "my reminders"}:
        return AIResponsePlan(
            reply="Listing your tasks.",
            language=language,
            intent="tool_use",
            plan=["Retrieve tasks from memory"],
            tool_call=ToolCallPlan(tool_name="list_tasks", arguments={}, reason="Direct task list query"),
        )

    if low.startswith("open "):
        target = text[5:].strip().rstrip(".?!")
        from desktop.automation import ALLOWED_APPS

        if target.lower() in ALLOWED_APPS:
            return AIResponsePlan(
                reply=f"Opening {target}.",
                language=language,
                intent="tool_use",
                plan=[f"Launch allowlisted application {target}"],
                tool_call=ToolCallPlan(tool_name="open_application", arguments={"app_name": target}, reason="Open app"),
            )
        if target:
            return AIResponsePlan(
                reply=f"Opening {target}.",
                language=language,
                intent="tool_use",
                plan=[f"Open website {target}"],
                tool_call=ToolCallPlan(tool_name="open_website", arguments={"target": target}, reason="Open website"),
            )

    for prefix in ("search the internet for ", "search internet for ", "search online for ", "google "):
        if low.startswith(prefix):
            query = text[len(prefix) :].strip()
            if query:
                return AIResponsePlan(
                    reply=f"Searching the internet for {query}.",
                    language=language,
                    intent="tool_use",
                    plan=[f"Search web for {query}"],
                    tool_call=ToolCallPlan(tool_name="search_internet", arguments={"query": query}, reason="Web search"),
                )

    for prefix in ("search files for ", "find file ", "find files named "):
        if low.startswith(prefix):
            query = text[len(prefix) :].strip()
            if query:
                return AIResponsePlan(
                    reply=f"Searching files for {query}.",
                    language=language,
                    intent="tool_use",
                    plan=[f"Search approved folders for {query}"],
                    tool_call=ToolCallPlan(tool_name="search_files", arguments={"query": query}, reason="File search"),
                )

    if low in {"battery", "battery status", "check battery", "how is my battery", "laptop battery"}:
        return AIResponsePlan(
            reply="Checking battery level.",
            language=language,
            intent="tool_use",
            plan=["Read battery sensor"],
            tool_call=ToolCallPlan(tool_name="get_battery_status", arguments={}, reason="Battery query"),
        )

    if low in {"take screenshot", "take a screenshot", "screenshot", "capture screen"}:
        return AIResponsePlan(
            reply="Capturing your screen.",
            language=language,
            intent="tool_use",
            plan=["Capture desktop screenshot"],
            tool_call=ToolCallPlan(tool_name="take_screenshot", arguments={}, reason="Screenshot request"),
        )

    if low in {"read clipboard", "what is on my clipboard", "clipboard", "check clipboard"}:
        return AIResponsePlan(
            reply="Checking clipboard.",
            language=language,
            intent="tool_use",
            plan=["Read Windows clipboard"],
            tool_call=ToolCallPlan(tool_name="get_clipboard", arguments={}, reason="Clipboard query"),
        )

    if low in {"running apps", "what is running", "what apps are running", "list running apps"}:
        return AIResponsePlan(
            reply="Checking running apps.",
            language=language,
            intent="tool_use",
            plan=["Inspect top running processes"],
            tool_call=ToolCallPlan(tool_name="list_running_apps", arguments={}, reason="Running apps query"),
        )

    volume_map = {
        "volume up": "up",
        "increase volume": "up",
        "turn up volume": "up",
        "volume down": "down",
        "decrease volume": "down",
        "turn down volume": "down",
        "mute": "mute",
        "mute volume": "mute",
        "unmute": "unmute",
        "unmute volume": "unmute",
    }
    if low in volume_map:
        act = volume_map[low]
        return AIResponsePlan(
            reply=f"Adjusting volume ({act}).",
            language=language,
            intent="tool_use",
            plan=[f"Set Windows volume {act}"],
            tool_call=ToolCallPlan(tool_name="control_volume", arguments={"action": act}, reason="Volume command"),
        )

    if low in {"lock screen", "lock my laptop", "lock laptop", "lock computer"}:
        return AIResponsePlan(
            reply="Requesting permission to lock your screen.",
            language=language,
            intent="tool_use",
            plan=["Confirm locking Windows screen"],
            tool_call=ToolCallPlan(tool_name="lock_screen", arguments={}, reason="Screen lock request"),
        )

    for prefix in ("add task ", "add a task ", "remind me to "):
        if low.startswith(prefix):
            title = text[len(prefix) :].strip()
            if title:
                return AIResponsePlan(
                    reply=f"Adding task: {title}.",
                    language=language,
                    intent="tool_use",
                    plan=[f"Save task '{title}'"],
                    tool_call=ToolCallPlan(tool_name="add_task", arguments={"title": title}, reason="Task creation"),
                )

    return None


@dataclass
class AIResponsePlan:
    reply: str
    language: str
    intent: str = "conversation"
    plan: List[str] = field(default_factory=list)
    tool_call: Optional[ToolCallPlan] = None


class AIEngine:
    """Interfaces with local Ollama HTTP API for natural conversation and tool planning."""

    def __init__(self, config: BrainConfig) -> None:
        self.config = config

    async def check_ollama(self) -> tuple[bool, bool]:
        """Return (ollama_reachable, model_installed)."""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.config.ollama_base_url}/api/tags")
                if resp.status_code != 200:
                    return False, False
                data = resp.json()
                models = [m.get("name", "") for m in data.get("models", [])]
                target = self.config.ollama_model
                installed = any(
                    name == target or name.startswith(f"{target}:") or target.split(":")[0] == name.split(":")[0]
                    and (":" not in target or name == target)
                    for name in models
                )
                return True, installed
        except (httpx.HTTPError, ValueError):
            return False, False

    def _build_system_prompt(
        self,
        language: str,
        tools: List[Dict[str, str]],
        preferences: Optional[Dict[str, str]] = None,
    ) -> str:
        lang_instruction = (
            "Speak naturally in warm, everyday conversational Tamil (தமிழ்), friendly and clear like a close friend helping out."
            if language == "ta"
            else "Speak naturally in warm, fluent, friendly English—like JARVIS as a trusted close friend. Keep spoken replies crisp, natural, and engaging without stiff robotic phrasing."
        )
        tools_json = json.dumps(tools, ensure_ascii=False)
        prefs_block = (
            f"\nKnown user preferences & facts: {json.dumps(preferences, ensure_ascii=False)}\n"
            if preferences
            else "\n"
        )
        return (
            "You are NOVA JARVIS, a loyal, witty, intelligent personal AI companion—like JARVIS combined with a trusted best friend. "
            f"{lang_instruction}\n"
            "Never include emojis, bullet symbols, or markdown asterisks in your replies because your answers are read aloud as speech.\n"
            "You have full access to approved tools across the user's Windows laptop and connected Android phone.\n"
            "Strict reliability rule: never claim an action succeeded unless a tool actually executed and verified it.\n"
            "You may either reply directly in warm conversation OR request one approved tool when the user asks for an action."
            f"{prefs_block}"
            f"Available approved tools: {tools_json}\n"
            "If you need to call a tool, respond ONLY with a JSON object in this exact format:\n"
            '{"intent": "tool_use", "plan": ["step 1"], "tool_call": {"tool_name": "<name>", "arguments": {...}, "reason": "<why>"}, "reply": "<friendly status message>"}\n'
            "If no tool is needed, respond with plain conversational text (no JSON wrapper needed)."
        )

    def _parse_model_output(self, raw_text: str, language: str) -> AIResponsePlan:
        cleaned = strip_thinking(raw_text)
        json_candidate: Optional[str] = None

        block_match = _JSON_BLOCK_RE.search(cleaned)
        if block_match:
            json_candidate = block_match.group(1)
        elif cleaned.startswith("{") and cleaned.endswith("}"):
            json_candidate = cleaned

        if json_candidate:
            try:
                parsed = json.loads(json_candidate)
                if isinstance(parsed, dict) and "reply" in parsed:
                    tc_raw = parsed.get("tool_call")
                    tool_call = None
                    if isinstance(tc_raw, dict) and tc_raw.get("tool_name"):
                        tool_call = ToolCallPlan(
                            tool_name=str(tc_raw["tool_name"]),
                            arguments=tc_raw.get("arguments") if isinstance(tc_raw.get("arguments"), dict) else {},
                            reason=str(tc_raw.get("reason", "")),
                        )
                    plan_items = parsed.get("plan") if isinstance(parsed.get("plan"), list) else []
                    return AIResponsePlan(
                        reply=str(parsed["reply"]).strip(),
                        language=language,
                        intent=str(parsed.get("intent", "tool_use" if tool_call else "conversation")),
                        plan=[str(p) for p in plan_items],
                        tool_call=tool_call,
                    )
            except (json.JSONDecodeError, TypeError, ValueError):
                pass

        return AIResponsePlan(
            reply=cleaned or "I am ready, sir. How can I assist you?",
            language=language,
            intent="conversation",
            plan=[],
            tool_call=None,
        )

    async def generate_reply(
        self,
        *,
        user_message: str,
        history: List[Dict[str, Any]],
        tools: List[Dict[str, str]],
        requested_language: LanguageCode = LanguageCode.AUTO,
        preferences: Optional[Dict[str, str]] = None,
    ) -> AIResponsePlan:
        language = detect_language(user_message, requested_language)
        fast_plan = fast_route_intent(user_message, language)
        if fast_plan is not None:
            return fast_plan
        system_prompt = self._build_system_prompt(language, tools, preferences=preferences)

        messages: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for item in history:
            role = item.get("role", "user")
            if role not in {"user", "assistant", "system"}:
                continue
            messages.append({"role": role, "content": str(item.get("content", ""))})
        messages.append({"role": "user", "content": user_message})

        payload = {
            "model": self.config.ollama_model,
            "messages": messages,
            "stream": False,
            "keep_alive": "30m",
            "options": {
                "temperature": 0.5,
            },
        }

        async with httpx.AsyncClient(timeout=self.config.ollama_timeout_seconds) as client:
            response = await client.post(
                f"{self.config.ollama_base_url}/api/chat",
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        content = str(data.get("message", {}).get("content", ""))
        return self._parse_model_output(content, language)

    async def warm_up(self) -> bool:
        """Pre-load the local model into RAM so first voice responses are fast."""
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    f"{self.config.ollama_base_url}/api/generate",
                    json={"model": self.config.ollama_model, "prompt": "", "keep_alive": "30m"},
                )
                return resp.status_code == 200
        except (httpx.HTTPError, ValueError):
            return False

    async def find_vision_model(self) -> Optional[str]:
        """Return an installed Ollama multimodal vision model name if present."""
        import os

        preferred = os.getenv("NOVA_VISION_MODEL", "").strip()
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.config.ollama_base_url}/api/tags")
                if resp.status_code != 200:
                    return None
                models = [str(m.get("name", "")) for m in resp.json().get("models", [])]
        except (httpx.HTTPError, ValueError):
            return None

        if preferred and preferred in models:
            return preferred
        vision_hints = ("vl", "vision", "llava", "moondream", "minicpm-v", "bakllava")
        for m in models:
            if any(h in m.lower() for h in vision_hints):
                return m
        return None

    async def analyze_vision(
        self,
        *,
        prompt: str,
        image_base64: str,
        requested_language: LanguageCode = LanguageCode.AUTO,
    ) -> tuple[str, str, str, str]:
        """Analyze an image via Ollama vision model or Windows built-in OCR + local LLM.

        Returns (reply, language, extracted_text, vision_backend).
        """
        import base64
        import tempfile
        from pathlib import Path
        from desktop.automation import ocr_image_windows

        language = detect_language(prompt, requested_language)
        vision_model = await self.find_vision_model()
        if vision_model:
            payload = {
                "model": vision_model,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt,
                        "images": [image_base64],
                    }
                ],
                "stream": False,
                "options": {"temperature": 0.3},
            }
            async with httpx.AsyncClient(timeout=self.config.ollama_timeout_seconds) as client:
                resp = await client.post(f"{self.config.ollama_base_url}/api/chat", json=payload)
                resp.raise_for_status()
                raw = str(resp.json().get("message", {}).get("content", ""))
            return strip_thinking(raw), language, "", f"ollama:{vision_model}"

        # Fallback: decode image to temp file and run built-in Windows.Media.Ocr
        raw_bytes = base64.b64decode(image_base64)
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            tmp.write(raw_bytes)
            tmp_path = Path(tmp.name)
        try:
            ocr_text = ocr_image_windows(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)

        if not ocr_text:
            msg = (
                "No readable text was detected in this image, and no multimodal vision model "
                "(such as moondream or qwen2.5vl) is installed in Ollama yet. "
                "Pull a vision model like 'ollama pull moondream' for full scene understanding."
            )
            return msg, language, "", "windows-ocr:no-text"

        lang_hint = "Respond in Tamil." if language == "ta" else "Respond concisely in English."
        llm_prompt = (
            f"The user sent a camera image with this question: {prompt}\n"
            f"Text extracted from the image via OCR:\n{ocr_text}\n"
            f"{lang_hint}"
        )
        plan = await self.generate_reply(
            user_message=llm_prompt,
            history=[],
            tools=[],
            requested_language=requested_language,
        )
        return plan.reply, language, ocr_text, f"windows-ocr+{self.config.ollama_model}"
