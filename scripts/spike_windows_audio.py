"""Phase 0 Spike: Verify Windows Core Audio capabilities in pure Python.

Tests:
1. Enumerate all Render & Capture endpoints and inspect properties (Physical vs Virtual hints).
2. Enumerate active audio sessions across ALL active Render devices (not just default).
3. Verify IPolicyConfig default device switching capability.
4. Probe WinRT AudioPolicyConfig factory for per-app audio routing on Windows 10/11.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import subprocess
import sys
import time
import warnings
from ctypes import POINTER, byref, c_uint32, c_void_p, c_wchar_p
from ctypes.wintypes import DWORD, ULONG

# Must be set before importing comtypes so the main thread initializes as MTA.
sys.coinit_flags = 0x0  # COINIT_MULTITHREADED

import comtypes  # noqa: E402
import psutil  # noqa: E402
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown  # noqa: E402
from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2  # noqa: E402
from pycaw.api.endpointvolume import IAudioEndpointVolume, IAudioMeterInformation  # noqa: E402
from pycaw.api.mmdeviceapi import IMMDeviceEnumerator  # noqa: E402
from pycaw.api.policyconfig import IPolicyConfig, IPolicyConfigVista  # noqa: E402
from pycaw.constants import (  # noqa: E402
    DEVICE_STATE,
    CLSID_CPolicyConfigClient,
    CLSID_MMDeviceEnumerator,
    EDataFlow,
    ERole,
)
from pycaw.utils import AudioSession, AudioUtilities  # noqa: E402

# Known Windows PropertyKeys (fmtid, pid) formatted as str(PROPERTYKEY) in pycaw
PKEY_FRIENDLY_NAME = "{A45C254E-DF1C-4EFD-8020-67D146A850E0} 14"
PKEY_DEVICE_DESC = "{A45C254E-DF1C-4EFD-8020-67D146A850E0} 2"
PKEY_ENUMERATOR_NAME = "{A45C254E-DF1C-4EFD-8020-67D146A850E0} 24"
PKEY_INTERFACE_FRIENDLY_NAME = "{026E516E-B814-414B-83CD-856D6FEF4822} 2"

VIRTUAL_VENDOR_HINTS = (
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
    "cable",
    "steam streaming",
    "parsec",
)


def classify_device_hint(props: dict[str, object], friendly_name: str) -> str:
    """Return a heuristic Physical/Virtual/Bluetooth tag from endpoint properties."""
    enum_name = str(props.get(PKEY_ENUMERATOR_NAME, "") or "").upper()
    desc = str(props.get(PKEY_DEVICE_DESC, "") or "").lower()
    iface = str(props.get(PKEY_INTERFACE_FRIENDLY_NAME, "") or "").lower()
    combined = f"{friendly_name.lower()} {desc} {iface}"

    if any(hint in combined for hint in VIRTUAL_VENDOR_HINTS):
        return f"VIRTUAL (hint, enum={enum_name or '?'})"
    if enum_name in {"ROOT", "SWD"} and "mmdevapi" not in combined:
        return f"VIRTUAL? (enum={enum_name})"
    if "BTH" in enum_name or "bluetooth" in combined:
        return f"BLUETOOTH (enum={enum_name})"
    return f"PHYSICAL (enum={enum_name or '?'})"


def get_default_ids(enumerator: IMMDeviceEnumerator) -> dict[tuple[str, str], str]:
    """Return mapping of (flow_name, role_name) -> default device ID."""
    defaults: dict[tuple[str, str], str] = {}
    for flow in (EDataFlow.eRender, EDataFlow.eCapture):
        for role in (ERole.eConsole, ERole.eMultimedia, ERole.eCommunications):
            try:
                dev = enumerator.GetDefaultAudioEndpoint(flow.value, role.value)
                if dev is not None:
                    defaults[(flow.name, role.name)] = dev.GetId()
            except comtypes.COMError:
                pass
    return defaults


def inspect_devices_and_sessions() -> None:
    """Print endpoints, defaults, master volumes, and per-device sessions."""
    enumerator = comtypes.CoCreateInstance(
        CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER
    )
    defaults = get_default_ids(enumerator)

    print("=== DEFAULT ENDPOINTS ===")
    for (flow_name, role_name), dev_id in defaults.items():
        print(f"  {flow_name:<9} / {role_name:<16} -> {dev_id}")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        all_devices = AudioUtilities.GetAllDevices(
            data_flow=EDataFlow.eAll.value,
            device_state=DEVICE_STATE.ACTIVE.value,
        )

    print(f"\n=== ACTIVE AUDIO ENDPOINTS ({len(all_devices)}) ===")
    for dev in all_devices:
        flow_name = str(AudioUtilities.GetEndpointDataFlow(dev.id, outputType=0))
        flow_val = EDataFlow[flow_name].value if flow_name in EDataFlow.__members__ else -1
        props = dev.properties or {}
        name = dev.FriendlyName or str(props.get(PKEY_FRIENDLY_NAME, "<Unknown>"))
        kind = classify_device_hint(props, name)

        roles = [
            role_name
            for (f_name, role_name), d_id in defaults.items()
            if f_name == flow_name and d_id == dev.id
        ]
        role_badge = f" [DEFAULT: {', '.join(roles)}]" if roles else ""

        vol_str = "N/A"
        peak_str = "N/A"
        try:
            ep_vol = dev._dev.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
            ep_vol = ep_vol.QueryInterface(IAudioEndpointVolume)
            scalar = ep_vol.GetMasterVolumeLevelScalar()
            muted = bool(ep_vol.GetMute())
            vol_str = f"{scalar * 100:.0f}% (muted={muted})"
        except comtypes.COMError as exc:
            vol_str = f"err({exc.hresult:#x})"

        try:
            meter = dev._dev.Activate(IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None)
            meter = meter.QueryInterface(IAudioMeterInformation)
            peak_str = f"{meter.GetPeakValue():.3f}"
        except comtypes.COMError:
            pass

        print(f"\n- [{flow_name}] {name}{role_badge}")
        print(f"  ID: {dev.id}")
        print(f"  Class: {kind} | Volume: {vol_str} | Peak: {peak_str}")

        # Enumerate sessions on active Render devices
        if flow_val == EDataFlow.eRender.value:
            try:
                mgr_ptr = dev._dev.Activate(
                    IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None
                )
                mgr = mgr_ptr.QueryInterface(IAudioSessionManager2)
                session_enum = mgr.GetSessionEnumerator()
                count = session_enum.GetCount()
                if count > 0:
                    print(f"  Sessions ({count}):")
                for idx in range(count):
                    ctl = session_enum.GetSession(idx)
                    if ctl is None:
                        continue
                    ctl2 = ctl.QueryInterface(IAudioSessionControl2)
                    sess = AudioSession(ctl2)
                    proc_name = sess.Process.name() if sess.Process else "<System/Dead>"
                    pid = sess.ProcessId
                    sv = sess.SimpleAudioVolume
                    s_vol = f"{sv.GetMasterVolume() * 100:.0f}%" if sv else "?"
                    s_mute = bool(sv.GetMute()) if sv else "?"
                    state_names = {0: "Inactive", 1: "Active", 2: "Expired"}
                    s_state = state_names.get(sess.State, str(sess.State))
                    print(
                        f"    * pid={pid:<6} proc={proc_name:<24} "
                        f"state={s_state:<8} vol={s_vol:<4} mute={s_mute}"
                    )
            except comtypes.COMError as exc:
                print(f"  Sessions error: {exc.hresult:#x}")


def probe_policy_config() -> None:
    """Verify IPolicyConfig instantiation without altering user settings."""
    print("\n=== POLICY CONFIG PROBE (Default Device Switching) ===")
    for cls in (IPolicyConfig, IPolicyConfigVista):
        try:
            obj = comtypes.CoCreateInstance(
                CLSID_CPolicyConfigClient, cls, comtypes.CLSCTX_ALL
            )
            print(f"  OK: {cls.__name__} instantiated ({obj})")
        except (OSError, comtypes.COMError) as exc:
            print(f"  FAIL: {cls.__name__} -> {exc}")


# Candidate WinRT IAudioPolicyConfigFactory IIDs across Windows 10/11 builds
AUDIO_POLICY_CONFIG_IIDS = {
    "Win10_1803_to_20H2 (IAudioPolicyConfigFactoryVariantForDownlevel)": GUID(
        "{2a59116d-6c4f-45e0-a74f-707e3fef9258}"
    ),
    "Win11_21H2+ (IAudioPolicyConfigFactoryVariantFor21H2)": GUID(
        "{ab3d4648-e242-459f-b02f-541c70306324}"
    ),
}


class IInspectable(IUnknown):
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


class IAudioPolicyConfigFactoryVariantFor21H2(IInspectable):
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


def _create_hstring(text: str) -> c_void_p:
    combase = ctypes.WinDLL("combase.dll")
    combase.WindowsCreateString.argtypes = [c_wchar_p, c_uint32, POINTER(c_void_p)]
    combase.WindowsCreateString.restype = HRESULT
    hstr = c_void_p()
    hr = combase.WindowsCreateString(text, len(text), byref(hstr))
    if hr != 0:
        raise OSError(f"WindowsCreateString failed: {hr:#x}")
    return hstr


def _hstring_to_str(hstr: c_void_p | int | None) -> str:
    if not hstr:
        return ""
    combase = ctypes.WinDLL("combase.dll")
    combase.WindowsGetStringRawBuffer.argtypes = [c_void_p, POINTER(c_uint32)]
    combase.WindowsGetStringRawBuffer.restype = c_wchar_p
    length = c_uint32()
    ptr = combase.WindowsGetStringRawBuffer(hstr, byref(length))
    return ptr or ""


def _delete_hstring(hstr: c_void_p | int | None) -> None:
    if hstr:
        combase = ctypes.WinDLL("combase.dll")
        combase.WindowsDeleteString.argtypes = [c_void_p]
        combase.WindowsDeleteString.restype = HRESULT
        combase.WindowsDeleteString(hstr)


def _get_audio_policy_factory() -> IAudioPolicyConfigFactoryVariantFor21H2:
    combase = ctypes.WinDLL("combase.dll")
    combase.RoInitialize.argtypes = [ctypes.c_int]
    combase.RoInitialize.restype = HRESULT
    combase.RoGetActivationFactory.argtypes = [c_void_p, POINTER(GUID), POINTER(c_void_p)]
    combase.RoGetActivationFactory.restype = HRESULT
    combase.RoInitialize(1)

    class_hstr = _create_hstring("Windows.Media.Internal.AudioPolicyConfig")
    try:
        factory_ptr = c_void_p()
        hr = combase.RoGetActivationFactory(
            class_hstr, byref(IInspectable._iid_), byref(factory_ptr)
        )
        if hr != 0 or not factory_ptr.value:
            raise OSError(f"RoGetActivationFactory failed: {hr:#x}")
        unk = ctypes.cast(factory_ptr, POINTER(IUnknown))
        return unk.QueryInterface(IAudioPolicyConfigFactoryVariantFor21H2)
    finally:
        _delete_hstring(class_hstr)


def test_default_device_switch() -> None:
    """Safely test IPolicyConfig switching on eCommunications and restore immediately."""
    print("\n=== TEST: DEFAULT DEVICE SWITCHING (ROUND-TRIP) ===")
    enumerator = comtypes.CoCreateInstance(
        CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        render_devs = AudioUtilities.GetAllDevices(
            data_flow=EDataFlow.eRender.value,
            device_state=DEVICE_STATE.ACTIVE.value,
        )
    if len(render_devs) < 2:
        print("  SKIP: Need at least 2 active render devices to test switching.")
        return

    original_id = enumerator.GetDefaultAudioEndpoint(
        EDataFlow.eRender.value, ERole.eCommunications.value
    ).GetId()
    target_dev = next((d for d in render_devs if d.id != original_id), None)
    assert target_dev is not None

    print(f"  Original eCommunications: {original_id}")
    print(f"  Temporary switch target : {target_dev.id} ({target_dev.FriendlyName})")
    try:
        AudioUtilities.SetDefaultDevice(target_dev.id, roles=[ERole.eCommunications])
        current_id = enumerator.GetDefaultAudioEndpoint(
            EDataFlow.eRender.value, ERole.eCommunications.value
        ).GetId()
        print(f"  Verified switched ID    : {current_id} (match={current_id == target_dev.id})")
        if current_id != target_dev.id:
            raise RuntimeError("Default device did not change as expected!")
    finally:
        AudioUtilities.SetDefaultDevice(original_id, roles=[ERole.eCommunications])
        restored_id = enumerator.GetDefaultAudioEndpoint(
            EDataFlow.eRender.value, ERole.eCommunications.value
        ).GetId()
        print(f"  Restored original ID    : {restored_id} (match={restored_id == original_id})")


def test_per_app_routing() -> None:
    """Test SetPersistedDefaultAudioEndpoint / GetPersistedDefaultAudioEndpoint on a PID."""
    print("\n=== TEST: PER-APP AUDIO ROUTING (SILENT AUDIO SESSION ROUND-TRIP) ===")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        render_devs = AudioUtilities.GetAllDevices(
            data_flow=EDataFlow.eRender.value,
            device_state=DEVICE_STATE.ACTIVE.value,
        )
    if len(render_devs) < 2:
        print("  SKIP: Need at least 2 active render devices.")
        return

    enumerator = comtypes.CoCreateInstance(
        CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER
    )
    default_id = enumerator.GetDefaultAudioEndpoint(
        EDataFlow.eRender.value, ERole.eMultimedia.value
    ).GetId()
    target_dev = next((d for d in render_devs if d.id != default_id), render_devs[0])
    factory = _get_audio_policy_factory()

    # Spawn a silent child process that opens waveOut (zero sound, real Audio Session)
    child_code = (
        "import ctypes, os, time\n"
        "from ctypes import Structure, byref, c_void_p\n"
        "from ctypes.wintypes import WORD, DWORD\n"
        "class WAVEFORMATEX(Structure):\n"
        "    _fields_=[('wFormatTag',WORD),('nChannels',WORD),('nSamplesPerSec',DWORD),"
        "('nAvgBytesPerSec',DWORD),('nBlockAlign',WORD),('wBitsPerSample',WORD),('cbSize',WORD)]\n"
        "winmm = ctypes.WinDLL('winmm.dll')\n"
        "h = c_void_p()\n"
        "w = WAVEFORMATEX(1, 2, 44100, 176400, 4, 16, 0)\n"
        "rc = winmm.waveOutOpen(byref(h), 0xFFFFFFFF, byref(w), 0, 0, 0)\n"
        "print(f'READY {rc} {os.getpid()}', flush=True)\n"
        "time.sleep(8)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", child_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    pid: int | None = None
    try:
        ready_line = proc.stdout.readline().strip() if proc.stdout else ""
        if not ready_line.startswith("READY"):
            err = proc.stderr.read() if proc.stderr else ""
            raise RuntimeError(f"Child failed to open silent audio session: {ready_line!r} {err}")

        parts = ready_line.split()
        pid = int(parts[2]) if len(parts) >= 3 else proc.pid
        swd_id = (
            rf"\\?\SWD#MMDEVAPI#{target_dev.id}"
            r"#{e6327cad-dcec-4949-ae8a-991e976a79d2}"
        )
        print(f"  Audio Session PID: {pid} -> Target: {target_dev.FriendlyName}")
        print(f"  SWD Endpoint ID  : {swd_id}")

        # Give AudioSrv a brief moment to register the session
        time.sleep(0.3)
        spk = AudioUtilities.GetSpeakers()
        mgr = spk.AudioSessionManager
        se = mgr.GetSessionEnumerator()
        sess_pids = [
            AudioSession(se.GetSession(i).QueryInterface(IAudioSessionControl2)).ProcessId
            for i in range(se.GetCount())
        ]
        print(f"  Child PID in Speakers sessions? {pid in sess_pids}")

        hstr_dev = _create_hstring(swd_id)
        try:
            factory.SetPersistedDefaultAudioEndpoint(
                pid, EDataFlow.eRender.value, ERole.eMultimedia.value, hstr_dev.value
            )
            factory.SetPersistedDefaultAudioEndpoint(
                pid, EDataFlow.eRender.value, ERole.eConsole.value, hstr_dev.value
            )
        finally:
            _delete_hstring(hstr_dev)

        out_hstr = factory.GetPersistedDefaultAudioEndpoint(
            pid, EDataFlow.eRender.value, ERole.eMultimedia.value
        )
        try:
            persisted = _hstring_to_str(out_hstr)
        finally:
            _delete_hstring(out_hstr)

        print(f"  Read back persisted ID: {persisted!r}")

        # Reset persisted routing back to system default (NULL HSTRING)
        factory.SetPersistedDefaultAudioEndpoint(
            pid, EDataFlow.eRender.value, ERole.eMultimedia.value, c_void_p(0)
        )
        factory.SetPersistedDefaultAudioEndpoint(
            pid, EDataFlow.eRender.value, ERole.eConsole.value, c_void_p(0)
        )

        out_reset = factory.GetPersistedDefaultAudioEndpoint(
            pid, EDataFlow.eRender.value, ERole.eMultimedia.value
        )
        try:
            reset_val = _hstring_to_str(out_reset)
        finally:
            _delete_hstring(out_reset)

        print(f"  After reset to default: {reset_val!r}")
        success = (target_dev.id.lower() in persisted.lower()) and (reset_val == "")
        print(f"  ROUND-TRIP SUCCESS    : {success}")
    finally:
        for target_pid in {proc.pid, pid}:
            if target_pid:
                with contextlib.suppress(psutil.Error):
                    psutil.Process(target_pid).terminate()
        proc.wait(timeout=5)


def probe_audio_policy_config_winrt() -> None:
    """Probe Windows.Media.Internal.AudioPolicyConfig factory & supported IIDs."""
    print("\n=== WINRT AUDIO POLICY CONFIG PROBE (Per-App Routing) ===")
    combase = ctypes.WinDLL("combase.dll")
    combase.RoInitialize.argtypes = [ctypes.c_int]
    combase.RoInitialize.restype = HRESULT
    combase.RoGetActivationFactory.argtypes = [c_void_p, POINTER(GUID), POINTER(c_void_p)]
    combase.RoGetActivationFactory.restype = HRESULT

    # RO_INIT_MULTITHREADED = 1 (ignore RPC_E_CHANGED_MODE if already initialized)
    ro_hr = combase.RoInitialize(1)
    print(f"  RoInitialize(MTA) -> {ro_hr:#x}")

    class_hstr = _create_hstring("Windows.Media.Internal.AudioPolicyConfig")
    try:
        # First request IInspectable so we can enumerate GetIids()!
        factory_ptr = c_void_p()
        hr = combase.RoGetActivationFactory(
            class_hstr, byref(IInspectable._iid_), byref(factory_ptr)
        )
        print(f"  RoGetActivationFactory(IInspectable) -> hr={hr:#x}, ptr={factory_ptr.value}")
        if hr != 0 or not factory_ptr.value:
            return

        inspectable = ctypes.cast(factory_ptr, POINTER(IInspectable))
        try:
            iid_count, iids_ptr = inspectable.GetIids()
            print(f"  Factory exposes {iid_count} runtime IID(s):")
            for idx in range(iid_count):
                print(f"    [{idx}] {iids_ptr[idx]}")
        except Exception as exc:
            print(f"  GetIids() error: {exc}")

        # QueryInterface against known IIDs
        unk = ctypes.cast(factory_ptr, POINTER(IUnknown))
        for label, iid in AUDIO_POLICY_CONFIG_IIDS.items():
            try:
                res = unk.QueryInterface(IUnknown, iid)
                print(f"  QueryInterface [{label}] -> SUPPORTED ({res})")
            except comtypes.COMError as exc:
                print(f"  QueryInterface [{label}] -> NOT supported ({exc.hresult:#x})")
    finally:
        _delete_hstring(class_hstr)


def diag_persisted_pids() -> None:
    """Read-only check of GetPersistedDefaultAudioEndpoint across processes and active sessions."""
    import psutil

    factory = _get_audio_policy_factory()
    print("\n=== DIAG: GetPersistedDefaultAudioEndpoint ON PROCESSES ===")
    for proc in psutil.process_iter(["pid", "name"]):
        if proc.info["name"] in ("chrome.exe", "explorer.exe"):
            pid = proc.info["pid"]
            try:
                h = factory.GetPersistedDefaultAudioEndpoint(pid, 0, 1)
                print(f"  pid={pid:<6} {proc.info['name']:<14} -> OK: {_hstring_to_str(h)!r}")
                _delete_hstring(h)
            except comtypes.COMError as exc:
                print(f"  pid={pid:<6} {proc.info['name']:<14} -> ERR: {exc.hresult:#x}")


def main() -> int:
    parser = argparse.ArgumentParser(description="SoundController Phase 0 Spike")
    parser.add_argument(
        "mode",
        nargs="?",
        default="all",
        choices=["all", "inspect", "probe", "test-switch", "test-route", "diag"],
        help="Which spike checks to run",
    )
    args = parser.parse_args()

    com_initialized = False
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        com_initialized = True
    except OSError as exc:
        # S_FALSE (1) or RPC_E_CHANGED_MODE (-2147417850) means COM already initialized
        if exc.winerror != -2147417850:
            raise
    try:
        if args.mode in ("all", "inspect"):
            inspect_devices_and_sessions()
        if args.mode in ("all", "probe"):
            probe_policy_config()
            probe_audio_policy_config_winrt()
        if args.mode in ("all", "test-switch"):
            test_default_device_switch()
        if args.mode in ("all", "test-route"):
            test_per_app_routing()
        if args.mode == "diag":
            diag_persisted_pids()
    finally:
        if com_initialized:
            comtypes.CoUninitialize()
    return 0


if __name__ == "__main__":
    sys.exit(main())
