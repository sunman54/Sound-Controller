"""Pydantic models for profiles, automation rules, and hotkey actions."""

from __future__ import annotations

import uuid
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator

from soundcontroller.domain.enums import AudioFlow, AudioRole


def _new_id() -> str:
    return uuid.uuid4().hex


class HotkeyAction(StrEnum):
    """Built-in actions that can be bound to a global hotkey."""

    CYCLE_OUTPUT = "cycle_output"
    TOGGLE_OUTPUT_MUTE = "toggle_output_mute"
    TOGGLE_MIC_MUTE = "toggle_mic_mute"
    OPEN_FLYOUT = "open_flyout"
    OPEN_SETTINGS = "open_settings"


class RuleTrigger(StrEnum):
    """What starts an automation rule."""

    APP_STARTED = "app_started"
    DEVICE_CONNECTED = "device_connected"


class AppRoute(BaseModel):
    """A saved per-application route inside an audio profile."""

    app: str = Field(min_length=1)
    target_device_id: str | None = None
    volume_percent: int | None = Field(default=None, ge=0, le=100)
    muted: bool | None = None


class AudioProfile(BaseModel):
    """A named bundle of default devices, device volumes, and app routes."""

    id: str = Field(default_factory=_new_id)
    name: str = Field(min_length=1, max_length=120)
    output_device_id: str | None = None
    input_device_id: str | None = None
    roles: list[AudioRole] = Field(
        default_factory=lambda: [AudioRole.CONSOLE, AudioRole.MULTIMEDIA]
    )
    device_volumes: dict[str, int] = Field(default_factory=dict)
    app_routes: list[AppRoute] = Field(default_factory=list)

    @field_validator("device_volumes")
    @classmethod
    def _clamp_volumes(cls, value: dict[str, int]) -> dict[str, int]:
        return {dev_id: max(0, min(100, int(pct))) for dev_id, pct in value.items()}


class AutomationRule(BaseModel):
    """Event-driven automation: route apps or promote a device on connect."""

    id: str = Field(default_factory=_new_id)
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    trigger: RuleTrigger = RuleTrigger.APP_STARTED
    match: str = Field(min_length=1, max_length=200)
    target_device_id: str | None = None
    flow: AudioFlow = AudioFlow.RENDER
    roles: list[AudioRole] = Field(
        default_factory=lambda: [AudioRole.MULTIMEDIA, AudioRole.CONSOLE]
    )


__all__ = [
    "AppRoute",
    "AudioProfile",
    "AutomationRule",
    "HotkeyAction",
    "RuleTrigger",
]
