import tempfile
import unittest
from pathlib import Path

import bot


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        bot.DB_PATH = Path(self.temp_dir.name) / "bot.sqlite3"
        bot.initialize_db()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_settings_round_trip(self):
        settings = {"welcome_channel_id": "123", "title": "Welcome"}
        bot.save_settings(999, settings)
        self.assertEqual(bot.get_settings(999), settings)

    def test_autorole_set_update_and_disable(self):
        self.assertIsNone(bot.get_autorole(999))
        bot.set_autorole(999, 12345)
        self.assertEqual(bot.get_autorole(999), 12345)
        bot.set_autorole(999, 67890)
        self.assertEqual(bot.get_autorole(999), 67890)
        bot.set_autorole(999, None)
        self.assertIsNone(bot.get_autorole(999))

    def test_mute_expiry_is_saved_updated_and_removed(self):
        bot.save_mute(999, 12345, 1_900_000_000)
        self.assertEqual([(r["guild_id"], r["user_id"], r["expires_at"]) for r in bot.list_mutes()], [("999", "12345", 1_900_000_000)])
        bot.save_mute(999, 12345, 1_900_000_100)
        self.assertEqual(bot.list_mutes()[0]["expires_at"], 1_900_000_100)
        bot.delete_mute(999, 12345)
        self.assertEqual(bot.list_mutes(), [])

    def test_timed_and_permanent_ban_storage(self):
        bot.save_ban(999, 111, 1_900_000_000)
        bot.save_ban(999, 222, None)
        self.assertEqual([(r["user_id"], r["expires_at"]) for r in bot.list_bans()], [("111", 1_900_000_000)])
        bot.delete_ban(999, 111)
        self.assertEqual(bot.list_bans(), [])


if __name__ == "__main__":
    unittest.main()
