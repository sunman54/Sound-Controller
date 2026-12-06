"""Per-application audio endpoint routing via Windows.Media.Internal.AudioPolicyConfig."""

from __future__ import annotations

import ctypes
import logging
from ctypes import POINTER, byref, c_uint32, c_void_p
from ctypes.wintypes import DWORD, ULONG
from typing import Any

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

from soundcontroller.domain.enums import AudioFlow, AudioRole
from soundcontroller.domain.exceptions import ComOperationError, RoutingUnsupportedError
from soundcontroller.infrastructure.windows.com_helpers import (
    create_hstring,
    delete_hstring,
    flow_to_pycaw,
    from_swd_device_id,
    hstring_to_str,
    role_to_pycaw,
    to_swd_device_id,
)

logger = logging.getLogger("soundcontroller.windows.router")

_E_INVALIDARG = -2147024809


class _IInspectable(IUnknown):
    _iid_ = GUID("{AF86E2E0-B12D-4c6a-9C5A-D7AA65101E90}")
    _methods_ = (
        COMMETHOD(
            [],
            HRESULT,
            "GetIids",
            (["out"], POINTER(ULONG), "iidCount"),
            (["out"], POINTER(POINTER(GUID)), "iids"),
        ),
        COMMETHOD([], HRESULT, "GetRuntimeClassName", (["out"], POINTER(c_void_p), "className")),
        COMMETHOD([], HRESULT, "GetTrustLevel", (["out"], POINTER(DWORD), "trustLevel")),
    )


