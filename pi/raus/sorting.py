"""The few things that the connection program can ask of the sorting program."""
import asyncio

import aiohttp

from .rules import No


class Sorter:
    """The sorting program (web.py), which listens on this same computer only."""

    def __init__(self, port):
        self.url = f'http://127.0.0.1:{port}'
        self.http = None                                   # one connection that stays open, made at the first question

    async def ask(self, method, path, body=None, raw=False):
        """Returns the answer as an object. raw: as (bytes, status, kind of content), for pictures and pages."""
        if self.http is None:
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5))
        try:
            async with self.http.request(method, self.url + path, json=body if method == 'POST' else None) as answer:
                if raw:
                    return await answer.read(), answer.status, answer.content_type
                return await answer.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            raise No(503, 'machine_offline', 'The sorting program does not answer.')

    async def close(self):
        if self.http:
            await self.http.close()
