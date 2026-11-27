"""Base entity for Smoobu."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SmoobuCoordinator


class SmoobuEntity(CoordinatorEntity[SmoobuCoordinator]):
    """Entity bound to the account or to one apartment."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SmoobuCoordinator,
        key: str,
        apartment_id: int | None = None,
    ) -> None:
        super().__init__(coordinator)
        self.apartment_id = apartment_id
        entry_id = coordinator.config_entry.entry_id
        self._attr_translation_key = key
        if apartment_id is None:
            self._attr_unique_id = f"{entry_id}_{key}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry_id)},
                name=coordinator.config_entry.title,
                manufacturer="Smoobu",
                model="Account",
                entry_type=DeviceEntryType.SERVICE,
                configuration_url="https://login.smoobu.com",
            )
        else:
            name = coordinator.data.apartments.get(apartment_id) if coordinator.data else None
            self._attr_unique_id = f"{entry_id}_{apartment_id}_{key}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{entry_id}_{apartment_id}")},
                name=name or f"Appartement {apartment_id}",
                manufacturer="Smoobu",
                model="Accommodatie",
                entry_type=DeviceEntryType.SERVICE,
                via_device=(DOMAIN, entry_id),
                configuration_url="https://login.smoobu.com",
            )
