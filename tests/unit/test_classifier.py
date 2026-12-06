"""Unit tests for physical/virtual/Bluetooth audio device classification."""

from __future__ import annotations

from soundcontroller.domain.classifier import classify_device
from soundcontroller.domain.enums import DeviceKind


def test_classify_physical_usb_and_hdaudio() -> None:
    assert (
        classify_device("Hoparlör (5- USB Audio Device)", enumerator_name="USB")
        == DeviceKind.PHYSICAL
    )
    assert (
        classify_device("LU28R55 (NVIDIA High Definition Audio)", enumerator_name="HDAUDIO")
        == DeviceKind.PHYSICAL
    )


def test_classify_virtual_vendors() -> None:
    assert (
        classify_device("Speakers (NVIDIA Broadcast)", enumerator_name="ROOT")
        == DeviceKind.VIRTUAL
    )
    assert (
        classify_device(
            "VoiceMeeter Input (VB-Audio VoiceMeeter VAIO)", enumerator_name="ROOT"
        )
        == DeviceKind.VIRTUAL
    )
    assert (
        classify_device(
            "AI Noise-Canceling Speaker (ASUS Utility)", enumerator_name="ROOT"
        )
        == DeviceKind.VIRTUAL
    )
    assert (
        classify_device("Hoparlör (Steam Streaming Speakers)", enumerator_name="ROOT")
        == DeviceKind.VIRTUAL
    )


def test_classify_bluetooth() -> None:
    assert (
        classify_device("WH-1000XM5 Stereo", enumerator_name="BTHENUM")
        == DeviceKind.BLUETOOTH
    )
    assert (
        classify_device("Bluetooth Hands-Free Audio", enumerator_name="SWD")
        == DeviceKind.BLUETOOTH
    )


def test_classify_override_takes_precedence() -> None:
    overrides = {"dev-1": DeviceKind.PHYSICAL}
    assert (
        classify_device(
            "Virtual Cable",
            enumerator_name="ROOT",
            overrides=overrides,
            device_id="dev-1",
        )
        == DeviceKind.PHYSICAL
    )
