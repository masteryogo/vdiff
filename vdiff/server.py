"""Servidor HTTP local leve (asyncio stdlib) e cliente sincrono para hooks."""

from __future__ import annotations

import asyncio
import json
import os
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable
from typing import Any

from vdiff.models import DiffEvent

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 47821


def get_default_port() -> int:
    raw = os.environ.get("VDIFF_PORT")
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return DEFAULT_PORT


EventCallback = Callable[[DiffEvent], Awaitable[None] | None]


class LocalDiffServer:
    """Servidor HTTP local embutido no processo da TUI para receber DiffEvents."""

    def __init__(
        self,
        on_event: EventCallback,
        host: str = DEFAULT_HOST,
        port: int | None = None,
    ) -> None:
        self.on_event = on_event
        self.host = host
        self.port = port if port is not None else get_default_port()
        self._server: asyncio.AbstractServer | None = None

    @property
    def bound_port(self) -> int:
        if self._server and self._server.sockets:
            return int(self._server.sockets[0].getsockname()[1])
        return self.port

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.host,
            port=self.port,
        )

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            request_line = await asyncio.wait_for(reader.readline(), timeout=2.0)
            if not request_line:
                return
            parts = request_line.decode("latin-1").strip().split(" ")
            if len(parts) < 2:
                await self._write_response(writer, 400, {"error": "bad request"})
                return
            method, path = parts[0].upper(), parts[1]

            headers: dict[str, str] = {}
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=2.0)
                if not line or line in (b"\r\n", b"\n"):
                    break
                decoded = line.decode("latin-1").strip()
                if ":" in decoded:
                    k, v = decoded.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            content_length = int(headers.get("content-length", "0") or "0")
            body_bytes = b""
            if content_length > 0:
                body_bytes = await asyncio.wait_for(
                    reader.readexactly(content_length),
                    timeout=5.0,
                )

            if method == "GET" and path == "/health":
                await self._write_response(writer, 200, {"status": "ok"})
                return

            if method == "POST" and path == "/events":
                try:
                    payload = json.loads(body_bytes.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    await self._write_response(
                        writer, 400, {"error": f"invalid json: {exc}"}
                    )
                    return

                raw_events: list[dict[str, Any]]
                if isinstance(payload, dict) and isinstance(payload.get("events"), list):
                    raw_events = [e for e in payload["events"] if isinstance(e, dict)]
                elif isinstance(payload, dict):
                    raw_events = [payload]
                elif isinstance(payload, list):
                    raw_events = [e for e in payload if isinstance(e, dict)]
                else:
                    await self._write_response(writer, 400, {"error": "invalid payload"})
                    return

                accepted = 0
                for raw in raw_events:
                    event = DiffEvent.from_dict(raw)
                    if not event.file_path:
                        continue
                    result = self.on_event(event)
                    if asyncio.iscoroutine(result):
                        await result
                    accepted += 1

                await self._write_response(writer, 200, {"accepted": accepted})
                return

            await self._write_response(writer, 404, {"error": "not found"})
        except Exception:
            try:
                await self._write_response(writer, 500, {"error": "internal error"})
            except Exception:
                pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    @staticmethod
    async def _write_response(
        writer: asyncio.StreamWriter,
        status_code: int,
        payload: dict[str, Any],
    ) -> None:
        reasons = {
            200: "OK",
            400: "Bad Request",
            404: "Not Found",
            500: "Internal Server Error",
        }
        body = json.dumps(payload).encode("utf-8")
        reason = reasons.get(status_code, "OK")
        header = (
            f"HTTP/1.1 {status_code} {reason}\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("latin-1")
        writer.write(header + body)
        await writer.drain()


def send_events(
    events: list[DiffEvent],
    host: str = DEFAULT_HOST,
    port: int | None = None,
    timeout: float = 0.4,
) -> bool:
    """Envia uma lista de DiffEvents para o servidor local do vdiff.

    Retorna True se o servidor recebeu, False se o vdiff nao estiver aberto.
    Nunca levanta excecao para nao interromper hooks dos code agents.
    """
    if not events:
        return True
    target_port = port if port is not None else get_default_port()
    url = f"http://{host}:{target_port}/events"
    data = json.dumps({"events": [e.to_dict() for e in events]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False
