"""Checks for using a HomeBox API key in setup, reconfigure and polling."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.homebox.api import HomeBoxApiClient, HomeBoxAuthenticationError
from custom_components.homebox.config_flow import ConfigFlow, InvalidAuth, validate_input
from custom_components.homebox.coordinator import HomeBoxDataUpdateCoordinator


class HomeBoxApiKeyTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = MagicMock()
        self.session = MagicMock()
        self.response = self.session.request.return_value.__aenter__.return_value
        self.response.status = 200
        self.response.json = AsyncMock(
            return_value={"totalItems": 4, "totalLocations": 2, "totalItemPrice": 10}
        )
        self.data = {
            "host": "https://homebox.example",
            "api_key": "hb_test",
            "cf_access_client_id": "test-id",
            "cf_access_client_secret": "test-secret",
        }

    async def test_validates_with_api_key_and_access_token_without_password_login(self):
        with patch(
            "custom_components.homebox.config_flow.async_get_clientsession",
            return_value=self.session,
        ):
            self.assertEqual(
                (await validate_input(self.hass, self.data))["title"],
                "homebox.example",
            )
        self.session.request.assert_called_once()
        method, url = self.session.request.call_args.args
        self.assertEqual((method, url.path), ("GET", "/api/v1/groups/statistics"))
        self.assertEqual(
            self.session.request.call_args.kwargs["headers"],
            {
                "Authorization": "Bearer hb_test",
                "CF-Access-Client-Id": "test-id",
                "CF-Access-Client-Secret": "test-secret",
            },
        )

    async def test_reconfigure_switches_existing_password_entry_to_api_key(self):
        entry = SimpleNamespace(
            data={"host": self.data["host"], "username": "user", "password": "pass"}
        )
        flow = ConfigFlow()
        flow.hass = self.hass
        with (
            patch.object(flow, "_get_reconfigure_entry", return_value=entry),
            patch.object(flow, "async_update_reload_and_abort") as update,
            patch(
                "custom_components.homebox.config_flow.async_get_clientsession",
                return_value=self.session,
            ),
        ):
            credentials = {key: value for key, value in self.data.items() if key != "host"}
            await flow.async_step_reconfigure(credentials)
        update.assert_called_once_with(
            entry, data={**self.data, "username": "", "password": ""}
        )
        self.session.request.assert_called_once()

    async def test_polling_does_not_fall_back_to_password_when_key_is_rejected(self):
        api = HomeBoxApiClient.from_config(self.data, self.session)
        coordinator = SimpleNamespace(
            api=api,
            _async_fetch_statistics_and_links=AsyncMock(
                side_effect=HomeBoxAuthenticationError
            ),
        )
        with self.assertRaisesRegex(UpdateFailed, "Check the HomeBox API key"):
            await HomeBoxDataUpdateCoordinator._async_update_data(coordinator)
        coordinator._async_fetch_statistics_and_links.assert_awaited_once()
        self.session.request.assert_not_called()

    async def test_api_key_requests_do_not_follow_redirects_without_access_token(self):
        api = HomeBoxApiClient.from_config(
            {"host": self.data["host"], "api_key": "hb_test"}, self.session
        )
        self.response.status = 302
        with self.assertRaisesRegex(HomeBoxAuthenticationError, "redirected"):
            await api.async_get_total_items()
        self.session.request.assert_called_once()
        self.assertFalse(self.session.request.call_args.kwargs["allow_redirects"])

    async def test_missing_homebox_credentials_are_rejected_before_request(self):
        with patch(
            "custom_components.homebox.config_flow.async_get_clientsession",
            return_value=self.session,
        ):
            with self.assertRaisesRegex(InvalidAuth, "API key or an email"):
                await validate_input(self.hass, {"host": self.data["host"]})
        self.session.request.assert_not_called()
