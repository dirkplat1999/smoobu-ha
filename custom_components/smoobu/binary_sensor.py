"""Binary sensors for Smoobu."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SmoobuConfigEntry, SmoobuCoordinator
from .entity import SmoobuEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmoobuConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        OccupiedSensor(coordinator, apt_id) for apt_id in coordinator.data.apartments
    )


class OccupiedSensor(SmoobuEntity, BinarySensorEntity):
    """On when a guest is staying (between check-in and check-out)."""

    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    def __init__(self, coordinator: SmoobuCoordinator, apartment_id: int) -> None:
        super().__init__(coordinator, "occupied", apartment_id)

    @property
    def is_on(self) -> bool:
        return self.coordinator.current_reservation(self.apartment_id) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        res = self.coordinator.current_reservation(self.apartment_id)
        if not res:
            return {}
        return {
            "guest": res.guest_name,
            "reservation_id": res.id,
            "departure": res.departure.isoformat(),
        }
