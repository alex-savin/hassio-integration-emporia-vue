"""A fake of the Emporia Vue Websocket app."""

import json
from typing import Any

from aiohttp import WSMsgType, web

DEVICES = [
    {
        "deviceGid": 1,
        "model": "VUE002",
        "devices": [],
        "deviceConnected": {"connected": True},
        "locationProperties": {"deviceName": "Panel", "timeZone": "America/New_York"},
        "channels": [
            {"deviceGid": 1, "name": "Main", "channelNum": "1,2,3"},
            {"deviceGid": 1, "name": "HVAC", "channelNum": "1"},
        ],
    },
    {
        "deviceGid": 2,
        "model": "SSO001",
        "devices": [],
        "channels": [],
        "deviceConnected": {"connected": True},
        "locationProperties": {"deviceName": "Lamp"},
        "outlet": {"deviceGid": 2, "outletOn": False},
    },
]


def usage(channels: dict[str, float] | None) -> dict[str, Any]:
    """Return the usage of device 1, or that of a failed call."""
    if channels is None:
        return {"deviceListUsages": {"energyUnit": "", "devices": None}}
    channel_usages = [{"channelNum": n, "usage": u} for n, u in channels.items()]
    return {
        "deviceListUsages": {
            "energyUnit": "KilowattHours",
            "devices": [{"deviceGid": 1, "channelUsages": channel_usages}],
        }
    }


def snapshot(
    timestamp: str,
    minute: dict[str, float] | None,
    day: dict[str, float] | None = None,
) -> dict[str, Any]:
    message = {
        "type": "snapshot",
        "timestamp": timestamp,
        "devices": DEVICES,
        "usage": usage(minute),
    }
    if day is not None:
        message["usage_day"] = usage(day)
    return message


class FakeApp:
    def __init__(self) -> None:
        self.capabilities = ["push", "usage_day"]
        self.password = "correct"
        self.api_token: str | None = None
        self.auth_error: str | None = None  # the code of the error to reply with
        self.close_during_auth = False
        self.ignore_toggles = False
        self.toggle_error: str | None = None  # the message of the error to reply with
        self.toggles: list[bool] = []
        self.logins = 0
        self.last_snapshot: dict[str, Any] | None = None
        self.connections: list[web.WebSocketResponse] = []
        self.url = ""

    async def start(self) -> None:
        application = web.Application()
        application.router.add_get("/ws", self._handle)
        self._runner = web.AppRunner(application, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"ws://127.0.0.1:{self._runner.addresses[0][1]}/ws"

    async def stop(self) -> None:
        await self.drop_connections()
        await self._runner.cleanup()

    async def drop_connections(self) -> None:
        for ws in self.connections:
            await ws.close()

    @property
    def open_connections(self) -> int:
        return sum(not ws.closed for ws in self.connections)

    async def push(self, message: dict[str, Any]) -> None:
        self.last_snapshot = message
        for ws in self.connections:
            if not ws.closed:
                await ws.send_json(message)

    async def _handle(self, request: web.Request) -> web.WebSocketResponse:
        authorization = request.headers.get("Authorization")
        if self.api_token and authorization != f"Bearer {self.api_token}":
            raise web.HTTPUnauthorized
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connections.append(ws)
        await ws.send_json(
            {"type": "hello", "version": "test", "capabilities": self.capabilities}
        )
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            data = json.loads(msg.data)
            reply = {"request_id": data["request_id"]}
            if data["type"] == "authenticate":
                self.logins += 1
                if self.close_during_auth:
                    await ws.close()
                    break
                code = self.auth_error
                if data["password"] != self.password:
                    code = "unauthorized"
                if code:
                    await ws.send_json({**reply, "type": "error", "code": code})
                    continue
                await ws.send_json({**reply, "type": "auth_ok"})
                if self.last_snapshot:
                    await ws.send_json(self.last_snapshot)
            elif data["type"] == "get_devices":
                await ws.send_json({**reply, "type": "devices", "devices": DEVICES})
            elif data["type"] == "toggle_outlet":
                self.toggles.append(data["on"])
                if self.toggle_error:
                    error = {"code": "unavailable", "message": self.toggle_error}
                    await ws.send_json({**reply, "type": "error", **error})
                elif not self.ignore_toggles:
                    await ws.send_json({**reply, "type": "toggle_outlet_ack"})
        return ws
