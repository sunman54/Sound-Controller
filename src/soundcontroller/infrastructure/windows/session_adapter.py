"""Windows Core Audio session enumeration across all active endpoints."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable, Mapping
from typing import Any

import comtypes
import psutil
from comtypes import GUID
from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2
from pycaw.api.endpointvolume import IAudioMeterInformation
from pycaw.callbacks import AudioSessionEvents, AudioSessionNotification
from pycaw.utils import AudioSession

from soundcontroller.domain.enums import AudioFlow, AudioRole, SessionState
from soundcontroller.domain.events import (
    DomainEvent,
    SessionRemoved,
    SessionVolumeChanged,
)
from soundcontroller.domain.exceptions import ComOperationError, SessionNotFoundError
from soundcontroller.domain.models import AudioSession as DomainAudioSession
from soundcontroller.infrastructure.windows.router_adapter import WinRTAudioRouter

logger = logging.getLogger("soundcontroller.windows.session")


class _SessionNotificationBridge(AudioSessionNotification):
    """Notifies the worker when a new session is created on a render device."""

    def __init__(self, device_id: str, on_created: Callable[[str], None]) -> None:
        super().__init__()
        self._device_id = device_id
        self._on_created = on_created

    def on_session_created(self, new_session: AudioSession) -> None:
        self._on_created(self._device_id)


class _SessionEventsBridge(AudioSessionEvents):
    """Forwards per-session volume and lifecycle notifications to the worker."""

    def __init__(self, instance_id: str, emit: Callable[[DomainEvent], None]) -> None:
        super().__init__()
        self._instance_id = instance_id
        self._emit = emit

    def on_simple_volume_changed(
        self,
        new_volume: float,
        new_mute: int,
        event_context: Any,
    ) -> None:
        del event_context
        self._emit(
            SessionVolumeChanged(
                instance_id=self._instance_id,
                volume=float(new_volume),
                muted=bool(new_mute),
            )
        )

    def on_state_changed(self, new_state: str, new_state_id: int) -> None:
        del new_state
        if new_state_id == int(SessionState.EXPIRED):
            self._emit(SessionRemoved(instance_id=self._instance_id))

    def on_session_disconnected(self, disconnect_reason: str, disconnect_reason_id: int) -> None:
        del disconnect_reason, disconnect_reason_id
        self._emit(SessionRemoved(instance_id=self._instance_id))


class WindowsSessionAdapter:
    """Enumerates and controls application audio sessions across all active render devices."""

    def __init__(
        self,
        emit: Callable[[DomainEvent], None],
        router: WinRTAudioRouter,
        on_session_created_trigger: Callable[[str], None] | None = None,
    ) -> None:
        self._emit = emit
        self._router = router
        self._on_created_trigger = on_session_created_trigger
        self._proc_cache: dict[int, tuple[str, str]] = {}
        self._session_managers: dict[str, tuple[Any, _SessionNotificationBridge]] = {}
        self._active_simple_volumes: dict[str, Any] = {}
        self._active_meters: dict[str, Any] = {}
        self._session_events: dict[str, tuple[Any, _SessionEventsBridge]] = {}

    def _resolve_process(self, pid: int) -> tuple[str, str]:
        if pid <= 0:
            return ("", "")
        cached = self._proc_cache.get(pid)
        if cached is not None:
            return cached
        try:
            proc = psutil.Process(pid)
            name = proc.name()
            try:
                exe = proc.exe()
            except psutil.Error:
                exe = ""
            info = (name, exe)
            self._proc_cache[pid] = info
            return info
        except psutil.Error:
            return ("", "")

    def stop_notifications(self) -> None:
        """Unregister all session creation and per-session event listeners."""
        for mgr, cb in self._session_managers.values():
            with contextlib.suppress(comtypes.COMError):
                mgr.UnregisterSessionNotification(cb)
        self._session_managers.clear()
        self._clear_session_events()
        self._active_simple_volumes.clear()
        self._active_meters.clear()

    def _clear_session_events(self) -> None:
        for ctl, cb in self._session_events.values():
            with contextlib.suppress(comtypes.COMError):
                ctl.UnregisterAudioSessionNotification(cb)
        self._session_events.clear()

    def _sync_session_event(self, instance_id: str, ctl2: Any) -> None:
        if instance_id in self._session_events:
            return
        try:
            cb = _SessionEventsBridge(instance_id, self._emit)
            ctl2.RegisterAudioSessionNotification(cb)
            self._session_events[instance_id] = (ctl2, cb)
        except comtypes.COMError:
            pass

    def get_peaks(self) -> dict[str, float]:
        """Return live peak values for all known session instances."""
        peaks: dict[str, float] = {}
        for instance_id, meter in self._active_meters.items():
            with contextlib.suppress(comtypes.COMError):
                peaks[instance_id] = float(meter.GetPeakValue())
        return peaks

    def _sync_session_notifications(self, active_render_devices: Mapping[str, Any]) -> None:
        if self._on_created_trigger is None:
            return
        stale = [d for d in self._session_managers if d not in active_render_devices]
        for dev_id in stale:
            mgr, cb = self._session_managers.pop(dev_id)
            with contextlib.suppress(comtypes.COMError):
                mgr.UnregisterSessionNotification(cb)

        for dev_id, raw_dev in active_render_devices.items():
            if dev_id in self._session_managers:
                continue
            try:
                iface = raw_dev.Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None)
                mgr = iface.QueryInterface(IAudioSessionManager2)
                cb = _SessionNotificationBridge(dev_id, self._on_created_trigger)
                mgr.RegisterSessionNotification(cb)
                # Activating the enumerator starts notification delivery
                mgr.GetSessionEnumerator()
                self._session_managers[dev_id] = (mgr, cb)
            except comtypes.COMError:
                pass

    def list_sessions(
        self,
        active_render_devices: Mapping[str, Any],
        *,
        register_callbacks: bool = True,
    ) -> list[DomainAudioSession]:
        """Enumerate all audio sessions across every active render endpoint."""
        if register_callbacks:
            self._sync_session_notifications(active_render_devices)

        sessions: list[DomainAudioSession] = []
        new_volumes: dict[str, Any] = {}
        new_meters: dict[str, Any] = {}
        current_instances: set[str] = set()
        seen_pids: set[int] = set()
        persisted_by_pid: dict[int, str | None] = {}

        for dev_id, raw_dev in active_render_devices.items():
            try:
                iface = raw_dev.Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None)
                mgr = iface.QueryInterface(IAudioSessionManager2)
                enumerator = mgr.GetSessionEnumerator()
                count = enumerator.GetCount()
            except comtypes.COMError as exc:
                logger.debug("Session enumeration failed on %s: %#x", dev_id, exc.hresult)
                continue

            for idx in range(count):
                try:
                    ctl = enumerator.GetSession(idx)
                    if ctl is None:
                        continue
                    ctl2 = ctl.QueryInterface(IAudioSessionControl2)
                    psess = AudioSession(ctl2)

                    pid = int(psess.ProcessId)
                    if pid > 0:
                        seen_pids.add(pid)

                    is_sys = bool(ctl2.IsSystemSoundsSession() == 0)
                    session_id = str(ctl2.GetSessionIdentifier() or f"sys:{dev_id}:{idx}")
                    instance_id = str(
                        ctl2.GetSessionInstanceIdentifier() or f"{dev_id}::{pid}::{idx}"
                    )
                    display_name = str(psess.DisplayName or "")

                    try:
                        g_guid = GUID()
                        ctl2.GetGroupingParam(g_guid)
                        grouping = str(g_guid)
                    except (comtypes.COMError, TypeError):
                        grouping = ""

                    proc_name, exe_path = self._resolve_process(pid)

                    volume = 1.0
                    muted = False
                    try:
                        sv = psess.SimpleAudioVolume
                        if sv is not None:
                            volume = float(sv.GetMasterVolume())
                            muted = bool(sv.GetMute())
                            new_volumes[instance_id] = sv
                    except comtypes.COMError:
                        pass

                    peak = 0.0
                    try:
                        meter = ctl2.QueryInterface(IAudioMeterInformation)
                        peak = float(meter.GetPeakValue())
                        new_meters[instance_id] = meter
                    except comtypes.COMError:
                        pass

                    current_instances.add(instance_id)
                    self._sync_session_event(instance_id, ctl2)

                    try:
                        state = SessionState(int(psess.State))
                    except ValueError:
                        state = SessionState.INACTIVE

                    if pid > 0 and not is_sys:
                        if pid not in persisted_by_pid:
                            persisted_by_pid[pid] = self._router.get_persisted_endpoint(
                                pid, AudioFlow.RENDER, AudioRole.MULTIMEDIA
                            )
                        routed_id = persisted_by_pid[pid]
                    else:
                        routed_id = None

                    sessions.append(
                        DomainAudioSession(
                            session_id=session_id,
                            instance_id=instance_id,
                            pid=pid,
                            process_name=proc_name,
                            executable_path=exe_path,
                            display_name=display_name,
                            device_id=dev_id,
                            flow=AudioFlow.RENDER,
                            state=state,
                            volume=volume,
                            muted=muted,
                            peak=peak,
                            is_system_sounds=is_sys,
                            routed_device_id=routed_id,
                            grouping_param=grouping,
                        )
                    )
                except comtypes.COMError:
                    continue

        self._active_simple_volumes = new_volumes
        self._active_meters = new_meters

        for instance_id in [i for i in self._session_events if i not in current_instances]:
            ctl, cb = self._session_events.pop(instance_id)
            with contextlib.suppress(comtypes.COMError):
                ctl.UnregisterAudioSessionNotification(cb)

        # Prune dead PIDs from process cache
        self._proc_cache = {p: v for p, v in self._proc_cache.items() if p in seen_pids}
        return sessions

    def set_volume(self, instance_id: str, volume: float) -> None:
        """Set session volume scalar (0.0 - 1.0) for instance_id."""
        sv = self._active_simple_volumes.get(instance_id)
        if sv is None:
            raise SessionNotFoundError(f"Audio session not found: {instance_id}")
        clamped = max(0.0, min(1.0, float(volume)))
        try:
            sv.SetMasterVolume(clamped, None)
        except comtypes.COMError as exc:
            raise ComOperationError(f"SetMasterVolume failed for {instance_id}: {exc}") from exc

    def set_mute(self, instance_id: str, muted: bool) -> None:
        """Mute or unmute session instance_id."""
        sv = self._active_simple_volumes.get(instance_id)
        if sv is None:
            raise SessionNotFoundError(f"Audio session not found: {instance_id}")
        try:
            sv.SetMute(int(bool(muted)), None)
        except comtypes.COMError as exc:
            raise ComOperationError(f"SetMute failed for {instance_id}: {exc}") from exc
