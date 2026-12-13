"""Base entity of the integration."""

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MinolCoordinator


class MinolEntity(CoordinatorEntity[MinolCoordinator]):
    _attr_has_entity_name = True
