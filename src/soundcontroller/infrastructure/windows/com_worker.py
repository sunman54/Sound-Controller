"""Dedicated MTA COM worker thread for safe, event-driven Windows audio operations."""

from __future__ import annotations

import contextlib
import logging
import queue
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from typing import Any

from soundcontroller.domain.commands import (
    AudioCommand,
    GetEngineInfoCmd,
    GetPeakLevelsCmd,
    RefreshSnapshotCmd,
    RouteAppCmd,
    SetDeviceMuteCmd,
    SetDeviceVolumeCmd,
    SetKindOverridesCmd,
    SetSessionMuteCmd,
    SetSessionVolumeCmd,
    ShutdownCmd,
    SwitchDefaultDeviceCmd,
)
from soundcontroller.domain.enums import AudioFlow, DeviceKind, DeviceState
from soundcontroller.domain.events import (
    DefaultDeviceChanged,
    DeviceAdded,
    DeviceRemoved,
    DeviceStateChanged,
    DomainEvent,
    EngineError,
    SessionCreated,
    SessionRemoved,
    SnapshotUpdated,
)
from soundcontroller.domain.models import AudioSnapshot, PeakLevels
from soundcontroller.infrastructure.windows.com_helpers import (
    co_initialize_mta,
    co_uninitialize,
)
from soundcontroller.infrastructure.windows.device_adapter import WindowsDeviceAdapter
from soundcontroller.infrastructure.windows.policy_adapter import PolicyDeviceSwitcher
from soundcontroller.infrastructure.windows.router_adapter import WinRTAudioRouter
from soundcontroller.infrastructure.windows.session_adapter import WindowsSessionAdapter

logger = logging.getLogger("soundcontroller.windows.worker")

_QueueItem = tuple[AudioCommand, Future[Any] | None]


