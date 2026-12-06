"""Command-line interface for SoundController (Phase 1 headless control & diagnostics)."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Sequence

from soundcontroller.application.audio_service import AudioService
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind
from soundcontroller.domain.events import DomainEvent, SnapshotUpdated
from soundcontroller.domain.exceptions import SoundControllerError
from soundcontroller.infrastructure.logging_setup import configure_logging
from soundcontroller.infrastructure.windows.com_worker import ComAudioWorker


def _build_service() -> AudioService:
    return AudioService(backend_factory=lambda on_event: ComAudioWorker(on_event=on_event))


def _parse_flow(value: str | None) -> AudioFlow | None:
    if value is None:
        return None
    return AudioFlow.RENDER if value == "render" else AudioFlow.CAPTURE


def _parse_roles(value: str) -> tuple[AudioRole, ...]:
    if value == "all":
        return (AudioRole.CONSOLE, AudioRole.MULTIMEDIA, AudioRole.COMMUNICATIONS)
    if value == "default":
        return (AudioRole.CONSOLE, AudioRole.MULTIMEDIA)
    return (AudioRole(value),)


def _cmd_devices(service: AudioService, args: argparse.Namespace) -> int:
    flow = _parse_flow(args.flow)
    kind = DeviceKind(args.kind) if args.kind else None
    devices = service.list_devices(flow=flow, kind=kind)
    if not devices:
        print("No matching audio devices found.")
        return 0

    for dev in devices:
        roles = ", ".join(r.value for r in sorted(dev.default_roles, key=lambda x: x.value))
        default_tag = f" [DEFAULT: {roles}]" if roles else ""
        mute_tag = " [MUTED]" if dev.muted else ""
        print(
            f"[{dev.flow.value:<7}] [{dev.kind.value:<9}] "
            f"{dev.volume_percent:>3}%{mute_tag:<8} {dev.name}{default_tag}"
        )
        print(f"          id={dev.id}")
    return 0


def _cmd_sessions(service: AudioService, args: argparse.Namespace) -> int:
    sessions = service.list_sessions(include_system=args.all)
    if not sessions:
        print("No audio sessions found.")
        return 0

    devices_by_id = {d.id: d.name for d in service.list_devices()}
    for sess in sessions:
        dev_name = devices_by_id.get(sess.device_id, sess.device_id)
        mute_tag = " [MUTED]" if sess.muted else ""
        route_tag = ""
        if sess.routed_device_id:
            r_name = devices_by_id.get(sess.routed_device_id, sess.routed_device_id)
            route_tag = f" -> routed={r_name}"
        print(
            f"[{sess.state.name:<8}] pid={sess.pid:<6} "
            f"{sess.volume_percent:>3}%{mute_tag:<8} {sess.label:<24} "
            f"on={dev_name}{route_tag}"
        )
    return 0


def _cmd_switch(service: AudioService, args: argparse.Namespace) -> int:
    flow = _parse_flow(args.flow)
    roles = _parse_roles(args.role)
    dev = service.switch_default_device(args.device, flow=flow, roles=roles)
    role_names = ", ".join(r.value for r in roles)
    print(f"Switched default ({role_names}) -> {dev.name}")
    return 0


def _cmd_volume(service: AudioService, args: argparse.Namespace) -> int:
    flow = _parse_flow(args.flow)
    dev = service.set_device_volume(args.device, args.percent, flow=flow)
    print(f"Set volume {args.percent:.0f}% on {dev.name}")
    return 0


def _cmd_mute(service: AudioService, args: argparse.Namespace) -> int:
    flow = _parse_flow(args.flow)
    muted = not args.unmute
    dev = service.set_device_mute(args.device, muted, flow=flow)
    print(f"{'Muted' if muted else 'Unmuted'} {dev.name}")
    return 0


def _cmd_app_volume(service: AudioService, args: argparse.Namespace) -> int:
    sessions = service.set_app_volume(args.app, args.percent)
    print(f"Set volume {args.percent:.0f}% on {len(sessions)} session(s) for {args.app!r}")
    return 0


def _cmd_app_mute(service: AudioService, args: argparse.Namespace) -> int:
    muted = not args.unmute
    sessions = service.set_app_mute(args.app, muted)
    print(f"{'Muted' if muted else 'Unmuted'} {len(sessions)} session(s) for {args.app!r}")
    return 0


def _cmd_route(service: AudioService, args: argparse.Namespace) -> int:
    pids, target = service.route_app(args.app, args.target)
    dest = target.name if target else "System Default"
    print(f"Routed PID(s) {pids} -> {dest}")
    return 0


def _cmd_watch(service: AudioService, _args: argparse.Namespace) -> int:
    def _on_event(event: DomainEvent) -> None:
        if isinstance(event, SnapshotUpdated):
            print(
                f"[Snapshot] devices={len(event.snapshot.devices)} "
                f"sessions={len(event.snapshot.sessions)}"
            )
        else:
            print(f"[Event] {event}")

    unsub = service.subscribe(_on_event)
    print("Watching audio events (Ctrl+C to stop)...")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        unsub()
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="soundcontroller",
        description="Windows audio device switcher, per-app mixer, and router.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    sub = parser.add_subparsers(dest="command", required=False)

    sub.add_parser("gui", help="Launch the system tray & flyout GUI (default)")

    p_dev = sub.add_parser("devices", help="List audio input/output devices")
    p_dev.add_argument("--flow", choices=["render", "capture"], default=None)
    p_dev.add_argument("--kind", choices=["physical", "virtual", "bluetooth"], default=None)

    p_sess = sub.add_parser("sessions", help="List application audio sessions")
    p_sess.add_argument("--all", action="store_true", help="Include System Sounds")

    p_sw = sub.add_parser("switch", help="Switch default audio device")
    p_sw.add_argument("device", help="Device ID or name substring")
    p_sw.add_argument("--flow", choices=["render", "capture"], default=None)
    p_sw.add_argument(
        "--role",
        choices=["default", "all", "console", "multimedia", "communications"],
        default="default",
    )

    p_vol = sub.add_parser("volume", help="Set device master volume (0-100)")
    p_vol.add_argument("device", help="Device ID or name substring")
    p_vol.add_argument("percent", type=float, help="Volume percentage (0-100)")
    p_vol.add_argument("--flow", choices=["render", "capture"], default=None)

    p_mute = sub.add_parser("mute", help="Mute or unmute a device")
    p_mute.add_argument("device", help="Device ID or name substring")
    p_mute.add_argument("--unmute", action="store_true")
    p_mute.add_argument("--flow", choices=["render", "capture"], default=None)

    p_avol = sub.add_parser("app-volume", help="Set application volume (0-100)")
    p_avol.add_argument("app", help="App name, PID, or instance ID")
    p_avol.add_argument("percent", type=float, help="Volume percentage (0-100)")

    p_amute = sub.add_parser("app-mute", help="Mute or unmute an application")
    p_amute.add_argument("app", help="App name, PID, or instance ID")
    p_amute.add_argument("--unmute", action="store_true")

    p_route = sub.add_parser("route", help="Route application output to a device")
    p_route.add_argument("app", help="App name or PID")
    p_route.add_argument("target", help="Target device name/ID, or 'default' to reset")

    sub.add_parser("watch", help="Stream live audio device/session events")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command is None or args.command == "gui":
        from soundcontroller.ui.app import run_gui

        return run_gui(verbose=args.verbose)

    configure_logging(logging.DEBUG if args.verbose else logging.WARNING)

    service = _build_service()
    try:
        service.start()
        handlers = {
            "devices": _cmd_devices,
            "sessions": _cmd_sessions,
            "switch": _cmd_switch,
            "volume": _cmd_volume,
            "mute": _cmd_mute,
            "app-volume": _cmd_app_volume,
            "app-mute": _cmd_app_mute,
            "route": _cmd_route,
            "watch": _cmd_watch,
        }
        return handlers[args.command](service, args)
    except SoundControllerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        service.stop()


if __name__ == "__main__":
    sys.exit(main())
