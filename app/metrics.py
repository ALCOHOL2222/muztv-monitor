from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class MetricSummary:
    posts: int = 0
    likes: int = 0
    comments: int = 0
    reposts: int = 0
    views: int = 0
    avg_erv_percent: float = 0.0
