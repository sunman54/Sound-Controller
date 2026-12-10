"""Event-driven automation engine for app routing and device promotion rules."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from functools import partial
from typing import Protocol

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.settings_store import AppSettings
from soundcontroller.domain.automation import AutomationRule, RuleTrigger
from soundcontroller.domain.enums import DeviceState
from soundcontroller.domain.events import (
    DeviceAdded,
    DeviceStateChanged,
    DomainEvent,
    SessionCreated,
)
from soundcontroller.domain.exceptions import SoundControllerError
from soundcontroller.domain.models import AudioSession

logger = logging.getLogger("soundcontroller.application.rules")

Action = Callable[[], None]


class ActionRunner(Protocol):
    """Executes automation actions outside COM/UI callback threads."""

    def submit(self, action: Action) -> None: ...

    def stop(self) -> None: ...


class ImmediateActionRunner:
    """Synchronous runner used by unit tests."""

    def submit(self, action: Action) -> None:
        action()

    def stop(self) -> None:
        pass


class ThreadedActionRunner:
    """Single background thread executing automation actions sequentially."""

    _STOP = object()

    def __init__(self) -> None:
        self._queue: queue.Queue[Action | object] = queue.Queue()
        self._thread = threading.Thread(
            target=self._run,
            name="SoundController-Automation",
            daemon=True,
        )
        self._started = False

    def start(self) -> None:
        if not self._started:
            self._started = True
            self._thread.start()

    def submit(self, action: Action) -> None:
        if not self._started:
            self.start()
        self._queue.put(action)

    def stop(self) -> None:
        if self._started:
            self._queue.put(self._STOP)
            self._thread.join(timeout=3.0)
            self._started = False

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is self._STOP:
                return
            assert callable(item)
            try:
                item()
            except Exception:
                logger.exception("Automation action failed")


class RuleEngine:
    """Applies AutomationRules when sessions are created or devices connect."""

    def __init__(
        self,
        service: AudioService,
        settings: AppSettings,
        *,
        runner: ActionRunner | None = None,
        cooldown_seconds: float = 3.0,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self._service = service
        self._settings = settings
        self._runner = runner or ThreadedActionRunner()
        self._cooldown_seconds = cooldown_seconds
        self._on_error = on_error
        self._last_action: dict[str, float] = {}
        self._lock = threading.Lock()
        self._unsubscribe: Callable[[], None] | None = None

    def start(self) -> None:
        """Subscribe to domain events and apply app rules to current sessions."""
        if self._unsubscribe is not None:
            return
        self._unsubscribe = self._service.subscribe(self.handle_event)
        self._runner.submit(self._apply_existing_app_rules)

    def stop(self) -> None:
        """Unsubscribe and stop the action runner."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self._runner.stop()

    def handle_event(self, event: DomainEvent) -> None:
        """Queue matching automation actions for a domain event."""
        if isinstance(event, SessionCreated):
            session = event.session
            for rule in self._rules_for(RuleTrigger.APP_STARTED):
                if self._session_matches(rule, session):
                    self._runner.submit(partial(self._route_session, rule, session))
            return

        if isinstance(event, DeviceAdded):
            device_id = event.device_id
        elif isinstance(event, DeviceStateChanged):
            if event.state != DeviceState.ACTIVE:
                return
            device_id = event.device_id
        else:
            return

        for rule in self._rules_for(RuleTrigger.DEVICE_CONNECTED):
            self._runner.submit(partial(self._promote_device, rule, device_id))

    def _rules_for(self, trigger: RuleTrigger) -> list[AutomationRule]:
        return [r for r in self._settings.rules if r.enabled and r.trigger == trigger]

    def _claim(self, key: str) -> bool:
        """Return False if an identical automation action ran very recently."""
        now = time.monotonic()
        with self._lock:
            previous = self._last_action.get(key, 0.0)
            if now - previous < self._cooldown_seconds:
                return False
            self._last_action[key] = now
            return True

    @staticmethod
    def _session_matches(rule: AutomationRule, session: AudioSession) -> bool:
        needle = rule.match.strip().lower()
        if not needle:
            return False
        if needle.isdigit() and session.pid == int(needle):
            return True
        haystack = " ".join(
            (
                session.process_name,
                session.display_name,
                session.label,
                session.executable_path,
            )
        ).lower()
        return needle in haystack

    def _route_session(self, rule: AutomationRule, session: AudioSession) -> None:
        if session.is_system_sounds or session.pid <= 0:
            return
        if rule.target_device_id is None and session.routed_device_id is None:
            return
        if (
            rule.target_device_id is not None
            and session.routed_device_id is not None
            and session.routed_device_id.lower() == rule.target_device_id.lower()
        ):
            return
        if not self._claim(f"app:{rule.id}:{session.pid}"):
            return

        try:
            self._service.route_app(
                str(session.pid),
                rule.target_device_id or "default",
                flow=rule.flow,
                roles=tuple(rule.roles),
            )
            logger.info(
                "Rule %r routed %s (pid=%d) to %s",
                rule.name,
                session.label,
                session.pid,
                rule.target_device_id or "system default",
            )
        except SoundControllerError as exc:
            self._report(f"Kural uygulanamadı ({rule.name}): {exc}")

    def _promote_device(self, rule: AutomationRule, device_id: str) -> None:
        try:
            snapshot = self._service.refresh()
        except SoundControllerError as exc:
            self._report(f"Cihaz listesi yenilenemedi: {exc}")
            return

        device = next(
            (d for d in snapshot.devices if d.id.lower() == device_id.lower()),
            None,
        )
        if device is None:
            try:
                device = self._service.resolve_device(rule.match)
            except SoundControllerError:
                return
        if device.state != DeviceState.ACTIVE:
            return

        needle = rule.match.strip().lower()
        if not (
            needle == device.id.lower()
            or needle in device.name.lower()
            or needle in device_id.lower()
        ):
            return

        if set(rule.roles).issubset(device.default_roles):
            return
        if not self._claim(f"device:{rule.id}:{device.id}"):
            return

        try:
            self._service.switch_default_device(device.id, roles=tuple(rule.roles))
            logger.info("Rule %r promoted %s to default", rule.name, device.name)
        except SoundControllerError as exc:
            self._report(f"Cihaz kuralı uygulanamadı ({rule.name}): {exc}")

    def _apply_existing_app_rules(self) -> None:
        try:
            snapshot = self._service.refresh()
        except SoundControllerError as exc:
            self._report(f"Başlangıç taraması başarısız: {exc}")
            return

        rules = self._rules_for(RuleTrigger.APP_STARTED)
        for session in snapshot.sessions:
            if session.is_system_sounds or session.pid <= 0:
                continue
            for rule in rules:
                if self._session_matches(rule, session):
                    self._route_session(rule, session)

    def _report(self, message: str) -> None:
        logger.warning(message)
        if self._on_error is not None:
            try:
                self._on_error(message)
            except Exception:
                logger.exception("Rule error callback failed")
