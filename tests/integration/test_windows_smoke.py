"""Windows integration smoke tests for ComAudioWorker and AudioService."""

from __future__ import annotations

import sys

import pytest

from soundcontroller.application.audio_service import AudioService
from soundcontroller.domain.enums import AudioFlow, AudioRole
from soundcontroller.infrastructure.windows.com_worker import ComAudioWorker

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only smoke test")


def test_live_worker_snapshot_and_safe_switch_roundtrip() -> None:
    service = AudioService(backend_factory=lambda on_event: ComAudioWorker(on_event=on_event))
    service.start()
    try:
        devices = service.list_devices()
        assert len(devices) > 0

        peaks = service.get_peaks()
        assert isinstance(peaks.devices, dict)
        assert isinstance(peaks.sessions, dict)

        info = service.engine_info()
        assert info.get("worker_thread") == "SoundController-COM-Worker"

        render_devices = service.list_devices(flow=AudioFlow.RENDER)
        if len(render_devices) >= 2:
            snap = service.snapshot()
            original_id = snap.default_devices.get((AudioFlow.RENDER, AudioRole.COMMUNICATIONS))
            if original_id:
                other = next((d for d in render_devices if d.id != original_id), None)
                if other is not None:
                    try:
                        service.switch_default_device(other.id, roles=(AudioRole.COMMUNICATIONS,))
                        updated = service.snapshot()
                        assert (
                            updated.default_devices.get(
                                (AudioFlow.RENDER, AudioRole.COMMUNICATIONS)
                            )
                            == other.id
                        )
                    finally:
                        service.switch_default_device(
                            original_id, roles=(AudioRole.COMMUNICATIONS,)
                        )
                        restored = service.snapshot()
                        assert (
                            restored.default_devices.get(
                                (AudioFlow.RENDER, AudioRole.COMMUNICATIONS)
                            )
                            == original_id
                        )
    finally:
        service.stop()
