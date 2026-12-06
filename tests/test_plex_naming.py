import unittest
from pathlib import Path

from backend.services.plex_naming import (
    MediaNamingError,
    media_relative_path,
)


class MovieNamingTests(unittest.TestCase):

    def test_standard_movie(self):
        self.assertEqual(
            media_relative_path(
                "Movies",
                "Clayface.2026.1080p.BluRay.mkv",
            ),
            Path("Movies/Clayface (2026).mkv"),
        )

    def test_existing_parenthesized_year(self):
        self.assertEqual(
            media_relative_path(
                "Movies",
                "Clayface (2026).mkv",
            ),
            Path("Movies/Clayface (2026).mkv"),
        )

    def test_extension_normalization(self):
        self.assertEqual(
            media_relative_path(
                "Movies",
                "EXAMPLE.MOVIE.2024.MP4",
            ),
            Path("Movies/Example Movie (2024).mp4"),
        )

    def test_nested_source_path(self):
        self.assertEqual(
            media_relative_path(
                "Movies",
                "/staging/uuid/package/Example.2024.mkv",
            ),
            Path("Movies/Example (2024).mkv"),
        )

    def test_missing_year(self):
        with self.assertRaises(MediaNamingError):
            media_relative_path(
                "Movies",
                "Example.mkv",
            )

    def test_resolution_is_not_a_year(self):
        for resolution in ("1080p", "2160p", "720p"):
            with self.subTest(resolution=resolution):
                with self.assertRaises(MediaNamingError):
                    media_relative_path(
                        "Movies",
                        f"Example.{resolution}.mkv",
                    )

    def test_numeric_movie_title(self):
        self.assertEqual(
            media_relative_path(
                "Movies",
                "1917.2019.1080p.mkv",
            ),
            Path("Movies/1917 (2019).mkv"),
        )

    def test_explicit_year_with_numeric_title(self):
        self.assertEqual(
            media_relative_path(
                "Movies",
                "Blade Runner 2049 (2017).mkv",
            ),
            Path("Movies/Blade Runner 2049 (2017).mkv"),
        )


class ConcertNamingTests(unittest.TestCase):

    def test_standard_concert(self):
        self.assertEqual(
            media_relative_path(
                "Concerts",
                "Pink.Floyd.Pulse.1995.REMASTERED.mkv",
            ),
            Path("Concerts/Pink Floyd Pulse (1995).mkv"),
        )

    def test_concert_destination_is_not_movies(self):
        source = "Artist.Live.At.Wembley.2025.mp4"

        movie = media_relative_path("Movies", source)
        concert = media_relative_path("Concerts", source)

        self.assertEqual(movie.name, concert.name)
        self.assertEqual(movie.parent, Path("Movies"))
        self.assertEqual(concert.parent, Path("Concerts"))

    def test_concert_missing_year(self):
        with self.assertRaises(MediaNamingError):
            media_relative_path(
                "Concerts",
                "Artist.Live.mkv",
            )


class TelevisionNamingTests(unittest.TestCase):

    def assert_destination(self, source, expected):
        self.assertEqual(
            media_relative_path("TV", source),
            Path("TV") / expected,
        )

    def test_single_episode(self):
        self.assert_destination(
            "EXAMPLE.SHOW.S01E02.Pilot.1080p.mkv",
            "Example Show/Season 01/"
            "Example Show - S01E02 - Pilot.mkv",
        )

    def test_episode_only_notation(self):
        self.assert_destination(
            "OTHER.SHOW.EP03.mkv",
            "Other Show/Season 01/"
            "Other Show - S01E03.mkv",
        )

    def test_x_notation(self):
        self.assert_destination(
            "THIRD.SHOW.1x04.mkv",
            "Third Show/Season 01/"
            "Third Show - S01E04.mkv",
        )

    def test_episode_range(self):
        self.assert_destination(
            "SHOW.S08E23-E24.mkv",
            "Show/Season 08/"
            "Show - S08E23-E24.mkv",
        )

    def test_episode_range_preserves_year_and_title(self):
        self.assert_destination(
            "EXAMPLE.SHOW.2020.S08E23-E24."
            "Double.Finale.1080p.mkv",
            "Example Show (2020)/Season 08/"
            "Example Show (2020) - S08E23-E24"
            " - Double Finale.mkv",
        )

    def test_episode_range_padding(self):
        self.assert_destination(
            "SHOW.S1E2-E3.mkv",
            "Show/Season 01/"
            "Show - S01E02-E03.mkv",
        )

    def test_full_extension(self):
        self.assert_destination(
            "EXAMPLE.SHOW.S02E03.webm",
            "Example Show/Season 02/"
            "Example Show - S02E03.webm",
        )

    def test_existing_parenthesized_year(self):
        self.assert_destination(
            "Example Show (2020) - S01E02.mkv",
            "Example Show (2020)/Season 01/"
            "Example Show (2020) - S01E02.mkv",
        )

    def test_mxc_special_name(self):
        self.assert_destination(
            "MXC.S01E01.mkv",
            "MXC Most Extreme Elimination Challenge/"
            "Season 01/"
            "MXC Most Extreme Elimination Challenge"
            " - S01E01.mkv",
        )

    def test_bbc_special_name(self):
        self.assert_destination(
            "BBC.Documentary.S01E01.mkv",
            "BBC Documentary/Season 01/"
            "BBC Documentary - S01E01.mkv",
        )

    def test_roman_numeral_special_name(self):
        self.assert_destination(
            "Example.II.Series.S01E01.mkv",
            "Example II Series/Season 01/"
            "Example II Series - S01E01.mkv",
        )

    def test_missing_episode_number(self):
        with self.assertRaises(MediaNamingError):
            media_relative_path(
                "TV",
                "Example.Show.1080p.mkv",
            )

    def test_reversed_episode_range(self):
        with self.assertRaises(MediaNamingError):
            media_relative_path(
                "TV",
                "Show.S01E04-E02.mkv",
            )

    def test_unsupported_episode_range_not_truncated(self):
        with self.assertRaises(MediaNamingError):
            media_relative_path(
                "TV",
                "Show.S01E02E03.mkv",
            )


class NamingSafetyTests(unittest.TestCase):

    def test_invalid_library(self):
        with self.assertRaises(ValueError):
            media_relative_path(
                "../Movies",
                "Example.2024.mkv",
            )

    def test_non_media_files_rejected(self):
        for source in (
            "Example.2024.txt",
            "Example.2024.rar",
            "Example.2024.mkv.part",
            "Example.2024.mkv.encrypted",
            "Example.2024.rh-tmp-123.mkv",
        ):
            with self.subTest(source=source):
                with self.assertRaises(MediaNamingError):
                    media_relative_path("Movies", source)

    def test_empty_series_name(self):
        with self.assertRaises(MediaNamingError):
            media_relative_path(
                "TV",
                "S01E01.mkv",
            )

    def test_unsafe_destination_component(self):
        with self.assertRaises(MediaNamingError):
            media_relative_path(
                "Movies",
                "Example\\Movie.2024.mkv",
            )

    def test_destination_is_relative(self):
        for library, filename in (
            ("Movies", "Example.2024.mkv"),
            ("TV", "Example.S01E01.mkv"),
            ("Concerts", "Example.2024.mkv"),
        ):
            with self.subTest(library=library):
                result = media_relative_path(
                    library, filename
                )

                self.assertFalse(result.is_absolute())
                self.assertNotIn("..", result.parts)
                self.assertEqual(result.parts[0], library)


if __name__ == "__main__":
    unittest.main()
