"""Windows Core Audio endpoint enumeration, volume/mute control, and hot-plug notifications."""

from __future__ import annotations

import contextlib
import logging
import warnings
from collections.abc import Callable, Mapping
from typing import Any

import comtypes
from pycaw.api.endpointvolume import IAudioEndpointVolume, IAudioMeterInformation
from pycaw.api.mmdeviceapi import IMMDeviceEnumerator
from pycaw.callbacks import AudioEndpointVolumeCallback, MMNotificationClient
from pycaw.constants import (
    DEVICE_STATE,
    CLSID_MMDeviceEnumerator,
    EDataFlow,
)
from pycaw.utils import AudioUtilities

from soundcontroller.domain.classifier import classify_device
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind, DeviceState
from soundcontroller.domain.events import (
    DefaultDeviceChanged,
    DeviceAdded,
    DeviceRemoved,
    DeviceStateChanged,
    DeviceVolumeChanged,
    DomainEvent,
)
from soundcontroller.domain.exceptions import ComOperationError, DeviceNotFoundError
from soundcontroller.domain.models import AudioDevice
from soundcontroller.infrastructure.windows.com_helpers import (
    PKEY_DEVICE_DESC,
    PKEY_ENUMERATOR_NAME,
    PKEY_FRIENDLY_NAME,
    PKEY_INTERFACE_FRIENDLY_NAME,
    flow_from_pycaw,
    flow_to_pycaw,
    role_from_pycaw,
    role_to_pycaw,
)

logger = logging.getLogger("soundcontroller.windows.device")


class _NotificationClient(MMNotificationClient):
    """Forwards MMDeviceEnumerator endpoint events to the worker event sink."""

    def __init__(self, emit: Callable[[DomainEvent], None]) -> None:
        super().__init__()
        self._emit = emit

    def on_device_added(self, added_device_id: str) -> None:
        self._emit(DeviceAdded(device_id=added_device_id))

    def on_device_removed(self, removed_device_id: str) -> None:
        self._emit(DeviceRemoved(device_id=removed_device_id))

    def on_device_state_changed(self, device_id: str, new_state: str, new_state_id: int) -> None:
        try:
            state = DeviceState(new_state_id)
        except ValueError:
            state = DeviceState.ACTIVE
        self._emit(DeviceStateChanged(device_id=device_id, state=state))

    def on_default_device_changed(
        self,
        flow: str,
        flow_id: int,
        role: str,
        role_id: int,
        default_device_id: str,
    ) -> None:
        self._emit(
            DefaultDeviceChanged(
                flow=flow_from_pycaw(flow_id),
                role=role_from_pycaw(role_id),
                device_id=default_device_id or "",
            )
        )


class _VolumeCallback(AudioEndpointVolumeCallback):
    """Forwards IAudioEndpointVolumeCallback notifications to the worker event sink."""

    def __init__(self, device_id: str, emit: Callable[[DomainEvent], None]) -> None:
        super().__init__()
        self._device_id = device_id
        self._emit = emit

    def on_notify(
        self,
        new_volume: float,
        new_mute: int,
        event_context: Any,
        channels: int,
        channel_volumes: list[float],
    ) -> None:
        self._emit(
            DeviceVolumeChanged(
                device_id=self._device_id,
                volume=float(new_volume),
                muted=bool(new_mute),
            )
        )


