import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from garmrr.sandbox import sprites
from garmrr.sandbox.sprites import create_sprite, sweep


class SpriteTests(unittest.IsolatedAsyncioTestCase):
    async def test_sprites_start_blocked_and_are_always_deleted(self):
        with patch.dict(os.environ, SPRITES_TOKEN="fixture"), patch("sprites.AsyncSpritesClient") as cls, \
                patch.object(sprites, "network", AsyncMock(return_value=[])) as network:
            client = cls.return_value.__aenter__.return_value
            box = MagicMock()
            client.create_sprite = AsyncMock(return_value=box)
            client.destroy_sprite = AsyncMock()
            with self.assertRaisesRegex(RuntimeError, "network policy"):
                async with create_sprite(60):
                    self.fail("policy must fail closed")
            client.destroy_sprite.assert_awaited_once()
            network.return_value = [{"domain": "*", "action": "deny"}]
            box.run = AsyncMock(return_value=SimpleNamespace(stdout=b"test passed"))
            async with create_sprite(60) as sprite:
                self.assertEqual(await sprite.run("pytest"), "test passed")
            self.assertEqual(client.destroy_sprite.await_count, 2)
            async with create_sprite(0.02) as sprite:
                await asyncio.sleep(0.05)
                self.assertEqual(client.destroy_sprite.await_count, 3)
                with self.assertRaises(TimeoutError):
                    await sprite.run("pytest")
                self.assertTrue(sprite.lost)
            self.assertEqual(client.destroy_sprite.await_count, 3)

    async def test_the_saved_policy_is_read_back(self):
        saved = [{"domain": "pypi.org", "action": "allow", "methods": ["GET"]}]
        seen = []

        def fly(request):
            seen.append((request.method, str(request.url), request.headers["authorization"], request.content))
            return httpx.Response(200, json={"rules": saved})

        client = httpx.AsyncClient
        box = SimpleNamespace(name="garmrr-1", client=SimpleNamespace(base_url="https://api.example/"))
        with patch.dict(os.environ, SPRITES_TOKEN="fixture"), patch.object(
                sprites.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(fly), **kw)):
            self.assertEqual(await sprites.network(box, saved), saved)
            with self.assertRaisesRegex(RuntimeError, "not confirmed"):
                await sprites.Sprite(box, 0).allow_network("pypi.org")
        url = "https://api.example/v1/sprites/garmrr-1/policy/network"
        self.assertEqual([call[:3] for call in seen[:2]], [("POST", url, "Bearer fixture"), ("GET", url, "Bearer fixture")])

    async def test_the_saved_policy_may_have_another_order_but_nothing_else(self):
        a, b = ({"domain": host, "action": "allow"} for host in ("a.org", "b.org"))
        everything = {"domain": "*", "action": "allow"}
        with patch.object(sprites, "network", AsyncMock(return_value=[b, a])) as network:
            await sprites.Sprite(None, 0).allow_network("a.org", "b.org")
            for wrong in ([a], [a, a], [a, b, everything], [a, everything], None):
                network.return_value = wrong
                with self.subTest(wrong), self.assertRaisesRegex(RuntimeError, "not confirmed"):
                    await sprites.Sprite(None, 0).allow_network("a.org", "b.org")

    async def test_sweep_only_expired_review_sprites(self):
        old = "garmrr-1000000000-" + "a" * 20
        live = "garmrr-9999999999-" + "b" * 20
        client = AsyncMock()
        client.list_sprites.return_value = SimpleNamespace(
            sprites=[SimpleNamespace(name=n) for n in [old, live, "garmrr-personal"]], has_more=False)
        await sweep(client)
        client.destroy_sprite.assert_awaited_once_with(old)
