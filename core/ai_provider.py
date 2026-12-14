"""AI provider abstraction layer and Google Gemini implementation via official google-genai SDK."""

from __future__ import annotations

import logging
import mimetypes
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("apex.core.ai_provider")


@dataclass(frozen=True)
class ToolDefinition:
    """Declarative schema for a tool exposed to the AI model."""

    name: str
    description: str
    parameters: dict[str, Any]
    permission_level: int = 1


@dataclass(frozen=True)
class ToolCallRequest:
    """Structured tool invocation requested by the AI model."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""
    thought_signature: Optional[bytes] = None


@dataclass
class ProviderMessage:
    """Normalized conversation turn passed to any AI provider."""

    role: str  # "user" | "assistant" | "tool"
    text: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    tool_name: str = ""
    tool_result: Optional[dict[str, Any]] = None
    raw_parts: list[Any] = field(default_factory=list)
    image_paths: list[str] = field(default_factory=list)


@dataclass
class ProviderResponse:
    """Normalized response returned by any AI provider."""

    text: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    model_used: str = ""
    provider_name: str = ""
    error: Optional[str] = None
    raw_parts: list[Any] = field(default_factory=list)


class AIProvider(ABC):
    """Abstract provider interface so local models or other APIs can be swapped in."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable provider identifier."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Active model identifier."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials/runtime for this provider are ready."""

    @abstractmethod
    def generate(
        self,
        system_prompt: str,
        messages: list[ProviderMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.7,
    ) -> ProviderResponse:
        """Run one reasoning step and return text and/or structured tool calls."""


class GeminiProvider(AIProvider):
    """Official Google Gemini API provider using google-genai SDK."""

    _EXTRA_FALLBACKS = ("gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.7-flash")

    def __init__(
        self,
        api_key: Optional[str],
        model: str = "gemini-3.5-flash",
        fallback_model: str = "gemini-3.5-flash-lite",
        timeout_ms: int = 12_000,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        self._model = model
        self._fallback_model = fallback_model
        self._timeout_ms = max(4_000, int(timeout_ms))
        self._client: Any = None
        self._exhausted_until: dict[str, float] = {}
        self._cached_tools_key: int = 0
        self._cached_tool_decls: list[Any] | None = None

    @property
    def name(self) -> str:
        return "Google Gemini"

    @property
    def model_name(self) -> str:
        return self._model

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def update_api_key(self, api_key: Optional[str]) -> None:
        """Swap the active API key and reset cached client/model cooldown state."""
        clean = (api_key or "").strip()
        self._api_key = clean or None
        self._client = None
        self._exhausted_until.clear()

    def _get_client(self) -> Any:
        if not self._api_key:
            raise RuntimeError("Gemini API key is not configured.")
        if self._client is None:
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=self._api_key,
                http_options=types.HttpOptions(timeout=self._timeout_ms),
            )
        return self._client

    def _build_contents(self, messages: list[ProviderMessage]) -> list[Any]:
        from google.genai import types

        contents: list[Any] = []
        for msg in messages:
            if msg.role == "user":
                parts: list[Any] = []
                if msg.text:
                    parts.append(types.Part.from_text(text=msg.text))
                for img_path_str in msg.image_paths:
                    p = Path(img_path_str).expanduser()
                    if p.is_file() and p.stat().st_size <= 15 * 1024 * 1024:
                        mime, _ = mimetypes.guess_type(str(p))
                        if not mime or not mime.startswith("image/"):
                            mime = "image/png"
                        try:
                            parts.append(types.Part.from_bytes(data=p.read_bytes(), mime_type=mime))
                        except OSError:
                            pass
                if not parts:
                    parts.append(types.Part.from_text(text=""))
                contents.append(types.Content(role="user", parts=parts))
            elif msg.role == "assistant":
                if msg.raw_parts:
                    contents.append(types.Content(role="model", parts=list(msg.raw_parts)))
                else:
                    parts: list[Any] = []
                    if msg.text:
                        parts.append(types.Part.from_text(text=msg.text))
                    for tc in msg.tool_calls:
                        parts.append(
                            types.Part(
                                function_call=types.FunctionCall(
                                    name=tc.name,
                                    args=tc.arguments,
                                    id=tc.call_id or None,
                                ),
                                thought_signature=tc.thought_signature,
                            )
                        )
                    if parts:
                        contents.append(types.Content(role="model", parts=parts))
            elif msg.role == "tool":
                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_function_response(
                                name=msg.tool_name,
                                response=msg.tool_result or {},
                            )
                        ],
                    )
                )
        return contents

    def _build_tools(self, tools: list[ToolDefinition] | None) -> list[Any] | None:
        if not tools:
            return None
        key = hash(tuple((t.name, len(t.description), len(t.parameters.get("properties", {}))) for t in tools))
        if self._cached_tool_decls is not None and self._cached_tools_key == key:
            return self._cached_tool_decls
        from google.genai import types

        declarations = [
            types.FunctionDeclaration(
                name=t.name,
                description=t.description,
                parameters=t.parameters,
            )
            for t in tools
        ]
        built = [types.Tool(function_declarations=declarations)]
        self._cached_tools_key = key
        self._cached_tool_decls = built
        return built

    def generate(
        self,
        system_prompt: str,
        messages: list[ProviderMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.7,
    ) -> ProviderResponse:
        if not self.is_configured():
            return ProviderResponse(
                text="",
                model_used=self._model,
                provider_name=self.name,
                error="Gemini API key is not configured. Please set GEMINI_API_KEY in ~/.config/apex/secrets.env or .env.",
            )

        from google.genai import types

        client = self._get_client()
        contents = self._build_contents(messages)
        tool_decls = self._build_tools(tools)

        models_to_try: list[str] = []
        for candidate in [self._model, self._fallback_model, *self._EXTRA_FALLBACKS]:
            if candidate and candidate not in models_to_try:
                models_to_try.append(candidate)

        now = time.monotonic()
        active_models = [m for m in models_to_try if self._exhausted_until.get(m, 0.0) <= now]
        if not active_models:
            active_models = models_to_try

        last_error = ""
        for candidate_model in active_models:
            for attempt in range(2):
                try:
                    config = types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=temperature,
                        tools=tool_decls,
                    )
                    response = client.models.generate_content(
                        model=candidate_model,
                        contents=contents,
                        config=config,
                    )
                    text_parts: list[str] = []
                    tool_calls: list[ToolCallRequest] = []
                    raw_parts: list[Any] = []

                    candidates = getattr(response, "candidates", None) or []
                    if candidates and getattr(candidates[0], "content", None):
                        raw_parts = list(candidates[0].content.parts or [])
                        for part in raw_parts:
                            if getattr(part, "text", None) and not getattr(part, "thought", False):
                                text_parts.append(part.text)
                            fc = getattr(part, "function_call", None)
                            if fc and getattr(fc, "name", None):
                                args = dict(fc.args) if getattr(fc, "args", None) else {}
                                tool_calls.append(
                                    ToolCallRequest(
                                        name=str(fc.name),
                                        arguments=args,
                                        call_id=str(getattr(fc, "id", "") or ""),
                                        thought_signature=getattr(part, "thought_signature", None),
                                    )
                                )

                    combined_text = "\n".join(text_parts).strip()
                    if not combined_text and not tool_calls and getattr(response, "text", None):
                        combined_text = str(response.text).strip()

                    return ProviderResponse(
                        text=combined_text,
                        tool_calls=tool_calls,
                        model_used=candidate_model,
                        provider_name=self.name,
                        raw_parts=raw_parts,
                    )
                except Exception as exc:
                    raw_msg = str(exc)
                    last_error = self._format_friendly_error(exc, raw_msg)
                    low = raw_msg.lower()
                    exc_type = type(exc).__name__.lower()
                    is_rate_limit = "429" in low or "resource_exhausted" in low
                    is_not_found = "404" in low or "not_found" in low
                    is_server_or_timeout = any(
                        tok in low or tok in exc_type
                        for tok in ("500", "502", "503", "504", "deadline", "unavailable", "timeout", "timed out", "servererror")
                    )
                    logger.warning("Gemini model %s attempt %d failed: %s", candidate_model, attempt + 1, type(exc).__name__)
                    if is_rate_limit or is_server_or_timeout:
                        # Cooldown slow/failing model immediately so subsequent turns route straight to healthy fallback
                        self._exhausted_until[candidate_model] = time.monotonic() + 300.0
                        if candidate_model != active_models[-1]:
                            break
                    if is_not_found:
                        self._exhausted_until[candidate_model] = time.monotonic() + 3600.0
                        if candidate_model != active_models[-1]:
                            break
                    if is_server_or_timeout and attempt == 0:
                        time.sleep(0.4)
                        continue
                    break

        return ProviderResponse(
            text="",
            model_used=self._model,
            provider_name=self.name,
            error=last_error,
        )

    @staticmethod
    def _format_friendly_error(exc: Exception, raw_msg: str) -> str:
        low = raw_msg.lower()
        if "429" in low or "resource_exhausted" in low or "quota" in low:
            return "Gemini API rate limit reached. Please wait a moment and try again."
        if "401" in low or "403" in low or "api_key" in low or "permission_denied" in low:
            return "Gemini API authentication failed. Please verify your local GEMINI_API_KEY configuration."
        if "timeout" in low or "timed out" in low or "connect" in low or "network" in low or "name resolution" in low:
            return "Network error reaching Gemini API. Check your internet connection and retry."
        if "503" in low or "unavailable" in low:
            return "Gemini service is temporarily busy. Please retry shortly."
        return f"Gemini request failed ({type(exc).__name__})."


