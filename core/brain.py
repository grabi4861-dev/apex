"""APEX CORE central brain orchestrating reasoning, tool calling, verification, and error recovery."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core.ai_provider import AIProvider, ProviderMessage
from core.intent import ModePreference, analyze_intent
from core.planner import ExecutionPlan
from core.tool_router import ToolExecutionResult, ToolRouter
from personality.conversation_style import ModeType, build_system_prompt

logger = logging.getLogger("apex.core.brain")

MAX_TOOL_ITERATIONS = 8


@dataclass
class BrainReply:
    """Structured output from ApexBrain."""

    text: str
    mode: ModeType
    model_used: str
    provider_name: str
    tool_events: list[ToolExecutionResult] = field(default_factory=list)
    plan: Optional[ExecutionPlan] = None
    error: Optional[str] = None
    timings: dict[str, float] = field(default_factory=dict)
    execution_path: str = "cloud_gemini"


class ApexBrain:
    """Central intelligence engine connecting AIProvider, Personality, Memory, and ToolRouter."""

    def __init__(
        self,
        provider: AIProvider,
        tool_router: ToolRouter,
        memory_getter: Optional[Callable[[], list[tuple[str, str]]]] = None,
        context_getter: Optional[Callable[[], str]] = None,
    ) -> None:
        self.provider = provider
        self.tool_router = tool_router
        self._memory_getter = memory_getter
        self._context_getter = context_getter

    def think(
        self,
        user_text: str,
        history: list[ProviderMessage] | None = None,
        mode_override: ModePreference = "auto",
        conversation_summary: str | None = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        image_paths: list[str] | None = None,
        on_stage: Optional[Callable[[str], None]] = None,
    ) -> BrainReply:
        """Process one user turn with multi-step tool calling, vision attachments, and error recovery."""
        if on_stage:
            on_stage("UNDERSTANDING")
        analysis = analyze_intent(user_text, mode_override=mode_override)
        memories = self._memory_getter() if self._memory_getter else []
        ctx_summary = self._context_getter() if self._context_getter else ""
        system_prompt = build_system_prompt(
            mode=analysis.mode,
            personal_memories=memories,
            conversation_summary=conversation_summary,
            language_hint=analysis.language_hint,
            desktop_context=ctx_summary or None,
        )

        messages: list[ProviderMessage] = list(history or [])
        messages.append(
            ProviderMessage(
                role="user",
                text=user_text,
                image_paths=list(image_paths or []),
            )
        )

        if on_stage:
            on_stage("PLANNING")
        plan = ExecutionPlan(goal=user_text[:120])
        tool_events: list[ToolExecutionResult] = []
        tools = self.tool_router.get_definitions() or None

        model_used = self.provider.model_name
        provider_name = self.provider.name

        for step_idx in range(MAX_TOOL_ITERATIONS):
            if cancel_check and cancel_check():
                return BrainReply(
                    text="Stopped as requested.",
                    mode=analysis.mode,
                    model_used=model_used,
                    provider_name=provider_name,
                    tool_events=tool_events,
                    plan=plan,
                    error="cancelled",
                )

            response = self.provider.generate(
                system_prompt=system_prompt,
                messages=messages,
                tools=tools,
                temperature=0.7 if analysis.mode == "companion" else 0.35,
            )
            model_used = response.model_used or model_used
            provider_name = response.provider_name or provider_name

            if response.error:
                logger.error("AI provider error on step %d: %s", step_idx, response.error)
                return BrainReply(
                    text=(
                        "I ran into an issue reaching my reasoning service. "
                        f"Details: {response.error}"
                    ),
                    mode=analysis.mode,
                    model_used=model_used,
                    provider_name=provider_name,
                    tool_events=tool_events,
                    plan=plan,
                    error=response.error,
                )

            if not response.tool_calls:
                final_text = response.text or "I'm ready. How can I help you next?"
                return BrainReply(
                    text=final_text,
                    mode=analysis.mode,
                    model_used=model_used,
                    provider_name=provider_name,
                    tool_events=tool_events,
                    plan=plan,
                )

            # Record assistant tool-call turn (preserving raw_parts/thought_signature for Gemini 3.x)
            messages.append(
                ProviderMessage(
                    role="assistant",
                    text=response.text,
                    tool_calls=response.tool_calls,
                    raw_parts=response.raw_parts,
                )
            )

            for tc in response.tool_calls:
                if cancel_check and cancel_check():
                    return BrainReply(
                        text="Stopped before completing tool execution.",
                        mode=analysis.mode,
                        model_used=model_used,
                        provider_name=provider_name,
                        tool_events=tool_events,
                        plan=plan,
                        error="cancelled",
                    )

                if on_stage:
                    on_stage("EXECUTING")
                plan.add_step(f"Execute tool: {tc.name}", status="running")
                result = self.tool_router.execute(tc.name, tc.arguments)
                tool_events.append(result)
                if on_stage:
                    on_stage("VERIFYING")
                plan.mark_last("completed" if result.success else "failed")

                payload: dict[str, Any] = (
                    {"ok": True, "data": result.data}
                    if result.success
                    else {"ok": False, "error": result.error or "Unknown tool error"}
                )
                messages.append(
                    ProviderMessage(
                        role="tool",
                        tool_name=tc.name,
                        tool_result=payload,
                    )
                )

        # Fallback wrap-up if tool loop hit MAX_TOOL_ITERATIONS
        wrap_response = self.provider.generate(
            system_prompt=system_prompt,
            messages=messages,
            tools=None,
            temperature=0.4,
        )
        return BrainReply(
            text=wrap_response.text or "I completed the tool steps above. Let me know if you'd like me to continue.",
            mode=analysis.mode,
            model_used=wrap_response.model_used or model_used,
            provider_name=wrap_response.provider_name or provider_name,
            tool_events=tool_events,
            plan=plan,
            error=wrap_response.error,
        )
