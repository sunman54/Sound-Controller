"""Heuristic classification of physical, virtual, and Bluetooth audio endpoints."""

from __future__ import annotations

from collections.abc import Mapping

from soundcontroller.domain.enums import DeviceKind

VIRTUAL_VENDOR_HINTS: tuple[str, ...] = (
    "vb-audio",
    "voicemeeter",
    "virtual",
    "obs",
    "sonar",
    "steelseries",
    "wave link",
    "elgato",
    "krisp",
    "nvidia broadcast",
    "steam streaming",
    "parsec",
    "asus utility",
    "ai noise-canceling",
    "cable",
    "blackhole",
    "scream",
)

PHYSICAL_ENUMERATORS: frozenset[str] = frozenset({"USB", "HDAUDIO", "PCI", "ACPI"})
VIRTUAL_ENUMERATORS: frozenset[str] = frozenset({"ROOT", "SWD"})


def classify_device(
    friendly_name: str,
    enumerator_name: str = "",
    driver_desc: str = "",
    interface_name: str = "",
    overrides: Mapping[str, DeviceKind] | None = None,
    device_id: str | None = None,
) -> DeviceKind:
    """Classify an endpoint as PHYSICAL, VIRTUAL, BLUETOOTH, or UNKNOWN."""
    if overrides and device_id and device_id in overrides:
        return overrides[device_id]

    enum_upper = enumerator_name.strip().upper()
    combined = f"{friendly_name} {driver_desc} {interface_name}".lower()

    if "BTH" in enum_upper or "bluetooth" in combined:
        return DeviceKind.BLUETOOTH

    if any(hint in combined for hint in VIRTUAL_VENDOR_HINTS):
        return DeviceKind.VIRTUAL

    if enum_upper in VIRTUAL_ENUMERATORS:
        return DeviceKind.VIRTUAL

    if enum_upper in PHYSICAL_ENUMERATORS:
        return DeviceKind.PHYSICAL

    return DeviceKind.UNKNOWN
