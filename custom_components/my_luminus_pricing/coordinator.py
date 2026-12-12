"""DataUpdateCoordinator for our integration."""

from datetime import timedelta
from typing import Any
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.storage import Store
from homeassistant.util import dt
from .api import API, APIAuthError, APIConnectionError
from .const import DOMAIN, DEFAULT_SCAN_INTERVAL, USE_MOCK_DATA, CONF_COOKIE_STRING
from homeassistant.helpers import issue_registry as ir
import logging

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1

class LuminusCoordinator(DataUpdateCoordinator):

    data: list[dict[str, Any]]

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.config_entry = config_entry
        self.config_data = config_entry.data

        self.poll_interval = config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} ({config_entry.unique_id})",
            update_method=self.async_update_data,
            update_interval=timedelta(seconds=self.poll_interval),
        )

        self.api = API(
            cookie_string=config_entry.data.get(CONF_COOKIE_STRING),
            mock=USE_MOCK_DATA,
        )
        self._session_error_logged = False
        self._store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{config_entry.entry_id}.data")

    _DATE_FIELDS = {
        "last_update", "advance_date", "advance_due_date",
        "next_advance_due_date", "settlement_date", "next_advance_date",
    }

    async def async_load_stored_data(self) -> None:
        """Load persisted data from storage into self.data on startup."""
        stored = await self._store.async_load()
        if isinstance(stored, list):
            for device in stored:
                for field in self._DATE_FIELDS:
                    if field in device and isinstance(device[field], str):
                        device[field] = dt.parse_datetime(device[field])
            self.data = stored
            _LOGGER.debug("Loaded %d devices from storage", len(stored))

    async def async_update_data(self):
        try:
            meters = await self.hass.async_add_executor_job(self.api.get_meters)
            data = []
            for meter in meters['meters']:
                ean_nbr = meter['ean']
                energy_type = meter['energyType']
                meter_details = await self.hass.async_add_executor_job(self.api.get_meter, ean_nbr)
                if meter_details is not None:
                    seasonal_prices = meter_details.get('seasonalPrices', {})
                    prices = meter_details.get('prices', {})
                    product_name = meter_details['productName']
                    default_meter_type = "seasonal" if seasonal_prices else meter_details.get('activeMeterType')
                    meter_type = self.config_data.get(ean_nbr) or default_meter_type
                    if meter_type == "seasonal" and seasonal_prices:
                        prices["seasonal"] = seasonal_prices
                    meter_prices = prices[meter_type]
                    device = self.create_device(ean_nbr, product_name, energy_type, meter_type, meter_prices)

                    # Fetch budget billing plan (advance info)
                    try:
                        budget = await self.hass.async_add_executor_job(self.api.get_budget_billing_plan, ean_nbr)
                        sim = budget.get('simulation', {})
                        device['advance_amount'] = budget.get('advanceAmount')
                        device['advance_frequency'] = budget.get('advanceFrequency')
                        device['next_advance_date'] = dt.parse_datetime(budget['nextAdvanceDate'] + 'T00:00:00+00:00') if budget.get('nextAdvanceDate') else None
                        device['advance_status'] = sim.get('currentAdvanceStatus')
                        device['settlement_amount'] = sim.get('settlementAmount')
                        device['ideal_advance_amount'] = sim.get('idealAdvanceAmount')
                        device['total_amount'] = sim.get('totalAmount')
                        device['total_paid_amount'] = sim.get('totalPaidAmount')
                        device['total_open_amount'] = sim.get('totalOpenAmount')
                    except Exception as err:
                        _LOGGER.debug("Could not fetch budget billing plan for %s: %s", ean_nbr, err)

                    data.append(device)

            # Fetch invoices
            invoices_data = await self.hass.async_add_executor_job(self.api.get_invoices)
            invoice_device = self.create_invoice_device(invoices_data)
            data.append(invoice_device)

            _LOGGER.info('Data updated.')

        except (APIAuthError, APIConnectionError) as err:
            if isinstance(err, APIAuthError):
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    "session_expired",
                    is_fixable=True,
                    severity=ir.IssueSeverity.ERROR,
                    translation_key="session_expired",
                )
                if not self._session_error_logged:
                    _LOGGER.error(err)
                    self._session_error_logged = True
            if self.data is None:
                raise UpdateFailed(err) from err
            return self.data
        except Exception as err:
            if self.data is None:
                _LOGGER.error(err)
                raise UpdateFailed(f"Error communicating with API: {err}") from err
            else:
                _LOGGER.warning('Could not fetch data from Luminus API.')
                return self.data

        ir.async_delete_issue(self.hass, DOMAIN, "session_expired")
        self._session_error_logged = False

        self.data = data
        def _serialize(device: dict) -> dict:
            return {
                k: v.isoformat() if k in self._DATE_FIELDS and v is not None else v
                for k, v in device.items()
            }
        await self._store.async_save([_serialize(d) for d in data])
        return data

    def create_invoice_device(self, invoices_data: dict) -> dict:
        """Create a device dict for invoice/advance data."""
        invoices = invoices_data.get('invoices', [])
        advances = sorted(
            [i for i in invoices if i.get('type') == 'Advance'],
            key=lambda x: x.get('date', ''),
        )
        settlements = sorted(
            [i for i in invoices if i.get('type') == 'Settlement'],
            key=lambda x: x.get('date', ''),
        )

        # Contract account ID from contracts
        contracts = invoices_data.get('contracts', [])
        contract_account = invoices_data.get('contractAccountId', 'invoices')
        # Try to get it from the first invoice
        if invoices:
            contract_account = invoices[0].get('contractAccountId', contract_account)

        latest_advance = advances[-1] if advances else {}
        latest_settlement = settlements[-1] if settlements else {}

        # Next unpaid advance (future or open)
        next_advance = next(
            (i for i in advances if i.get('paymentStatus') != 'Paid'),
            latest_advance,
        )

        device = {
            'device_id': f'invoices_{contract_account}',
            'device_name': 'invoices',
            'device_type': 'Invoices',
            'last_update': dt.utcnow(),
            # Current advance amount
            'advance_amount': latest_advance.get('amount'),
            'advance_date': dt.parse_datetime(latest_advance['date']) if latest_advance.get('date') else None,
            'advance_due_date': dt.parse_datetime(latest_advance['dateDue']) if latest_advance.get('dateDue') else None,
            'advance_status': latest_advance.get('paymentStatus'),
            # Next advance
            'next_advance_amount': next_advance.get('amount'),
            'next_advance_due_date': dt.parse_datetime(next_advance['dateDue']) if next_advance.get('dateDue') else None,
            # Open amount
            'amount_open': invoices_data.get('amountOpen', 0),
            # Latest settlement
            'settlement_amount': latest_settlement.get('amount'),
            'settlement_date': dt.parse_datetime(latest_settlement['date']) if latest_settlement.get('date') else None,
            # Counts
            'total_advances': len(advances),
            'total_settlements': len(settlements),
        }
        return device

    def create_device(self, ean_nbr, product_name, energy_type, meter_type, meter_prices):
        device = {
            'device_id': ean_nbr,
            'device_name': f'{product_name} {meter_type} ({ean_nbr})',
            'device_type': energy_type,
            'product_name': product_name,
            'ean': ean_nbr,
            'last_update': dt.utcnow(),
            'meter_type': meter_type
        }
        for propName, price in meter_prices.items():
            device[propName] = price['rate'] / (1 if propName == 'fixed' else 100)
        return device

    def get_device(self, device_id):
        try:
            return [d for d in self.data if d["device_id"] == device_id][0]
        except (TypeError, IndexError):
            return None

    def get_device_parameter(self, device_id, parameter):
        if device := self.get_device(device_id):
            return device.get(parameter)
