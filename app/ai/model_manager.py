"""Lightweight registry for AI model managers."""

from typing import Any

_MANAGERS: dict[str, Any] = {}


def register(name: str, manager: Any) -> None:
    _MANAGERS[name] = manager


def get(name: str):
    return _MANAGERS.get(name)


def all_managers() -> dict[str, Any]:
    return dict(_MANAGERS)
