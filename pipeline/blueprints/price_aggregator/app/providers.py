"""The configured provider allowlist and the parallel price search.

A search asks every *enabled and connected* app at the same time and merges the
answers into one ranked list. Catalogue data itself only ever arrives through the
signed webhooks handled in :mod:`app.webhooks`; this module never calls a
provider API.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.store import Store


class ProviderRegistry:
    """The allowlist: which instant-delivery apps this deployment may use."""

    def __init__(self, config: dict[str, Any]) -> None:
        self._providers = {
            str(entry["id"]).lower(): entry for entry in config.get("providers", [])
        }
        self.tolerance_seconds = int(config.get("webhook_tolerance_seconds", 300))

    def all(self) -> list[dict[str, Any]]:
        return [dict(entry) for entry in self._providers.values()]

    def get(self, provider_id: str) -> dict[str, Any] | None:
        entry = self._providers.get((provider_id or "").lower())
        return dict(entry) if entry else None

    def is_configured(self, provider_id: str) -> bool:
        return (provider_id or "").lower() in self._providers

    def is_enabled(self, provider_id: str) -> bool:
        entry = self.get(provider_id)
        return bool(entry and entry["enabled"])

    def enabled_ids(self) -> list[str]:
        return [pid for pid, entry in self._providers.items() if entry["enabled"]]

    def secret(self, provider_id: str) -> str:
        entry = self.get(provider_id)
        return str(entry["webhook_secret"]) if entry else ""

    def name(self, provider_id: str) -> str:
        entry = self.get(provider_id)
        return str(entry["name"]) if entry else provider_id

    def eta_minutes(self, provider_id: str) -> int:
        entry = self.get(provider_id)
        return int(entry["delivery_eta_minutes"]) if entry else 20


def search_all(
    registry: ProviderRegistry,
    store: Store,
    provider_ids: list[str],
    query: str,
    timeout_s: float = 2.0,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Query every allowed provider concurrently; return (ranked rows, errors)."""
    active = [pid for pid in provider_ids if registry.is_enabled(pid)]
    rows: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    if not active or not (query or "").strip():
        return rows, errors

    with ThreadPoolExecutor(max_workers=min(8, len(active))) as pool:
        futures = {pool.submit(store.search, [pid], query): pid for pid in active}
        for future in as_completed(futures):
            provider_id = futures[future]
            try:
                rows.extend(future.result(timeout=timeout_s))
            except Exception as exc:  # a single app failing must not fail the page
                errors[provider_id] = str(exc)

    rows.sort(key=lambda row: (row["price_cents"], row["provider_id"]))
    return rows, errors