class ComAudioWorker:
    """Runs all Windows COM/WinRT audio operations on a single MTA background thread."""

    def __init__(
        self,
        on_event: Callable[[DomainEvent], None],
        kind_overrides: Mapping[str, DeviceKind] | None = None,
    ) -> None:
        self._on_event = on_event
        self._kind_overrides = kind_overrides or {}
        self._queue: queue.Queue[_QueueItem] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._startup_error: BaseException | None = None
        self._stop_requested = threading.Event()

        # Worker-thread-only state
        self._device_adapter: WindowsDeviceAdapter | None = None
        self._session_adapter: WindowsSessionAdapter | None = None
        self._switcher: PolicyDeviceSwitcher | None = None
        self._router: WinRTAudioRouter | None = None
        self._raw_active_devices: dict[str, Any] = {}
        self._pending_refresh = False
        self._refresh_lock = threading.Lock()

    def start(self, timeout: float = 10.0) -> None:
        """Start the COM worker thread and wait until the initial snapshot is ready."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_requested.clear()
        self._ready.clear()
        self._startup_error = None
        self._thread = threading.Thread(
            target=self._run,
            name="SoundController-COM-Worker",
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout=timeout):
            raise TimeoutError("Timed out waiting for COM audio worker initialization.")
        if self._startup_error is not None:
            raise self._startup_error

    def stop(self, timeout: float = 5.0) -> None:
        """Gracefully shut down the COM worker thread."""
        if self._thread is None or not self._thread.is_alive():
            return
        self._stop_requested.set()
        fut: Future[None] = Future()
        self._queue.put((ShutdownCmd(), fut))
        with contextlib.suppress(Exception):
            fut.result(timeout=timeout)
        self._thread.join(timeout=timeout)
        self._thread = None

    def execute(self, command: AudioCommand, timeout: float = 10.0) -> Any:
        """Submit a command to the COM worker thread and wait for its result."""
        if self._thread is None or not self._thread.is_alive():
            raise RuntimeError("COM audio worker is not running.")
        fut: Future[Any] = Future()
        self._queue.put((command, fut))
        return fut.result(timeout=timeout)

    def _emit_from_callback(self, event: DomainEvent) -> None:
        """Forward a COM callback event and schedule a snapshot refresh if structural."""
        try:
            self._on_event(event)
            if isinstance(
                event,
                (
                    DeviceAdded,
                    DeviceRemoved,
                    DeviceStateChanged,
                    DefaultDeviceChanged,
                    SessionCreated,
                    SessionRemoved,
                ),
            ):
                self._schedule_refresh()
        except Exception as exc:
            logger.exception("Error handling callback event: %s", exc)

    def _on_session_created_callback(self, _device_id: str) -> None:
        self._schedule_refresh()

    def _schedule_refresh(self) -> None:
        with self._refresh_lock:
            if self._pending_refresh or self._stop_requested.is_set():
                return
            self._pending_refresh = True
        self._queue.put((RefreshSnapshotCmd(), None))

    def _run(self) -> None:
        did_init = False
        try:
            did_init = co_initialize_mta()
            self._router = WinRTAudioRouter()
            self._router.probe()
            self._switcher = PolicyDeviceSwitcher()
            self._device_adapter = WindowsDeviceAdapter(
                emit=self._emit_from_callback,
                kind_overrides=self._kind_overrides,
            )
            self._session_adapter = WindowsSessionAdapter(
                emit=self._emit_from_callback,
                router=self._router,
                on_session_created_trigger=self._on_session_created_callback,
            )
            self._device_adapter.start_notifications()
            snapshot = self._refresh_snapshot()
            self._on_event(SnapshotUpdated(snapshot=snapshot))
        except BaseException as exc:
            self._startup_error = exc
            self._ready.set()
            return

        self._ready.set()

        try:
            while not self._stop_requested.is_set():
                try:
                    cmd, fut = self._queue.get(timeout=0.5)
                except queue.Empty:
                    continue

                if isinstance(cmd, ShutdownCmd):
                    if fut is not None and not fut.done():
                        fut.set_result(None)
                    break

                try:
                    result = self._handle_command(cmd)
                    if fut is not None and not fut.done():
                        fut.set_result(result)
                except BaseException as exc:
                    if fut is not None and not fut.done():
                        fut.set_exception(exc)
                    else:
                        logger.error("Background command %s failed: %s", cmd, exc)
                        self._on_event(EngineError(message=str(exc)))
        finally:
            if self._session_adapter is not None:
                self._session_adapter.stop_notifications()
            if self._device_adapter is not None:
                self._device_adapter.stop_notifications()
            if did_init:
                co_uninitialize()

    def _refresh_snapshot(self) -> AudioSnapshot:
        assert self._device_adapter is not None
        assert self._session_adapter is not None
        with self._refresh_lock:
            self._pending_refresh = False

        devices, defaults, raw_active = self._device_adapter.list_devices(
            include_inactive=False,
            register_callbacks=True,
        )
        self._raw_active_devices = raw_active

        active_render = {
            d.id: raw_active[d.id]
            for d in devices
            if d.flow == AudioFlow.RENDER and d.state == DeviceState.ACTIVE and d.id in raw_active
        }
        sessions = self._session_adapter.list_sessions(
            active_render,
            register_callbacks=True,
        )
        return AudioSnapshot(
            devices=tuple(devices),
            sessions=tuple(sessions),
            default_devices=defaults,
        )

    def _handle_command(self, cmd: AudioCommand) -> Any:
        assert self._device_adapter is not None
        assert self._session_adapter is not None
        assert self._switcher is not None
        assert self._router is not None

        if isinstance(cmd, RefreshSnapshotCmd):
            snapshot = self._refresh_snapshot()
            self._on_event(SnapshotUpdated(snapshot=snapshot))
            return snapshot

        if isinstance(cmd, SwitchDefaultDeviceCmd):
            self._switcher.switch_default(cmd.device_id, cmd.roles)
            snapshot = self._refresh_snapshot()
            self._on_event(SnapshotUpdated(snapshot=snapshot))
            return snapshot

        if isinstance(cmd, SetDeviceVolumeCmd):
            self._device_adapter.set_volume(cmd.device_id, cmd.volume)
            return None

        if isinstance(cmd, SetDeviceMuteCmd):
            self._device_adapter.set_mute(cmd.device_id, cmd.muted)
            return None

        if isinstance(cmd, SetSessionVolumeCmd):
            self._session_adapter.set_volume(cmd.instance_id, cmd.volume)
            return None

        if isinstance(cmd, SetSessionMuteCmd):
            self._session_adapter.set_mute(cmd.instance_id, cmd.muted)
            return None

        if isinstance(cmd, RouteAppCmd):
            self._router.set_persisted_endpoint(cmd.pid, cmd.flow, cmd.target_device_id, cmd.roles)
            snapshot = self._refresh_snapshot()
            self._on_event(SnapshotUpdated(snapshot=snapshot))
            return snapshot

        if isinstance(cmd, GetPeakLevelsCmd):
            device_peaks = self._device_adapter.get_peaks(self._raw_active_devices)
            session_peaks = self._session_adapter.get_peaks()
            return PeakLevels(devices=device_peaks, sessions=session_peaks)

        if isinstance(cmd, GetEngineInfoCmd):
            return {
                "router_supported": self._router.is_supported,
                "worker_thread": threading.current_thread().name,
                "device_count": len(self._raw_active_devices),
            }

        if isinstance(cmd, SetKindOverridesCmd):
            self._device_adapter.set_kind_overrides(cmd.overrides)
            snapshot = self._refresh_snapshot()
            self._on_event(SnapshotUpdated(snapshot=snapshot))
            return snapshot

        return None
