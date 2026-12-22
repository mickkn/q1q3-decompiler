"""
:File:      q1q3/model.py

:Details:   Defines conversion errors and collects metrics, tool stages,
            and manual-review findings in JSON and text reports.

:Date:      2026-12-22
:Author:    Mick K
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
import json

ProgressCallback = Callable[[str, str, int | None, int | None], None]


class ConversionError(ValueError):
    """An actionable input, conversion, or toolchain error."""


@dataclass
class Report:
    source: str
    status: str = "running"
    metrics: dict = field(default_factory=dict)
    textures: list = field(default_factory=list)
    entities: list = field(default_factory=list)
    stages: list = field(default_factory=list)
    issues: dict = field(default_factory=dict)
    error: str | None = None

    def warn(self, code: str, message: str, subject: str = "") -> None:
        issue = self.issues.setdefault(code, {"message": message, "count": 0, "examples": []})
        issue["count"] += 1
        if subject and subject not in issue["examples"] and len(issue["examples"]) < 30:
            issue["examples"].append(subject)

    def write(self, directory: Path) -> None:
        data = {
            "source": self.source,
            "status": self.status,
            "metrics": self.metrics,
            "textures": self.textures,
            "entities": self.entities,
            "stages": self.stages,
            "issues": self.issues,
            "error": self.error,
        }
        (directory / "report.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        lines = [f"Conversion: {self.status}", f"Source: {self.source}", ""]
        if self.error:
            lines += [f"ERROR: {self.error}", ""]
        lines += [f"{key}: {value}" for key, value in self.metrics.items()]
        lines += ["", "MANUAL REVIEW"]
        for code, issue in self.issues.items():
            lines.append(f"[{code}] {issue['message']} (occurrences: {issue['count']})")
            lines.extend(f"  {item}" for item in issue["examples"])
        if not self.issues:
            lines.append("No automated findings. In-engine collision and gameplay review is still required.")
        (directory / "report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