class _IAudioPolicyConfigFactory21H2(_IInspectable):
    _iid_ = GUID("{AB3D4648-E242-459F-B02F-541C70306324}")
    _methods_ = (
        COMMETHOD([], HRESULT, "__incomplete__add_CtxVolumeChange"),
        COMMETHOD([], HRESULT, "__incomplete__remove_CtxVolumeChanged"),
        COMMETHOD([], HRESULT, "__incomplete__add_RingerVibrateStateChanged"),
        COMMETHOD([], HRESULT, "__incomplete__remove_RingerVibrateStateChange"),
        COMMETHOD([], HRESULT, "__incomplete__SetVolumeGroupGainForId"),
        COMMETHOD([], HRESULT, "__incomplete__GetVolumeGroupGainForId"),
        COMMETHOD([], HRESULT, "__incomplete__GetActiveVolumeGroupForEndpointId"),
        COMMETHOD([], HRESULT, "__incomplete__GetVolumeGroupsForEndpoint"),
        COMMETHOD([], HRESULT, "__incomplete__GetCurrentVolumeContext"),
        COMMETHOD([], HRESULT, "__incomplete__SetVolumeGroupMuteForId"),
        COMMETHOD([], HRESULT, "__incomplete__GetVolumeGroupMuteForId"),
        COMMETHOD([], HRESULT, "__incomplete__SetRingerVibrateState"),
        COMMETHOD([], HRESULT, "__incomplete__GetRingerVibrateState"),
        COMMETHOD([], HRESULT, "__incomplete__SetPreferredChatApplication"),
        COMMETHOD([], HRESULT, "__incomplete__ResetPreferredChatApplication"),
        COMMETHOD([], HRESULT, "__incomplete__GetPreferredChatApplication"),
        COMMETHOD([], HRESULT, "__incomplete__GetCurrentChatApplications"),
        COMMETHOD([], HRESULT, "__incomplete__add_ChatContextChanged"),
        COMMETHOD([], HRESULT, "__incomplete__remove_ChatContextChanged"),
        COMMETHOD(
            [],
            HRESULT,
            "SetPersistedDefaultAudioEndpoint",
            (["in"], c_uint32, "processId"),
            (["in"], c_uint32, "flow"),
            (["in"], c_uint32, "role"),
            (["in"], c_void_p, "deviceId"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetPersistedDefaultAudioEndpoint",
            (["in"], c_uint32, "processId"),
            (["in"], c_uint32, "flow"),
            (["in"], c_uint32, "role"),
            (["out"], POINTER(c_void_p), "deviceId"),
        ),
        COMMETHOD([], HRESULT, "ClearAllPersistedApplicationDefaultEndpoints"),
    )


class WinRTAudioRouter:
    """Adapter around Windows.Media.Internal.AudioPolicyConfig for per-app routing."""

    def __init__(self) -> None:
        self._factory: Any = None
        self._probed = False
        self._supported = False

    def probe(self) -> bool:
        """Probe whether the current Windows build exposes a supported AudioPolicyConfig."""
        if self._probed:
            return self._supported

        self._probed = True
        try:
            combase: Any = ctypes.WinDLL("combase.dll")
            combase.RoInitialize.argtypes = [ctypes.c_int]
            combase.RoInitialize.restype = HRESULT
            combase.RoGetActivationFactory.argtypes = [c_void_p, POINTER(GUID), POINTER(c_void_p)]
            combase.RoGetActivationFactory.restype = HRESULT
            combase.RoInitialize(1)  # RO_INIT_MULTITHREADED

            class_hstr = create_hstring("Windows.Media.Internal.AudioPolicyConfig")
            try:
                factory_ptr = c_void_p()
                hr = combase.RoGetActivationFactory(
                    class_hstr, byref(_IInspectable._iid_), byref(factory_ptr)
                )
                if hr != 0 or not factory_ptr.value:
                    logger.warning("RoGetActivationFactory(AudioPolicyConfig) failed: %#x", hr)
                    return False

                unk = ctypes.cast(factory_ptr, POINTER(IUnknown))
                self._factory = unk.QueryInterface(_IAudioPolicyConfigFactory21H2)
                self._supported = True
                return True
            finally:
                delete_hstring(class_hstr)
        except (OSError, comtypes.COMError) as exc:
            logger.warning("AudioPolicyConfig probe failed: %s", exc)
            self._supported = False
            return False

    @property
    def is_supported(self) -> bool:
        """Return True if per-app audio routing is available on this OS build."""
        return self.probe()

    def get_persisted_endpoint(
        self,
        pid: int,
        flow: AudioFlow,
        role: AudioRole = AudioRole.MULTIMEDIA,
    ) -> str | None:
        """Return the persisted target device ID for a PID, or None if using system default."""
        if pid <= 0 or not self.probe():
            return None

        try:
            out_hstr = self._factory.GetPersistedDefaultAudioEndpoint(
                pid, flow_to_pycaw(flow).value, role_to_pycaw(role).value
            )
        except comtypes.COMError as exc:
            if exc.hresult == _E_INVALIDARG:
                # Process has no registered audio policy context
                return None
            logger.debug("GetPersistedDefaultAudioEndpoint(pid=%d) error: %#x", pid, exc.hresult)
            return None

        try:
            raw = hstring_to_str(out_hstr)
        finally:
            delete_hstring(out_hstr)

        return from_swd_device_id(raw)

    def set_persisted_endpoint(
        self,
        pid: int,
        flow: AudioFlow,
        target_device_id: str | None,
        roles: tuple[AudioRole, ...] = (AudioRole.MULTIMEDIA, AudioRole.CONSOLE),
    ) -> None:
        """Route a process ID to target_device_id, or reset to system default when None."""
        if not self.probe():
            raise RoutingUnsupportedError(
                "Per-application audio routing is not supported on this Windows build."
            )

        hstr: c_void_p | int = 0
        allocated_hstr: c_void_p | None = None
        if target_device_id:
            swd_id = to_swd_device_id(target_device_id, flow)
            allocated_hstr = create_hstring(swd_id)
            hstr = allocated_hstr.value or 0

        try:
            pycaw_flow = flow_to_pycaw(flow).value
            for role in roles:
                self._factory.SetPersistedDefaultAudioEndpoint(
                    pid, pycaw_flow, role_to_pycaw(role).value, hstr
                )
        except comtypes.COMError as exc:
            raise ComOperationError(
                f"Failed to route pid={pid} to {target_device_id or '<default>'}: {exc}"
            ) from exc
        finally:
            if allocated_hstr is not None:
                delete_hstring(allocated_hstr)
