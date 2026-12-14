"""Lightweight multi-step task planner for APEX CORE."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PlanStep:
    description: str
    status: str = "pending"  # pending | running | completed | failed


@dataclass
class ExecutionPlan:
    goal: str
    steps: list[PlanStep] = field(default_factory=list)

    def add_step(self, description: str, status: str = "pending") -> PlanStep:
        step = PlanStep(description=description, status=status)
        self.steps.append(step)
        return step

    def mark_last(self, status: str) -> None:
        if self.steps:
            self.steps[-1].status = status

    def summary_lines(self) -> list[str]:
        return [f"[{s.status}] {s.description}" for s in self.steps]
