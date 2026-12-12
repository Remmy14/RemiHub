"""Shared Plex library definitions and staging file classification."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import re
from types import MappingProxyType
from uuid import UUID


@dataclass(frozen=True)
class Library:
    name: str
    plex_section: str
    naming_strategy: str


LIBRARIES = MappingProxyType({
    "Movies": Library(
        name="Movies",
        plex_section="Movies",
        naming_strategy="movie",
    ),
    "TV": Library(
        name="TV",
        plex_section="TV Shows",
        naming_strategy="tv",
    ),
    "Concerts": Library(
        name="Concerts",
        plex_section="Live Concerts",
        naming_strategy="movie",
    ),
})


def get_library(name: str) -> Library:
    """Resolve a supported library without accepting arbitrary paths."""
    try:
        return LIBRARIES[name]
    except KeyError:
        raise ValueError(f"Unsupported Plex library: {name}") from None


@dataclass(frozen=True)
class PlexPaths:
    """Filesystem layout, independent of the runtime configuration."""

    staging_root: Path
    media_root: Path

    def __post_init__(self):
        object.__setattr__(
            self, "staging_root", Path(self.staging_root)
        )
        object.__setattr__(
            self, "media_root", Path(self.media_root)
        )

    def staging_directory(self, library: str) -> Path:
        return self.staging_root / get_library(library).name

    def library_directory(self, library: str) -> Path:
        return self.media_root / get_library(library).name

    def submission_directory(
        self,
        library: str,
        submission_id: UUID,
    ) -> Path:
        if not isinstance(submission_id, UUID):
            raise TypeError("submission_id must be a UUID")

        return self.staging_directory(library) / str(submission_id)


class FileKind(str, Enum):
    MEDIA = "media"
    DISCARD = "discard"
    INCOMPLETE = "incomplete"
    ARCHIVE = "archive"
    REPLICATION_TEMP = "replication_temp"
    UNKNOWN = "unknown"


MEDIA_EXTENSIONS = frozenset({
    ".mkv",
    ".mp4",
    ".avi",
    ".m4v",
    ".mov",
    ".wmv",
    ".mpg",
    ".mpeg",
    ".ts",
    ".m2ts",
    ".webm",
})

DISCARD_EXTENSIONS = frozenset({
    # Download information
    ".txt",
    ".nfo",
    ".sfv",
    ".url",

    # Images
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".webp",
    ".tif",
    ".tiff",
    ".avif",
    ".heic",
    ".heif",

    # Subtitles
    ".srt",
    ".ass",
    ".ssa",
    ".sub",
    ".idx",
    ".vtt",
    ".sup",
    ".smi",
})

INCOMPLETE_EXTENSIONS = frozenset({
    ".part",
    ".encrypted",
})

ARCHIVE_EXTENSIONS = frozenset({
    ".rar",
    ".zip",
    ".7z",
    ".rev",
})

MULTIPART_ARCHIVE_PATTERN = re.compile(
    r"(?:\.(?:rar|zip|7z)\.\d+|\.[rz]\d{2,})$",
    re.IGNORECASE,
)


def classify_file(path: str | Path) -> FileKind:
    """Classify a filename without performing filesystem operations.

    Classification does not establish readiness or authorize deletion.
    """

    name = Path(path).name.casefold()
    suffix = Path(name).suffix

    # Replication artifacts take precedence over extension matching.
    if ".rh-tmp-" in name:
        return FileKind.REPLICATION_TEMP

    if suffix in INCOMPLETE_EXTENSIONS:
        return FileKind.INCOMPLETE

    if (
        suffix in ARCHIVE_EXTENSIONS
        or MULTIPART_ARCHIVE_PATTERN.search(name)
    ):
        return FileKind.ARCHIVE

    if suffix in MEDIA_EXTENSIONS:
        if any(marker in name for marker in (".sample.", "-sample.", "_sample.")):
            return FileKind.DISCARD
        return FileKind.MEDIA

    if suffix in DISCARD_EXTENSIONS:
        return FileKind.DISCARD

    return FileKind.UNKNOWN
