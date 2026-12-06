"""Default audio device switching via Windows IPolicyConfig."""

from __future__ import annotations

import comtypes
from pycaw.utils import AudioUtilities

from soundcontroller.domain.enums import AudioRole
from soundcontroller.domain.exceptions import ComOperationError
from soundcontroller.infrastructure.windows.com_helpers import role_to_pycaw


class PolicyDeviceSwitcher:
    """Switches Windows default audio endpoints using pycaw's IPolicyConfig wrapper."""

    def switch_default(self, device_id: str, roles: tuple[AudioRole, ...]) -> None:
        """Set device_id as the default endpoint for the specified roles."""
        if not roles:
            roles = (AudioRole.CONSOLE, AudioRole.MULTIMEDIA)
        pycaw_roles = [role_to_pycaw(r) for r in roles]
        try:
            AudioUtilities.SetDefaultDevice(device_id, roles=pycaw_roles)
        except (OSError, comtypes.COMError) as exc:
            raise ComOperationError(
                f"Failed to switch default device to {device_id}: {exc}"
            ) from exc
