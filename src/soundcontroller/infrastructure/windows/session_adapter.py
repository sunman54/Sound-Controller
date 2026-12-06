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
from pycaw.callbacks import AudioSessionNotification
from pycaw.utils import AudioSession

from soundcontroller.domain.enums import AudioFlow, AudioRole, SessionState
from soundcontroller.domain.events import DomainEvent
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
        """Unregister all IAudioSessionNotification listeners."""
        for mgr, cb in self._session_managers.values():
            with contextlib.suppress(comtypes.COMError):
                mgr.UnregisterSessionNotification(cb)
        self._session_managers.clear()
        self._active_simple_volumes.clear()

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

                    sv = psess.SimpleAudioVolume
                    volume = float(sv.GetMasterVolume()) if sv is not None else 1.0
                    muted = bool(sv.GetMute()) if sv is not None else False
                    if sv is not None:
                        new_volumes[instance_id] = sv

                    peak = 0.0
                    try:
                        meter = ctl2.QueryInterface(IAudioMeterInformation)
                        peak = float(meter.GetPeakValue())
                    except comtypes.COMError:
                        pass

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
