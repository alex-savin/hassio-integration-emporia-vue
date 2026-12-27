from __future__ import annotations

import asyncio
import json
import logging
from http import HTTPStatus
from typing import Any, Callable
from uuid import uuid4

import aiohttp

_LOGGER = logging.getLogger(__name__)

# The app logs in to Emporia's cloud before it replies to authenticate.
CONNECT_TIMEOUT = 60
REQUEST_TIMEOUT = 15
RECONNECT_DELAY = 5
MAX_RECONNECT_DELAY = 60
# Rejected credentials are retried slowly, as failed logins can lock the account.
AUTH_RETRY_DELAY = 300

_CLOSED_TYPES = (
    aiohttp.WSMsgType.CLOSE,
    aiohttp.WSMsgType.CLOSING,
    aiohttp.WSMsgType.CLOSED,
    aiohttp.WSMsgType.ERROR,
)


class EmporiaError(Exception):
    """Base exception for Emporia integration."""


class EmporiaAuthError(EmporiaError):
    """Authentication failed."""


class EmporiaTokenError(EmporiaAuthError):
    """The app did not accept the API token."""


class EmporiaClient:
    """WebSocket client for the app, with push support.

    After start_listener, the listener task is the only reader of the websocket.
    Requests wait for the listener to hand them their response, because aiohttp
    doesn't allow two tasks to receive from the same websocket.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        ws_url: str,
        username: str,
        password: str,
        api_token: str | None = None,
    ) -> None:
        self._session = session
        self._ws_url = ws_url
        self._username = username
        self._password = password
        # The app only wants a token if its option api_token is set.
        self._headers = {"Authorization": f"Bearer {api_token}"} if api_token else {}
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._hello: dict[str, Any] = {}
        self._listener_task: asyncio.Task[None] | None = None
        self._snapshot_callbacks: list[Callable[[dict[str, Any]], None]] = []
        self._auth_failed_callback: Callable[[], None] | None = None
        self._pending_requests: dict[str, asyncio.Future[dict[str, Any]]] = {}

    @property
    def url(self) -> str:
        return self._ws_url

    @property
    def capabilities(self) -> list[str]:
        """Return the capabilities that the app reported when it connected."""
        return self._hello.get("capabilities") or []

    def register_snapshot_callback(
        self, callback: Callable[[dict[str, Any]], None]
    ) -> Callable[[], None]:
        """Register a callback for push snapshots. Returns unsubscribe function."""
        self._snapshot_callbacks.append(callback)

        def unsubscribe() -> None:
            if callback in self._snapshot_callbacks:
                self._snapshot_callbacks.remove(callback)

        return unsubscribe

    def set_auth_failed_callback(self, callback: Callable[[], None]) -> None:
        """Set the callback for credentials that are rejected on a reconnect."""
        self._auth_failed_callback = callback

    async def async_connect(self) -> None:
        """Connect to the app and authenticate.

        Raises EmporiaTokenError if the app rejects the API token, EmporiaAuthError
        if Emporia rejects the credentials, and EmporiaError if the app can't be
        reached or can't log in.
        """
        if self._ws and not self._ws.closed:
            return

        _LOGGER.debug("Connecting to Emporia WS %s", self.url)
        ws: aiohttp.ClientWebSocketResponse | None = None
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                ws = await self._session.ws_connect(
                    self.url, headers=self._headers, heartbeat=30
                )
                self._hello = await self._receive_until(ws, {"hello"})
                await ws.send_json(
                    {
                        "type": "authenticate",
                        "request_id": str(uuid4()),
                        "username": self._username,
                        "password": self._password,
                    }
                )
                _raise_for_error(await self._receive_until(ws, {"auth_ok", "error"}))
        except BaseException as err:
            if ws:
                await ws.close()
            if isinstance(err, TimeoutError):
                raise EmporiaError("timed out connecting to the app") from err
            if (
                isinstance(err, aiohttp.WSServerHandshakeError)
                and err.status == HTTPStatus.UNAUTHORIZED
            ):
                raise EmporiaTokenError("the app rejected the API token") from err
            if isinstance(err, (aiohttp.ClientError, OSError, ValueError)):
                raise EmporiaError(f"cannot connect to the app: {err}") from err
            raise

        self._ws = ws
        _LOGGER.debug(
            "Connected: version=%s capabilities=%s",
            self._hello.get("version"),
            self.capabilities,
        )

    @staticmethod
    async def _receive_until(
        ws: aiohttp.ClientWebSocketResponse, types: set[str]
    ) -> dict[str, Any]:
        """Receive messages until one of the given types arrives."""
        while True:
            msg = await ws.receive()
            # A closed websocket returns at once, without yielding to the event
            # loop, so continuing here would block Home Assistant.
            if msg.type in _CLOSED_TYPES:
                raise EmporiaError("the app closed the connection")
            data = _parse(msg)
            if data and data.get("type") in types:
                return data

    async def start_listener(self) -> None:
        """Start the task that receives messages and reconnects."""
        if self._listener_task is None:
            self._listener_task = asyncio.create_task(self._listener_loop())

    async def stop_listener(self) -> None:
        """Stop the listener."""
        if self._listener_task is None:
            return
        self._listener_task.cancel()
        try:
            await self._listener_task
        except asyncio.CancelledError:
            pass
        self._listener_task = None

    async def _listener_loop(self) -> None:
        delay = RECONNECT_DELAY
        while True:
            try:
                await self.async_connect()
                delay = RECONNECT_DELAY
                await self._receive_messages()
                _LOGGER.warning("Connection to the app closed, reconnecting")
            except EmporiaAuthError as err:
                _LOGGER.warning("Authentication failed: %s", err)
                delay = AUTH_RETRY_DELAY
                if self._auth_failed_callback:
                    self._auth_failed_callback()
            except EmporiaError as err:
                _LOGGER.warning("%s, reconnecting in %ds", err, delay)
            except Exception:
                _LOGGER.exception("Unexpected error, reconnecting in %ds", delay)
            finally:
                await self._disconnect()

            await asyncio.sleep(delay)
            delay = min(delay * 2, max(delay, MAX_RECONNECT_DELAY))

    async def _receive_messages(self) -> None:
        """Handle messages until the connection closes."""
        ws = self._ws
        assert ws is not None
        while True:
            msg = await ws.receive()
            if msg.type in _CLOSED_TYPES:
                return
            data = _parse(msg)
            if data is None:
                continue
            _LOGGER.debug("<- %s", data.get("type"))

            if data.get("type") == "snapshot":
                for snapshot_callback in list(self._snapshot_callbacks):
                    try:
                        snapshot_callback(data)
                    except Exception:
                        _LOGGER.exception("Error processing snapshot")
                continue

            future = self._pending_requests.get(data.get("request_id") or "")
            if future and not future.done():
                future.set_result(data)

    async def _disconnect(self) -> None:
        """Close the websocket and fail the requests that wait for a response."""
        ws, self._ws = self._ws, None
        for future in self._pending_requests.values():
            if not future.done():
                future.set_exception(EmporiaError("connection to the app closed"))
        if ws and not ws.closed:
            await ws.close()

    async def _send_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Send a request, and return the response that the listener receives."""
        ws = self._ws
        if ws is None or ws.closed or self._listener_task is None:
            raise EmporiaError("not connected to the app")

        request_id = str(uuid4())
        future: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )
        self._pending_requests[request_id] = future
        _LOGGER.debug("-> %s", payload)
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                await ws.send_json({**payload, "request_id": request_id})
                data = await future
        except TimeoutError as err:
            raise EmporiaError("the app did not respond in time") from err
        except (aiohttp.ClientError, OSError) as err:
            raise EmporiaError(f"cannot send to the app: {err}") from err
        finally:
            self._pending_requests.pop(request_id, None)

        _raise_for_error(data)
        return data

    async def async_get_devices(self) -> list[dict[str, Any]]:
        resp = await self._send_request({"type": "get_devices"})
        devices = resp.get("devices")
        # The app replies with null if its call to Emporia's cloud failed.
        if not isinstance(devices, list):
            raise EmporiaError("the app returned no devices")
        return devices

    async def async_toggle_outlet(self, device_gid: int, on: bool) -> None:
        payload = {"type": "toggle_outlet", "device_gid": device_gid, "on": on}
        resp = await self._send_request(payload)
        if resp.get("type") != "toggle_outlet_ack":
            raise EmporiaError("unexpected toggle_outlet response")

    async def async_toggle_evse(self, device_gid: int, on: bool) -> None:
        payload = {"type": "toggle_evse", "device_gid": device_gid, "on": on}
        resp = await self._send_request(payload)
        if resp.get("type") != "toggle_evse_ack":
            raise EmporiaError("unexpected toggle_evse response")

    async def async_close(self) -> None:
        await self.stop_listener()
        await self._disconnect()


def _parse(msg: aiohttp.WSMessage) -> dict[str, Any] | None:
    """Return the JSON object in a message, or None if there is none."""
    if msg.type != aiohttp.WSMsgType.TEXT:
        return None
    try:
        data = json.loads(msg.data)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _raise_for_error(data: dict[str, Any]) -> None:
    """Raise the error that a response reports, if any."""
    if data.get("type") != "error":
        return
    message = data.get("message") or "unknown error"
    if data.get("code") == "unauthorized":
        raise EmporiaAuthError(message)
    raise EmporiaError(message)
