import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sprites import NetworkPolicy, PolicyRule

from garmrr.sandbox.sprites import create_sprite, sweep


class SpriteTests(unittest.IsolatedAsyncioTestCase):
    async def test_sprites_start_blocked_and_are_always_deleted(self):
        with patch.dict(os.environ, SPRITES_TOKEN="fixture"), patch("sprites.AsyncSpritesClient") as cls:
            client = cls.return_value.__aenter__.return_value
            box = MagicMock()
            client.create_sprite = AsyncMock(return_value=box)
            client.destroy_sprite = AsyncMock()
            box.update_network_policy = AsyncMock()
            box.get_network_policy = AsyncMock(return_value=NetworkPolicy())
            with self.assertRaisesRegex(RuntimeError, "network policy"):
                async with create_sprite(60):
                    self.fail("policy must fail closed")
            client.destroy_sprite.assert_awaited_once()
            box.get_network_policy.return_value = NetworkPolicy([PolicyRule(domain="*", action="deny")])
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

    async def test_sweep_only_expired_review_sprites(self):
        old = "garmrr-1000000000-" + "a" * 20
        live = "garmrr-9999999999-" + "b" * 20
        client = AsyncMock()
        client.list_sprites.return_value = SimpleNamespace(
            sprites=[SimpleNamespace(name=n) for n in [old, live, "garmrr-personal"]], has_more=False)
        await sweep(client)
        client.destroy_sprite.assert_awaited_once_with(old)
