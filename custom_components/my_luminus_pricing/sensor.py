"""Sensor setup for our Integration."""

import logging
from dataclasses import dataclass
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MyConfigEntry
from .base import LuminusBaseEntity
from .coordinator import LuminusCoordinator

_LOGGER = logging.getLogger(__name__)

async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: MyConfigEntry,
    async_add_entities: AddEntitiesCallback,
):
    """Set up the Sensors."""
    # This gets the data update coordinator from the config entry runtime data as specified in your __init__.py
    coordinator: LuminusCoordinator = config_entry.runtime_data.coordinator

    # ----------------------------------------------------------------------------
    # Here we enumerate the sensors in your data value from your
    # DataUpdateCoordinator and add an instance of your sensor class to a list
    # for each one.
    # This maybe different in your specific case, depending on how your data is
    # structured
    # ----------------------------------------------------------------------------

    sensors = []
    skipProps = ['device_id', 'device_name', 'device_type', 'product_name', 'ean', 'meter_type', 'last_update']
    budget_props = ['advance_amount', 'advance_frequency', 'next_advance_date', 'advance_status',
                    'settlement_amount', 'ideal_advance_amount', 'total_amount', 'total_paid_amount', 'total_open_amount']
    budget_date_props = ['next_advance_date']
    budget_euro_props = ['advance_amount', 'settlement_amount', 'ideal_advance_amount',
                         'total_amount', 'total_paid_amount', 'total_open_amount']
    invoice_skip = ['device_id', 'device_name', 'device_type', 'last_update']

    for device in coordinator.data:
        if device.get('device_type') == 'Invoices':
            sensors.append(DateTimeSensor(coordinator, device, 'last_update'))
            sensors.append(EuroSensor(coordinator, device, 'amount_open'))
            sensors.append(EuroSensor(coordinator, device, 'advance_amount'))
            sensors.append(DateTimeSensor(coordinator, device, 'advance_date'))
            sensors.append(DateTimeSensor(coordinator, device, 'advance_due_date'))
            sensors.append(LuminusBaseSensor(coordinator, device, 'advance_status'))
            sensors.append(EuroSensor(coordinator, device, 'next_advance_amount'))
            sensors.append(DateTimeSensor(coordinator, device, 'next_advance_due_date'))
            sensors.append(EuroSensor(coordinator, device, 'settlement_amount'))
            sensors.append(DateTimeSensor(coordinator, device, 'settlement_date'))
            sensors.append(LuminusBaseSensor(coordinator, device, 'total_advances'))
            sensors.append(LuminusBaseSensor(coordinator, device, 'total_settlements'))
        else:
            sensors.append(LuminusBaseSensor(coordinator, device, 'product_name'))
            sensors.append(DateTimeSensor(coordinator, device, 'last_update'))
            for propName, price in device.items():
                if propName in skipProps or propName in budget_props:
                    continue
                sensorType = YearlyPriceSensor if propName == 'fixed' else EnergyPriceSensor
                sensors.append(sensorType(coordinator, device, propName))
            # Budget billing sensors
            for propName in budget_props:
                if device.get(propName) is None:
                    continue
                if propName in budget_date_props:
                    sensors.append(DateTimeSensor(coordinator, device, propName))
                elif propName in budget_euro_props:
                    sensors.append(EuroSensor(coordinator, device, propName))
                else:
                    sensors.append(LuminusBaseSensor(coordinator, device, propName))

    # Now create the sensors.
    async_add_entities(sensors)


class LuminusBaseSensor(LuminusBaseEntity, SensorEntity):

    @property
    def native_value(self) -> int | float:
        """Return the state of the entity."""
        # Using native value and native unit of measurement, allows you to change units
        # in Lovelace and HA will automatically calculate the correct value.
        return self.coordinator.get_device_parameter(self.device_id, self.parameter)

#class ProductNameSensor(LuminusBaseSensor)


class DateTimeSensor(LuminusBaseSensor):

    _attr_state_class  = None
    _attr_device_class = SensorDeviceClass.TIMESTAMP 
    
    
class EuroSensor(LuminusBaseSensor):

    _attr_state_class  = SensorStateClass.MEASUREMENT
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = 'EUR'
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:cash"


class YearlyPriceSensor(LuminusBaseSensor):

    _attr_state_class  = SensorStateClass.MEASUREMENT
    _attr_device_class = None 
    _attr_native_unit_of_measurement = 'EUR/year'
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:cash"

class EnergyPriceSensor(LuminusBaseSensor):

    _attr_state_class  = SensorStateClass.MEASUREMENT
    _attr_device_class = None 
    _attr_native_unit_of_measurement = 'EUR/kWh'
    _attr_suggested_display_precision = 4
    _attr_icon = "mdi:cash"
