import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import interactions as social
from links import parse_request
from queue_store import QueueStore, Track
from steam_client import parse_steam_profile_input
from tracker import TrackerStore, format_duration


def make_track(title: str, user_id: int = 1) -> Track:
    return Track(
        title=title,
        url=f"https://www.youtube.com/watch?v={title}",
        source="youtube",
        requested_by_id=user_id,
        requested_by_name="Tester",
    )


class LinkParsingTests(unittest.TestCase):
    def test_spotify_track_url(self):
        parsed = parse_request("https://open.spotify.com/track/abc123?si=xyz")
        self.assertEqual(parsed.source, "spotify")
        self.assertEqual(parsed.url, "https://open.spotify.com/track/abc123")

    def test_spotify_uri(self):
        parsed = parse_request("spotify:playlist:abc123")
        self.assertEqual(parsed.url, "https://open.spotify.com/playlist/abc123")

    def test_youtube_short_url(self):
        parsed = parse_request("https://youtu.be/abc123?t=10")
        self.assertEqual(parsed.source, "youtube")
        self.assertEqual(parsed.url, "https://www.youtube.com/watch?v=abc123")

    def test_plain_text_defaults_to_youtube_search(self):
        parsed = parse_request("Binks Sake")
        self.assertEqual(parsed.source, "youtube_search")
        self.assertIn("Binks+Sake", parsed.url)

    def test_plain_text_spotify_search(self):
        parsed = parse_request("Binks Sake", "spotify")
        self.assertEqual(parsed.source, "spotify_search")
        self.assertIn("Binks+Sake", parsed.url)

    def test_wrong_source_link_rejected(self):
        parsed = parse_request("https://youtu.be/abc123", "spotify")
        self.assertIsNone(parsed)


class QueueStoreTests(unittest.TestCase):
    def test_queue_flow_and_persistence(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "queues.json"
            store = QueueStore(path)

            _, became_current, _ = store.add(42, make_track("one"))
            _, became_current_two, position = store.add(42, make_track("two", 2))
            self.assertTrue(became_current)
            self.assertFalse(became_current_two)
            self.assertEqual(position, 1)

            votes, was_new = store.vote_skip(42, 99)
            self.assertEqual((votes, was_new), (1, True))
            votes, was_new = store.vote_skip(42, 99)
            self.assertEqual((votes, was_new), (1, False))

            previous, current = store.advance(42)
            self.assertEqual(previous.title, "one")
            self.assertEqual(current.title, "two")

            reloaded = QueueStore(path)
            queue = reloaded.get(42)
            self.assertEqual(queue.current.title, "two")
            self.assertEqual(queue.history[0].title, "one")
            self.assertEqual(queue.skip_votes, set())

    def test_remove_and_clear(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = QueueStore(Path(temp_dir) / "queues.json")
            store.add(7, make_track("current"))
            store.add(7, make_track("remove-me"))
            store.add(7, make_track("clear-me"))

            removed = store.remove_upcoming(7, 1)
            self.assertEqual(removed.title, "remove-me")
            self.assertEqual(store.clear_upcoming(7), 1)
            self.assertEqual(store.get(7).upcoming, [])


class InteractionTests(unittest.TestCase):
    def test_ship_percentage_is_stable_and_order_independent(self):
        self.assertEqual(
            social.ship_percentage(123, 456),
            social.ship_percentage(456, 123),
        )
        self.assertGreaterEqual(social.ship_percentage(123, 456), 0)
        self.assertLessEqual(social.ship_percentage(123, 456), 100)

    def test_social_lines_include_people(self):
        self.assertIn("@friend", social.compliment("@friend"))
        self.assertIn("@actor", social.tea("@actor", "@friend"))
        self.assertIn("@friend", social.tea("@actor", "@friend"))


class TrackerTests(unittest.TestCase):
    def test_sessions_achievements_profile_and_leaderboard(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TrackerStore(Path(directory) / "tracker.json")
            store.start_session(1, 10, "Friend", "Helldivers 2", now=100)
            ended = store.end_session(1, 10, "Friend", now=3700)
            self.assertEqual(ended.duration_seconds, 3600)
            store.add_achievement(
                1, 10, "Friend", "First Victory", "Helldivers 2", now=3800
            )
            profile = store.profile(1, 10, "Friend")
            self.assertEqual(profile["session_count"], 1)
            self.assertEqual(profile["achievement_count"], 1)
            self.assertEqual(profile["favorite_game"], "Helldivers 2")
            self.assertEqual(store.leaderboard(1, "achievements")[0][2], 1)
            self.assertEqual(format_duration(3900), "1h 5m")

    def test_starting_new_game_ends_previous_session(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TrackerStore(Path(directory) / "tracker.json")
            store.start_session(1, 10, "Friend", "Game A", now=100)
            _new, previous = store.start_session(
                1, 10, "Friend", "Game B", now=200
            )
            self.assertEqual(previous.game, "Game A")
            self.assertEqual(store.active_sessions(1)[0][2]["game"], "Game B")


    def test_streamer_registration_and_live_dedupe(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TrackerStore(Path(directory) / "tracker.json")
            store.register_streamer(
                1, 10, "Friend", "Twitch", "https://twitch.tv/friend"
            )
            self.assertTrue(
                store.mark_stream_live(
                    1, 10, "Friend", "Live now", "https://twitch.tv/friend", now=100
                )
            )
            self.assertFalse(
                store.mark_stream_live(
                    1, 10, "Friend", "Live now", "https://twitch.tv/friend", now=200
                )
            )
            self.assertIsNotNone(store.mark_stream_offline(1, 10, "Friend"))
            self.assertEqual(len(store.streamers(1)), 1)


    def test_steam_profile_parsing(self):
        self.assertEqual(
            parse_steam_profile_input("https://steamcommunity.com/id/example"),
            ("vanity", "example"),
        )
        self.assertEqual(
            parse_steam_profile_input(
                "https://steamcommunity.com/profiles/76561198000000000"
            ),
            ("steamid", "76561198000000000"),
        )

    def test_steam_presence_and_achievement_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TrackerStore(Path(directory) / "tracker.json")
            store.link_steam(1, 10, "Friend", "76561198000000000", "SteamFriend")
            events = store.update_steam_presence(
                1, 10, "Friend", "570", "Dota 2", now=100
            )
            self.assertEqual(events[0][0], "started")
            old = [
                {
                    "apiname": "OLD",
                    "name": "Old Achievement",
                    "achieved": 1,
                    "unlocktime": 50,
                }
            ]
            self.assertEqual(
                store.record_steam_achievements(
                    1, 10, "Friend", 570, "Dota 2", old, now=200
                ),
                [],
            )
            store.complete_steam_achievement_baseline(1, 10, "Friend")
            new = store.record_steam_achievements(
                1,
                10,
                "Friend",
                570,
                "Dota 2",
                old
                + [
                    {
                        "apiname": "NEW",
                        "name": "New Achievement",
                        "achieved": 1,
                        "unlocktime": 300,
                    }
                ],
                now=300,
            )
            self.assertEqual(new[0]["title"], "New Achievement")
            events = store.update_steam_presence(
                1, 10, "Friend", None, None, now=3700
            )
            self.assertEqual(events[0][0], "ended")
            self.assertEqual(events[0][1].duration_seconds, 3600)


if __name__ == "__main__":
    unittest.main()
