"""Focused checks for sending Cloudflare Access service tokens."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.homebox.api import (
    HomeBoxAccessConfigurationError,
    HomeBoxApiClient,
    HomeBoxAuthenticationError,
)
from custom_components.homebox.config_flow import ConfigFlow
from custom_components.homebox.const import (
    CONF_CF_ACCESS_CLIENT_ID,
    CONF_CF_ACCESS_CLIENT_SECRET,
)


class CloudflareAccessTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = MagicMock()
        self.credentials = {
            CONF_CF_ACCESS_CLIENT_ID: "test-id",
            CONF_CF_ACCESS_CLIENT_SECRET: "test-secret",
        }
        self.headers = {
            "CF-Access-Client-Id": "test-id",
            "CF-Access-Client-Secret": "test-secret",
        }
        self.data = {"host": "https://homebox.example", **self.credentials}
        self.client = HomeBoxApiClient.from_config(self.data, self.session)

    def response(self, call, status=200, body=None):
        response = call.return_value.__aenter__.return_value
        response.status = status
        response.json = AsyncMock(return_value=body)
        return response

    async def test_login_and_authenticated_requests(self):
        self.response(self.session.request, body={"token": "homebox-token"})
        await self.client.async_authenticate("user@example.com", "password")
        self.assertEqual(self.session.request.call_args.kwargs["headers"], self.headers)
        self.assertFalse(self.session.request.call_args.kwargs["allow_redirects"])

        self.response(
            self.session.request,
            body={"totalItems": 4, "totalLocations": 2, "totalItemPrice": 10},
        )
        self.assertEqual(await self.client.async_get_total_items(), 4)
        await self.client.async_delete_hb_item("item")
        await self.client.async_delete_hb_maintenance("maintenance")
        for call in self.session.request.call_args_list[1:]:
            self.assertEqual(
                call.kwargs["headers"],
                {**self.headers, "Authorization": "Bearer homebox-token"},
            )
            self.assertFalse(call.kwargs["allow_redirects"])

    async def test_external_image_download_does_not_receive_credentials(self):
        self.response(self.session.request, body={"token": "homebox-token"})
        await self.client.async_authenticate("user@example.com", "password")
        image = self.response(self.session.get)
        image.headers = {"Content-Type": "image/png"}
        image.content = MagicMock()
        image.content.iter_chunked.return_value.__aiter__.return_value = [b"image"]
        await self.client.async_add_hb_item_photo_from_url(
            "item", "https://images.example/item.png"
        )
        self.assertEqual(self.session.get.call_args.kwargs, {})
        self.assertEqual(
            self.session.request.call_args.kwargs["headers"],
            {**self.headers, "Authorization": "Bearer homebox-token"},
        )

    async def test_redirect_is_rejected_without_following_it(self):
        self.response(self.session.request, status=302)
        with self.assertRaisesRegex(HomeBoxAuthenticationError, "redirected"):
            await self.client.async_authenticate("user@example.com", "password")
        self.session.request.assert_called_once()
        self.assertFalse(self.session.request.call_args.kwargs["allow_redirects"])

    async def test_existing_http_entries_still_work(self):
        client = HomeBoxApiClient.from_config(
            {"host": "http://homebox.example"}, self.session
        )
        self.response(self.session.request, body={"token": "homebox-token"})
        await client.async_authenticate("user@example.com", "password")
        self.assertIsNone(self.session.request.call_args.kwargs["headers"])
        self.assertTrue(self.session.request.call_args.kwargs["allow_redirects"])

    def test_incomplete_credentials_and_plaintext_transport_are_rejected(self):
        with self.assertRaisesRegex(
            HomeBoxAccessConfigurationError, "access_credentials_required"
        ):
            HomeBoxApiClient.from_config(
                {"host": self.data["host"], CONF_CF_ACCESS_CLIENT_ID: "test-id"},
                self.session,
            )
        with self.assertRaisesRegex(
            HomeBoxAccessConfigurationError, "access_requires_https"
        ):
            HomeBoxApiClient.from_config(
                {**self.data, "host": "http://homebox.example"}, self.session
            )

    async def test_reconfigure_updates_the_existing_entry(self):
        entry = SimpleNamespace(
            data={"host": self.data["host"], "username": "user", "password": "pass"}
        )
        flow = ConfigFlow()
        flow.hass = MagicMock()
        with (
            patch.object(flow, "_get_reconfigure_entry", return_value=entry),
            patch.object(flow, "async_update_reload_and_abort") as update,
            patch(
                "custom_components.homebox.config_flow.validate_input",
                return_value={"title": "Treasury"},
            ) as validate,
        ):
            updated_data = {**entry.data, **self.credentials}
            self.assertIs(
                await flow.async_step_reconfigure(self.credentials),
                update.return_value,
            )
            validate.assert_awaited_once_with(flow.hass, updated_data)
            update.assert_called_once_with(entry, data=updated_data)