class WindowsDeviceAdapter:
    """Manages Windows audio endpoint enumeration, control, and notifications."""

    def __init__(
        self,
        emit: Callable[[DomainEvent], None],
        kind_overrides: Mapping[str, DeviceKind] | None = None,
    ) -> None:
        self._emit = emit
        self._kind_overrides = kind_overrides or {}
        self._enumerator: Any = None
        self._notif_client: _NotificationClient | None = None
        # Keep strong references to active endpoint volume & callback pairs
        self._vol_callbacks: dict[str, tuple[Any, _VolumeCallback]] = {}

    def set_kind_overrides(self, overrides: Mapping[str, DeviceKind]) -> None:
        """Replace user classification overrides used on the next enumeration."""
        self._kind_overrides = dict(overrides)

    def _get_enumerator(self) -> Any:
        if self._enumerator is None:
            self._enumerator = comtypes.CoCreateInstance(
                CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER
            )
        return self._enumerator

    def start_notifications(self) -> None:
        """Register IMMNotificationClient on the enumerator."""
        if self._notif_client is not None:
            return
        enumerator = self._get_enumerator()
        client = _NotificationClient(self._emit)
        enumerator.RegisterEndpointNotificationCallback(client)
        self._notif_client = client

    def stop_notifications(self) -> None:
        """Unregister all COM callbacks cleanly."""
        self._clear_volume_callbacks()
        if self._notif_client is not None and self._enumerator is not None:
            with contextlib.suppress(comtypes.COMError):
                self._enumerator.UnregisterEndpointNotificationCallback(self._notif_client)
            self._notif_client = None

    def _clear_volume_callbacks(self) -> None:
        for ep_vol, cb in self._vol_callbacks.values():
            with contextlib.suppress(comtypes.COMError):
                ep_vol.UnregisterControlChangeNotify(cb)
        self._vol_callbacks.clear()

    def _sync_volume_callbacks(self, active_endpoints: Mapping[str, Any]) -> None:
        """Ensure volume change callbacks are registered for all active endpoints."""
        stale = [dev_id for dev_id in self._vol_callbacks if dev_id not in active_endpoints]
        for dev_id in stale:
            ep_vol, cb = self._vol_callbacks.pop(dev_id)
            with contextlib.suppress(comtypes.COMError):
                ep_vol.UnregisterControlChangeNotify(cb)

        for dev_id, raw_dev in active_endpoints.items():
            if dev_id in self._vol_callbacks:
                continue
            try:
                iface = raw_dev.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
                ep_vol = iface.QueryInterface(IAudioEndpointVolume)
                cb = _VolumeCallback(dev_id, self._emit)
                ep_vol.RegisterControlChangeNotify(cb)
                self._vol_callbacks[dev_id] = (ep_vol, cb)
            except comtypes.COMError:
                pass

    def get_default_devices(self) -> dict[tuple[AudioFlow, AudioRole], str]:
        """Return mapping of (AudioFlow, AudioRole) -> default device ID."""
        enumerator = self._get_enumerator()
        defaults: dict[tuple[AudioFlow, AudioRole], str] = {}
        for flow in (AudioFlow.RENDER, AudioFlow.CAPTURE):
            for role in (AudioRole.CONSOLE, AudioRole.MULTIMEDIA, AudioRole.COMMUNICATIONS):
                try:
                    dev = enumerator.GetDefaultAudioEndpoint(
                        flow_to_pycaw(flow).value, role_to_pycaw(role).value
                    )
                    if dev is not None:
                        defaults[(flow, role)] = str(dev.GetId())
                except comtypes.COMError:
                    pass
        return defaults

    def list_devices(
        self,
        *,
        include_inactive: bool = False,
        register_callbacks: bool = True,
    ) -> tuple[list[AudioDevice], dict[tuple[AudioFlow, AudioRole], str], dict[str, Any]]:
        """Enumerate devices, returning (devices, defaults, raw_active_immdevices)."""
        defaults = self.get_default_devices()
        state_mask = DEVICE_STATE.MASK_ALL.value if include_inactive else DEVICE_STATE.ACTIVE.value

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            pycaw_devs = AudioUtilities.GetAllDevices(
                data_flow=EDataFlow.eAll.value,
                device_state=state_mask,
            )

        devices: list[AudioDevice] = []
        raw_active: dict[str, Any] = {}

        for pdev in pycaw_devs:
            if pdev is None:
                continue
            dev_id = str(pdev.id)
            props = pdev.properties or {}
            flow_str = str(AudioUtilities.GetEndpointDataFlow(dev_id, outputType=0))
            flow = flow_from_pycaw(flow_str)
            friendly = str(pdev.FriendlyName or props.get(PKEY_FRIENDLY_NAME) or dev_id)
            enum_name = str(props.get(PKEY_ENUMERATOR_NAME, "") or "")
            driver_desc = str(props.get(PKEY_DEVICE_DESC, "") or "")
            iface_name = str(props.get(PKEY_INTERFACE_FRIENDLY_NAME, "") or "")

            kind = classify_device(
                friendly_name=friendly,
                enumerator_name=enum_name,
                driver_desc=driver_desc,
                interface_name=iface_name,
                overrides=self._kind_overrides,
                device_id=dev_id,
            )

            try:
                state = DeviceState(int(pdev.state.value))
            except ValueError:
                state = DeviceState.ACTIVE

            roles = frozenset(
                role for (f, role), d_id in defaults.items() if f == flow and d_id == dev_id
            )

            volume = 1.0
            muted = False
            peak = 0.0
            if state == DeviceState.ACTIVE:
                raw_active[dev_id] = pdev._dev
                try:
                    iface = pdev._dev.Activate(
                        IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None
                    )
                    ep_vol = iface.QueryInterface(IAudioEndpointVolume)
                    volume = float(ep_vol.GetMasterVolumeLevelScalar())
                    muted = bool(ep_vol.GetMute())
                except comtypes.COMError:
                    pass
                try:
                    m_iface = pdev._dev.Activate(
                        IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None
                    )
                    meter = m_iface.QueryInterface(IAudioMeterInformation)
                    peak = float(meter.GetPeakValue())
                except comtypes.COMError:
                    pass

            devices.append(
                AudioDevice(
                    id=dev_id,
                    name=friendly,
                    flow=flow,
                    kind=kind,
                    state=state,
                    volume=volume,
                    muted=muted,
                    peak=peak,
                    default_roles=roles,
                    enumerator_name=enum_name,
                    driver_desc=driver_desc,
                    interface_name=iface_name,
                )
            )

        if register_callbacks:
            self._sync_volume_callbacks(raw_active)

        return devices, defaults, raw_active

    def _activate_endpoint_volume(self, device_id: str) -> Any:
        enumerator = self._get_enumerator()
        try:
            dev = enumerator.GetDevice(device_id)
        except comtypes.COMError as exc:
            raise DeviceNotFoundError(f"Audio device not found: {device_id}") from exc
        try:
            iface = dev.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
            return iface.QueryInterface(IAudioEndpointVolume)
        except comtypes.COMError as exc:
            raise ComOperationError(
                f"Cannot access volume control for device {device_id}: {exc}"
            ) from exc

    def set_volume(self, device_id: str, volume: float) -> None:
        """Set master volume scalar (0.0 - 1.0) on device_id."""
        clamped = max(0.0, min(1.0, float(volume)))
        ep_vol = self._activate_endpoint_volume(device_id)
        try:
            ep_vol.SetMasterVolumeLevelScalar(clamped, None)
        except comtypes.COMError as exc:
            raise ComOperationError(f"SetMasterVolumeLevelScalar failed: {exc}") from exc

    def set_mute(self, device_id: str, muted: bool) -> None:
        """Mute or unmute device_id."""
        ep_vol = self._activate_endpoint_volume(device_id)
        try:
            ep_vol.SetMute(int(bool(muted)), None)
        except comtypes.COMError as exc:
            raise ComOperationError(f"SetMute failed: {exc}") from exc

    def get_peaks(self, raw_active: Mapping[str, Any]) -> dict[str, float]:
        """Read current peak meter levels for active devices."""
        peaks: dict[str, float] = {}
        for dev_id, raw_dev in raw_active.items():
            try:
                m_iface = raw_dev.Activate(IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None)
                meter = m_iface.QueryInterface(IAudioMeterInformation)
                peaks[dev_id] = float(meter.GetPeakValue())
            except comtypes.COMError:
                pass
        return peaks
