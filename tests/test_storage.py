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

    def test_ticket_topic_round_trip_and_rejects_unmarked_channels(self):
        topic = bot.make_ticket_topic(999, 12345, 67890)
        self.assertEqual(
            bot.parse_ticket_topic(topic),
            {"guild_id": 999, "owner_id": 12345, "claimed_by": 67890},
        )
        self.assertIsNone(bot.parse_ticket_topic("regular channel topic"))
        self.assertIsNone(bot.parse_ticket_topic("community-ticket:v1;guild=bad;owner=123"))

    def test_hex_color_parser_accepts_hash_or_plain_hex(self):
        self.assertEqual(bot.parse_hex_color("#5865F2").value, 0x5865F2)
        self.assertEqual(bot.parse_hex_color("000000").value, 0x000000)
        with self.assertRaises(ValueError):
            bot.parse_hex_color("not-a-color")

    def test_demo_hits_card_is_labeled_fictional_and_suppresses_mentions(self):
        embed = bot.build_demo_hits_embed("@everyone", 1200, "@here", 3400)
        self.assertIn("DEMO ONLY", embed.title)
        self.assertIn("not verified", embed.description)
        self.assertIn("1,200", embed.fields[1].value)
        self.assertIn("3,400", embed.fields[2].value)
        self.assertNotIn("@everyone", embed.fields[0].value)
        self.assertNotIn("@here", embed.fields[3].value)


if __name__ == "__main__":
    unittest.main()
