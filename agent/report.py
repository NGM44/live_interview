"""Sends what the observer finds to the web app."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import wave

import aiohttp
import numpy as np

from voices import RATE

log = logging.getLogger("observer")


def wav(samples: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


class Report:
    """Delivers in order, and keeps trying while the web app is unreachable, so no lines are lost."""

    def __init__(self, interview_id: str):
        self._interview = interview_id
        self._web = os.environ["WEB_URL"].rstrip("/")
        self._headers = {"authorization": f"Bearer {os.environ['OBSERVER_SECRET']}"}
        self._waiting: asyncio.Queue[tuple[str, str, dict]] = asyncio.Queue()
        self._sender = asyncio.create_task(self._send_all())

    def event(self, event: dict) -> None:
        self._post({"events": [event]})

    def checks(self, checks: dict) -> None:
        self._post({"checks": checks})

    def started(self) -> None:
        self._post({"started": True})

    def clip(self, name: str, samples: np.ndarray) -> None:
        url = f"{self._web}/api/observer/clips?interview={self._interview}&name={name}"
        self._waiting.put_nowait(("PUT", url, {"data": wav(samples)}))

    async def interview(self) -> dict:
        """The role, topics and candidate's name. The topics must not go through the candidate's browser."""
        url = f"{self._web}/api/observer/interview?id={self._interview}"
        async with aiohttp.ClientSession(headers=self._headers, timeout=aiohttp.ClientTimeout(10)) as web:
            while True:
                try:
                    async with web.get(url, raise_for_status=True) as response:
                        return await response.json()
                except (aiohttp.ClientError, TimeoutError) as error:
                    log.warning("Waiting to learn what the interview is about: %s", error)
                await asyncio.sleep(2)

    async def close(self) -> None:
        """Gives anything still waiting a last chance to arrive."""
        try:
            await asyncio.wait_for(self._waiting.join(), timeout=8)
        except TimeoutError:
            log.error("The web app could not be reached, so the last findings were not saved.")
        self._sender.cancel()

    def _post(self, body: dict) -> None:
        url = f"{self._web}/api/observer/events"
        self._waiting.put_nowait(("POST", url, {"json": {"interviewId": self._interview, **body}}))

    async def _send_all(self) -> None:
        async with aiohttp.ClientSession(headers=self._headers, timeout=aiohttp.ClientTimeout(10)) as web:
            while True:
                method, url, body = await self._waiting.get()
                while not await self._sent(web, method, url, body):
                    await asyncio.sleep(2)
                self._waiting.task_done()

    async def _sent(self, web: aiohttp.ClientSession, method: str, url: str, body: dict) -> bool:
        try:
            async with web.request(method, url, **body) as response:
                if response.status < 400:
                    return True
                log.error("The web app refused a report (%s): %s", response.status, await response.text())
                # Sending the same thing again only helps if the web app itself was in trouble.
                return response.status < 500
        except (aiohttp.ClientError, TimeoutError) as error:
            log.warning("Waiting for the web app: %s", error)
            return False
