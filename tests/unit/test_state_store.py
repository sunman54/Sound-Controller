"""Unit tests for AudioStateStore."""

from __future__ import annotations

from soundcontroller.application.state_store import AudioStateStore
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind, DeviceState, SessionState
from soundcontroller.domain.events import (
    DefaultDeviceChanged,
    DeviceVolumeChanged,
    SessionCreated,
    SessionRemoved,
    SessionVolumeChanged,
    SnapshotUpdated,
)
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot


def _sample_snapshot() -> AudioSnapshot:
    d1 = AudioDevice(
        id="dev-render-1",
        name="Speakers (USB)",
        flow=AudioFlow.RENDER,
        kind=DeviceKind.PHYSICAL,
        state=DeviceState.ACTIVE,
        volume=0.5,
        muted=False,
        default_roles=frozenset({AudioRole.CONSOLE, AudioRole.MULTIMEDIA}),
    )
    d2 = AudioDevice(
        id="dev-render-2",
        name="NVIDIA Broadcast",
        flow=AudioFlow.RENDER,
        kind=DeviceKind.VIRTUAL,
        state=DeviceState.ACTIVE,
        volume=0.8,
        muted=False,
    )
    d3 = AudioDevice(
        id="dev-cap-1",
        name="Mic (USB)",
        flow=AudioFlow.CAPTURE,
        kind=DeviceKind.PHYSICAL,
        state=DeviceState.ACTIVE,
        volume=0.9,
        muted=False,
        default_roles=frozenset(
            {AudioRole.CONSOLE, AudioRole.MULTIMEDIA, AudioRole.COMMUNICATIONS}
        ),
    )
    s1 = AudioSession(
        session_id="sess-1",
        instance_id="inst-1",
        pid=1234,
        process_name="chrome.exe",
        executable_path="C:\\Program Files\\Chrome\\chrome.exe",
        display_name="",
        device_id="dev-render-1",
        flow=AudioFlow.RENDER,
        state=SessionState.ACTIVE,
        volume=1.0,
        muted=False,
    )
    s_sys = AudioSession(
        session_id="sys",
        instance_id="inst-sys",
        pid=0,
        process_name="",
        executable_path="",
        display_name="",
        device_id="dev-render-1",
        flow=AudioFlow.RENDER,
        state=SessionState.INACTIVE,
        is_system_sounds=True,
    )
    return AudioSnapshot(
        devices=(d1, d2, d3),
        sessions=(s1, s_sys),
        default_devices={
            (AudioFlow.RENDER, AudioRole.CONSOLE): "dev-render-1",
            (AudioFlow.RENDER, AudioRole.MULTIMEDIA): "dev-render-1",
            (AudioFlow.CAPTURE, AudioRole.CONSOLE): "dev-cap-1",
        },
    )


def test_store_filters_and_queries() -> None:
    store = AudioStateStore()
    store.apply_event(SnapshotUpdated(_sample_snapshot()))

    assert len(store.list_devices(flow=AudioFlow.RENDER)) == 2
    assert len(store.list_devices(kind=DeviceKind.VIRTUAL)) == 1
    assert len(store.list_sessions(include_system=False)) == 1
    assert len(store.list_sessions(include_system=True)) == 2
    assert store.find_device("nvidia") is not None
    assert store.find_device("nvidia").id == "dev-render-2"  # type: ignore[union-attr]
    assert len(store.find_sessions("chrome")) == 1
    assert len(store.find_sessions("1234")) == 1


def test_store_incremental_events() -> None:
    store = AudioStateStore()
    store.apply_event(SnapshotUpdated(_sample_snapshot()))

    store.apply_event(DeviceVolumeChanged(device_id="dev-render-1", volume=0.25, muted=True))
    d1 = store.find_device("dev-render-1")
    assert d1 is not None
    assert d1.volume_percent == 25
    assert d1.muted is True

    store.apply_event(
        DefaultDeviceChanged(
            flow=AudioFlow.RENDER,
            role=AudioRole.MULTIMEDIA,
            device_id="dev-render-2",
        )
    )
    d2 = store.find_device("dev-render-2")
    assert d2 is not None
    assert AudioRole.MULTIMEDIA in d2.default_roles

    store.apply_event(SessionVolumeChanged(instance_id="inst-1", volume=0.4, muted=True))
    sess = store.find_sessions("1234")[0]
    assert sess.volume_percent == 40
    assert sess.muted is True

    new_sess = AudioSession(
        session_id="sess-2",
        instance_id="inst-2",
        pid=5678,
        process_name="spotify.exe",
        executable_path="",
        display_name="Spotify",
        device_id="dev-render-2",
        flow=AudioFlow.RENDER,
        state=SessionState.ACTIVE,
    )
    store.apply_event(SessionCreated(session=new_sess))
    assert len(store.find_sessions("spotify")) == 1

    store.apply_event(SessionRemoved(instance_id="inst-2"))
    assert store.find_sessions("spotify") == []
