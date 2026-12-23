from __future__ import annotations

import asyncio
import importlib.util
import logging
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


class FakeBrowser:
    def __init__(self, connected: bool = True) -> None:
        self.connected = connected
        self.close_calls = 0

    def is_connected(self) -> bool:
        return self.connected

    async def close(self) -> None:
        self.close_calls += 1
        self.connected = False


class FakePlaywright:
    def __init__(self, launched: list[FakeBrowser]) -> None:
        self.launched = launched
        self.launch_calls = 0
        self.chromium = self

    async def launch(self, **kwargs) -> FakeBrowser:
        self.launch_calls += 1
        return self.launched.pop(0)


def load_browser_module():
    fake_nonebot = types.ModuleType("nonebot")
    fake_nonebot.get_driver = lambda: types.SimpleNamespace(on_shutdown=lambda handler: handler)
    fake_nonebot.logger = logging.getLogger("test-browser")

    fake_playwright = types.ModuleType("playwright")
    fake_async_api = types.ModuleType("playwright.async_api")
    fake_async_api.async_playwright = None
    fake_playwright.async_api = fake_async_api

    path = Path(__file__).resolve().parents[1] / "nonebot_plugin_rikka" / "browser.py"
    spec = importlib.util.spec_from_file_location("browser_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with patch.dict(
        sys.modules,
        {"nonebot": fake_nonebot, "playwright": fake_playwright, "playwright.async_api": fake_async_api},
    ):
        spec.loader.exec_module(module)
    return module


class BrowserReuseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.browser = load_browser_module()
        self.browser._init_lock = asyncio.Lock()

    async def test_reuses_connected_browser(self) -> None:
        current = FakeBrowser()
        playwright = FakePlaywright([FakeBrowser()])
        self.browser._browser = current
        self.browser._playwright = playwright

        self.assertIs(await self.browser.get_browser(), current)
        self.assertIs(await self.browser.get_browser(), current)
        self.assertEqual(playwright.launch_calls, 0)

    async def test_closes_disconnected_browser_before_relaunching(self) -> None:
        stale = FakeBrowser(connected=False)
        replacement = FakeBrowser()
        playwright = FakePlaywright([replacement])
        self.browser._browser = stale
        self.browser._playwright = playwright

        result = await self.browser.get_browser()

        self.assertIs(result, replacement)
        self.assertEqual(stale.close_calls, 1)
        self.assertEqual(playwright.launch_calls, 1)


if __name__ == "__main__":
    unittest.main()
