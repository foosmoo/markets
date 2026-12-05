"""The exception the risk tool raises, in its own leaf module to avoid cycles."""

from __future__ import annotations


class RiskMetricError(RuntimeError):
    """The analysis could not run: a source failed or returned nothing usable."""
