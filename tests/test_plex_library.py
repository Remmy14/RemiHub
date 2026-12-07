import unittest
from pathlib import Path
from uuid import UUID

from backend.services.plex_library import (
    LIBRARIES,
    FileKind,
    PlexPaths,
    classify_file,
    get_library,
)


class PlexLibraryTests(unittest.TestCase):

    def setUp(self):
        self.paths = PlexPaths(
            staging_root=Path("/example/pool/Temp"),
            media_root=Path("/example/pool"),
        )

    def test_supported_libraries(self):
        self.assertEqual(
            set(LIBRARIES),
            {"Movies", "TV", "Concerts"},
        )

    def test_plex_section_names(self):
        self.assertEqual(
            get_library("Movies").plex_section, "Movies"
        )
        self.assertEqual(
            get_library("TV").plex_section, "TV Shows"
        )
        self.assertEqual(
            get_library("Concerts").plex_section, "Live Concerts"
        )

    def test_concerts_share_movie_naming(self):
        self.assertEqual(
            get_library("Movies").naming_strategy,
            get_library("Concerts").naming_strategy,
        )

    def test_unknown_libraries_rejected(self):
        for name in ("Music", "../Movies", "/tmp", ""):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    get_library(name)

    def test_staging_directories(self):
        for library in LIBRARIES:
            with self.subTest(library=library):
                self.assertEqual(
                    self.paths.staging_directory(library),
                    Path("/example/pool/Temp") / library,
                )

    def test_library_directories(self):
        for library in LIBRARIES:
            with self.subTest(library=library):
                self.assertEqual(
                    self.paths.library_directory(library),
                    Path("/example/pool") / library,
                )

    def test_submission_directory(self):
        submission_id = UUID(
            "528faec8-8d03-4da8-9a77-6dc12cb9e811"
        )

        self.assertEqual(
            self.paths.submission_directory(
                "Movies", submission_id
            ),
            Path(
                "/example/pool/Temp/Movies/"
                "528faec8-8d03-4da8-9a77-6dc12cb9e811"
            ),
        )

    def test_submissions_are_isolated(self):
        first = UUID(int=1)
        second = UUID(int=2)

        self.assertNotEqual(
            self.paths.submission_directory("TV", first),
            self.paths.submission_directory("TV", second),
        )

    def test_submission_id_must_be_uuid(self):
        with self.assertRaises(TypeError):
            self.paths.submission_directory(
                "Movies", "../../elsewhere"
            )

    def test_invalid_submission_library_rejected(self):
        with self.assertRaises(ValueError):
            self.paths.submission_directory(
                "../Movies", UUID(int=1)
            )


class PlexFileClassificationTests(unittest.TestCase):

    def assert_classification(self, names, expected):
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(
                    classify_file(name), expected
                )

    def test_media_files(self):
        self.assert_classification(
            [
                "Movie.mkv",
                "Movie.MKV",
                "Concert.mp4",
                "Episode.avi",
                "Episode.m4v",
                "Recording.m2ts",
                "Recording.webm",
            ],
            FileKind.MEDIA,
        )

    def test_discard_information_files(self):
        self.assert_classification(
            [
                "readme.txt",
                "release.NFO",
                "checksums.sfv",
                "website.url",
            ],
            FileKind.DISCARD,
        )

    def test_discard_images(self):
        self.assert_classification(
            [
                "poster.jpg",
                "poster.JPEG",
                "poster.png",
                "cover.webp",
                "image.gif",
                "image.bmp",
            ],
            FileKind.DISCARD,
        )

    def test_discard_subtitles(self):
        self.assert_classification(
            [
                "episode.srt",
                "episode.ass",
                "episode.sub",
                "episode.idx",
                "episode.vtt",
                "episode.sup",
            ],
            FileKind.DISCARD,
        )

    def test_incomplete_files(self):
        self.assert_classification(
            [
                "Movie.mkv.part",
                "Movie.mkv.encrypted",
                "archive.rar.part",
                "poster.jpg.ENCRYPTED",
            ],
            FileKind.INCOMPLETE,
        )

    def test_archive_files(self):
        self.assert_classification(
            [
                "Movie.rar",
                "Movie.part01.rar",
                "Movie.part02.RAR",
                "Movie.r00",
                "Movie.r01",
                "Movie.rev",
                "Movie.zip",
                "Movie.z01",
                "Movie.7z",
                "Movie.7z.001",
                "Movie.zip.002",
            ],
            FileKind.ARCHIVE,
        )

    def test_replication_artifacts_take_precedence(self):
        self.assert_classification(
            [
                "Movie.mkv.rh-tmp-123",
                "Movie.rh-tmp-123.mkv",
                "Movie.rh-tmp-123.jpg",
                "Movie.RH-TMP-123.part",
            ],
            FileKind.REPLICATION_TEMP,
        )

    def test_unknown_files_are_preserved(self):
        self.assert_classification(
            [
                "unknown.bin",
                "document.pdf",
                "application.exe",
                "unknown",
                "unknown.001",
                "playlist.m3u",
            ],
            FileKind.UNKNOWN,
        )

    def test_nested_paths(self):
        self.assertEqual(
            classify_file(
                Path("/staging/package/nested/Movie.MKV")
            ),
            FileKind.MEDIA,
        )


if __name__ == "__main__":
    unittest.main()