def verify_gemini_api_key(
    api_key: str,
    model: str = "gemini-3.5-flash",
    fallback_model: str = "gemini-3.5-flash-lite",
    timeout_ms: int = 12_000,
) -> dict[str, Any]:
    """Perform a real Google Gemini API verification call without storing or logging secrets."""
    clean = (api_key or "").strip()
    if not clean:
        return {
            "ok": False,
            "status": "Invalid API Key.",
            "error": "Gemini API key cannot be empty. Paste your key from Google AI Studio and try again.",
            "model_used": "",
            "latency_ms": 0.0,
        }

    from google import genai
    from google.genai import types

    candidates: list[str] = []
    # Probe fast lite models first for sub-second API key validation, then primary/fallback
    for m in (fallback_model, "gemini-3.5-flash-lite", "gemini-2.5-flash-lite", model, "gemini-3.5-flash"):
        if m and m not in candidates:
            candidates.append(m)

    started = time.perf_counter()
    last_err_msg = ""
    is_auth_err = False
    try:
        client = genai.Client(
            api_key=clean,
            http_options=types.HttpOptions(timeout=max(4_000, int(timeout_ms))),
        )
    except Exception as exc:
        return {
            "ok": False,
            "status": "Connection Failed.",
            "error": f"Could not initialize Gemini client ({type(exc).__name__}).",
            "model_used": "",
            "latency_ms": round((time.perf_counter() - started) * 1000.0, 1),
        }

    for candidate in candidates:
        try:
            resp = client.models.generate_content(
                model=candidate,
                contents="Reply with OK",
                config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=12),
            )
            txt = (getattr(resp, "text", None) or "").strip()
            if not txt:
                cands = getattr(resp, "candidates", None) or []
                if cands and getattr(cands[0], "content", None):
                    parts = getattr(cands[0].content, "parts", None) or []
                    txt = " ".join(str(getattr(p, "text", "") or "") for p in parts).strip()
            return {
                "ok": True,
                "status": "Gemini Connected Successfully.",
                "error": "",
                "model_used": candidate,
                "reply_preview": txt[:64] or "OK",
                "latency_ms": round((time.perf_counter() - started) * 1000.0, 1),
            }
        except Exception as exc:
            raw = str(exc)
            low = raw.lower()
            is_auth_err = any(
                tok in low
                for tok in (
                    "api_key_invalid",
                    "api key not valid",
                    "invalid api key",
                    "401",
                    "403",
                    "permission_denied",
                    "unauthenticated",
                )
            )
            if is_auth_err:
                return {
                    "ok": False,
                    "status": "Invalid API Key.",
                    "error": (
                        "Google Gemini rejected this API key. Verify the key from "
                        "https://aistudio.google.com/apikey and try again."
                    ),
                    "model_used": candidate,
                    "latency_ms": round((time.perf_counter() - started) * 1000.0, 1),
                }
            last_err_msg = GeminiProvider._format_friendly_error(exc, raw)
            # Only retry next model on timeout/503/404 model unavailability
            if not any(
                tok in low or tok in type(exc).__name__.lower()
                for tok in ("404", "not_found", "500", "502", "503", "504", "timeout", "timed out", "unavailable", "servererror")
            ):
                break

    return {
        "ok": False,
        "status": "Connection Failed.",
        "error": last_err_msg or "Unable to reach Google Gemini API. Check your internet connection and retry.",
        "model_used": "",
        "latency_ms": round((time.perf_counter() - started) * 1000.0, 1),
    }
