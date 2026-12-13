"""Set up Minol in the user interface."""

from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import CONF_USER_NUMBER, DOMAIN
from .coordinator import create_client, end_pause
from .errors import MinolAuthError, MinolConnectionError, MinolError
from .models import Tenant
from .portal import PORTAL

PASSWORD = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
)
EMAIL = TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username"))
USER_SCHEMA = probatio.Schema(
    {probatio.Required(CONF_EMAIL): EMAIL, probatio.Required(CONF_PASSWORD): PASSWORD}
)
REAUTH_SCHEMA = probatio.Schema({probatio.Required(CONF_PASSWORD): PASSWORD})


class MinolConfigFlow(ConfigFlow, domain=DOMAIN):
    def __init__(self) -> None:
        self._credentials: dict[str, str] = {}
        self._tenants: list[Tenant] = []

    async def _async_log_in(self, email: str, password: str) -> str | None:
        """Load the account's flats. Returns an error key on failure."""
        try:
            self._tenants = await create_client(self.hass, email, password).tenants()
        except MinolAuthError:
            return "invalid_auth"
        except MinolConnectionError:
            return "cannot_connect"
        except MinolError:
            return "unexpected_answer"
        end_pause(self.hass, email)
        return None if self._tenants else "no_flat"

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            self._credentials = {CONF_EMAIL: email, CONF_PASSWORD: user_input[CONF_PASSWORD]}
            if error := await self._async_log_in(email, user_input[CONF_PASSWORD]):
                errors["base"] = error
            elif len(self._tenants) == 1:
                return await self._async_create(self._tenants[0])
            else:
                return await self.async_step_flat()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, {CONF_EMAIL: self._credentials.get(CONF_EMAIL)}
            ),
            errors=errors,
            description_placeholders={"portal_url": PORTAL},
        )

    async def async_step_flat(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            number = user_input[CONF_USER_NUMBER]
            return await self._async_create(
                next(tenant for tenant in self._tenants if tenant.user_number == number)
            )
        options = [
            SelectOptionDict(value=t.user_number, label=f"{t.label} ({t.user_number})")
            for t in self._tenants
        ]
        return self.async_show_form(
            step_id="flat",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_USER_NUMBER): SelectSelector(
                        SelectSelectorConfig(options=options)
                    )
                }
            ),
        )

    async def _async_create(self, tenant: Tenant) -> ConfigFlowResult:
        await self.async_set_unique_id(tenant.user_number)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=f"Minol {tenant.label}".strip(),
            data={**self._credentials, CONF_USER_NUMBER: tenant.user_number},
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            password = user_input[CONF_PASSWORD]
            if error := await self._async_log_in(entry.data[CONF_EMAIL], password):
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: password}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            errors=errors,
            description_placeholders={"email": entry.data[CONF_EMAIL]},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the login, e.g. after a new e-mail address. The flat stays the same."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            password = user_input[CONF_PASSWORD]
            if error := await self._async_log_in(email, password):
                errors["base"] = error
            elif all(t.user_number != entry.data[CONF_USER_NUMBER] for t in self._tenants):
                return self.async_abort(reason="other_account")
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_EMAIL: email, CONF_PASSWORD: password}
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, {CONF_EMAIL: entry.data[CONF_EMAIL]}
            ),
            errors=errors,
        )
