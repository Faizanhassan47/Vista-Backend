"""Realtime connection manager placeholder."""

from typing import Any


class SocketManager:
    def __init__(self):
        self.connections: dict[str, Any] = {}

    async def connect(self, client_id: str, websocket) -> None:
        self.connections[client_id] = websocket

    def disconnect(self, client_id: str) -> None:
        self.connections.pop(client_id, None)

    async def send(self, client_id: str, message: dict) -> None:
        socket = self.connections.get(client_id)
        if socket is not None:
            await socket.send_json(message)


socket_manager = SocketManager()
