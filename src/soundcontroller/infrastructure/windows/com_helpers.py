"""Low-level Windows COM, WinRT HSTRING, and PropertyKey helpers."""

from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, c_uint32, c_void_p, c_wchar_p
from typing import Any

import comtypes
from comtypes import HRESULT
from pycaw.constants import EDataFlow, ERole

from soundcontroller.domain.enums import AudioFlow, AudioRole

# PropertyKey string representations produced by str(PROPERTYKEY) in pycaw
PKEY_FRIENDLY_NAME = "{A45C254E-DF1C-4EFD-8020-67D146A850E0} 14"
PKEY_DEVICE_DESC = "{A45C254E-DF1C-4EFD-8020-67D146A850E0} 2"
PKEY_ENUMERATOR_NAME = "{A45C254E-DF1C-4EFD-8020-67D146A850E0} 24"
PKEY_INTERFACE_FRIENDLY_NAME = "{026E516E-B814-414B-83CD-856D6FEF4822} 2"

DEVINTERFACE_AUDIO_RENDER = "#{e6327cad-dcec-4949-ae8a-991e976a79d2}"
DEVINTERFACE_AUDIO_CAPTURE = "#{2eef81be-33fa-4800-9670-1cd474972c3f}"
MMDEVAPI_PREFIX = r"\\?\SWD#MMDEVAPI#"

_RPC_E_CHANGED_MODE = -2147417850


def co_initialize_mta() -> bool:
    """Initialize COM in Multi-Threaded Apartment mode on the current thread.

    Returns True if CoUninitialize should be called when the thread exits.
    """
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        return True
    except OSError as exc:
        if exc.winerror == _RPC_E_CHANGED_MODE:
            return False
        raise


def co_uninitialize() -> None:
    """Uninitialize COM on the current thread."""
    comtypes.CoUninitialize()


def flow_to_pycaw(flow: AudioFlow) -> EDataFlow:
    """Convert domain AudioFlow to pycaw EDataFlow."""
    return EDataFlow.eRender if flow == AudioFlow.RENDER else EDataFlow.eCapture


def flow_from_pycaw(value: int | str) -> AudioFlow:
    """Convert pycaw EDataFlow integer or name to domain AudioFlow."""
    if isinstance(value, str):
        return AudioFlow.RENDER if "Render" in value else AudioFlow.CAPTURE
    return AudioFlow.RENDER if value == EDataFlow.eRender.value else AudioFlow.CAPTURE


def role_to_pycaw(role: AudioRole) -> ERole:
    """Convert domain AudioRole to pycaw ERole."""
    if role == AudioRole.CONSOLE:
        return ERole.eConsole
    if role == AudioRole.MULTIMEDIA:
        return ERole.eMultimedia
    return ERole.eCommunications


def role_from_pycaw(value: int | str) -> AudioRole:
    """Convert pycaw ERole integer or name to domain AudioRole."""
    if isinstance(value, str):
        if "Console" in value:
            return AudioRole.CONSOLE
        if "Multimedia" in value:
            return AudioRole.MULTIMEDIA
        return AudioRole.COMMUNICATIONS
    if value == ERole.eConsole.value:
        return AudioRole.CONSOLE
    if value == ERole.eMultimedia.value:
        return AudioRole.MULTIMEDIA
    return AudioRole.COMMUNICATIONS


def create_hstring(text: str) -> c_void_p:
    """Allocate a WinRT HSTRING via combase.dll."""
    combase: Any = ctypes.WinDLL("combase.dll")
    combase.WindowsCreateString.argtypes = [c_wchar_p, c_uint32, POINTER(c_void_p)]
    combase.WindowsCreateString.restype = HRESULT
    hstr = c_void_p()
    hr = combase.WindowsCreateString(text, len(text), byref(hstr))
    if hr != 0:
        raise OSError(f"WindowsCreateString failed with HRESULT {hr:#x}")
    return hstr


def hstring_to_str(hstr: c_void_p | int | None) -> str:
    """Read a WinRT HSTRING buffer into a Python str."""
    if not hstr:
        return ""
    combase: Any = ctypes.WinDLL("combase.dll")
    combase.WindowsGetStringRawBuffer.argtypes = [c_void_p, POINTER(c_uint32)]
    combase.WindowsGetStringRawBuffer.restype = c_wchar_p
    length = c_uint32()
    ptr = combase.WindowsGetStringRawBuffer(hstr, byref(length))
    return str(ptr) if ptr else ""


def delete_hstring(hstr: c_void_p | int | None) -> None:
    """Free a WinRT HSTRING allocated via combase.dll."""
    if hstr:
        combase: Any = ctypes.WinDLL("combase.dll")
        combase.WindowsDeleteString.argtypes = [c_void_p]
        combase.WindowsDeleteString.restype = HRESULT
        combase.WindowsDeleteString(hstr)


def to_swd_device_id(device_id: str, flow: AudioFlow) -> str:
    """Format an MMDevice endpoint ID into a WinRT SWD#MMDEVAPI device path."""
    if device_id.startswith(MMDEVAPI_PREFIX):
        return device_id
    suffix = DEVINTERFACE_AUDIO_RENDER if flow == AudioFlow.RENDER else DEVINTERFACE_AUDIO_CAPTURE
    return f"{MMDEVAPI_PREFIX}{device_id}{suffix}"


def from_swd_device_id(swd_id: str) -> str | None:
    """Extract the raw MMDevice endpoint ID from a WinRT SWD#MMDEVAPI path."""
    if not swd_id:
        return None
    result = swd_id
    if result.lower().startswith(MMDEVAPI_PREFIX.lower()):
        result = result[len(MMDEVAPI_PREFIX) :]
    for suffix in (DEVINTERFACE_AUDIO_RENDER, DEVINTERFACE_AUDIO_CAPTURE):
        if result.lower().endswith(suffix.lower()):
            result = result[: -len(suffix)]
    return result or None
