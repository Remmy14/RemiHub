"""Pure media naming rules, independent of placement and tracking."""

import re
from pathlib import Path

from backend.services.plex_library import (
    FileKind,
    classify_file,
    get_library,
)


class MediaNamingError(ValueError):
    """A media filename cannot be safely converted to a Plex path."""


YEAR_PATTERN = re.compile(
    r"(?<!\d)(?:18|19|20)\d{2}(?!\d)"
)

PARENTHESIZED_YEAR_PATTERN = re.compile(
    r"\(((?:18|19|20)\d{2})\)"
)

TV_EPISODE_PATTERN = re.compile(
    r"S(?P<season>\d{1,2})"
    r"E(?P<episode>\d{1,2})(?!\d)"
    r"(?:-E(?P<end>\d{1,2})(?!\d))?"
)

TV_EP_PATTERN = re.compile(
    r"EP(?P<episode>\d{1,2})(?!\d)"
)

TV_X_PATTERN = re.compile(
    r"(?P<season>\d{1,2})X"
    r"(?P<episode>\d{1,2})(?!\d)"
)

RESOLUTION_PATTERN = re.compile(
    r"\d{3,4}P"
)


def _safe_component(value: str) -> str:
    """Reject empty or unsafe destination path components."""

    if (
        not value
        or value in {".", ".."}
        or "/" in value
        or "\\" in value
        or any(ord(char) < 32 for char in value)
    ):
        raise MediaNamingError(
            "Invalid destination path component"
        )

    return value


def _find_title_year(
    value: str,
) -> tuple[str, str | None]:
    """Preserve historical year parsing, preferring explicit years."""

    explicit = PARENTHESIZED_YEAR_PATTERN.search(value)

    if explicit:
        title = value[:explicit.start()].strip()

        if title:
            return title, explicit.group(1)

    for match in YEAR_PATTERN.finditer(value):
        title = value[:match.start()].strip()

        if title:
            return title, match.group()

    return value.strip(), None


def movie_filename(source: str | Path) -> str:
    """Return a Movie-style filename, also used for Concerts."""

    path = Path(source)
    stem = path.stem.replace(".", " ")

    title, year = _find_title_year(stem)

    if year is None:
        raise MediaNamingError(
            "Movie or concert release year not found"
        )

    title = _safe_component(
        title.rstrip(" (").strip().title()
    )

    extension = path.suffix.lower()

    return _safe_component(
        f"{title} ({year}){extension}"
    )


def tv_relative_path(source: str | Path) -> Path:
    """Return the series/season/episode path for a TV file."""

    path = Path(source)

    item = path.stem.upper().replace(".", " ")

    episode_end = None

    match = TV_EPISODE_PATTERN.search(item)

    if match:
        season = int(match.group("season"))
        episode = int(match.group("episode"))

        if match.group("end") is not None:
            episode_end = int(match.group("end"))

    else:
        match = TV_EP_PATTERN.search(item)

        if match:
            season = 1
            episode = int(match.group("episode"))

        else:
            match = TV_X_PATTERN.search(item)

            if not match:
                raise MediaNamingError(
                    "TV season and episode number not found"
                )

            season = int(match.group("season"))
            episode = int(match.group("episode"))

    if (
        episode_end is not None
        and episode_end < episode
    ):
        raise MediaNamingError(
            "TV episode range is reversed"
        )

    remaining = item[match.end():]

    # Do not silently truncate an unsupported episode range.
    if re.match(r"[-+]?E\d", remaining):
        raise MediaNamingError(
            "Unsupported TV episode range"
        )

    series = (
        item[:match.start()]
        .replace("-", "")
        .strip()
        .title()
    )

    # Preserve the historical special series names.
    if series.upper() == "MXC":
        series = "MXC Most Extreme Elimination Challenge"

    series = series.replace(" Ii ", " II ")
    series = series.replace("Bbc", "BBC")

    series_title, year = _find_title_year(series)

    if year:
        series_title = (
            series_title
            .replace("(", "")
            .replace(")", "")
            .strip()
        )

        series = f"{series_title} ({year})"

    series = _safe_component(series)

    extra = (
        remaining
        .replace("-", "")
        .replace("(", "")
        .replace(")", "")
    )

    resolution = RESOLUTION_PATTERN.search(extra)

    episode_title = ""

    if resolution:
        title = extra[:resolution.start()].strip().title()

        if title:
            episode_title = f" - {title}"

    episode_range = (
        f"-E{episode_end:02d}"
        if episode_end is not None
        else ""
    )

    filename = _safe_component(
        f"{series} - S{season:02d}E{episode:02d}"
        f"{episode_range}{episode_title}"
        f"{path.suffix.lower()}"
    )

    return (
        Path(series)
        / f"Season {season:02d}"
        / filename
    )


def media_relative_path(
    library: str,
    source: str | Path,
) -> Path:
    """Return a destination relative to the Plex media root.

    This function does not inspect, create, move or delete files.
    """

    definition = get_library(library)

    if classify_file(source) is not FileKind.MEDIA:
        raise MediaNamingError(
            "Source is not a supported media file"
        )

    if definition.naming_strategy == "movie":
        relative = Path(movie_filename(source))

    elif definition.naming_strategy == "tv":
        relative = tv_relative_path(source)

    else:
        raise MediaNamingError(
            "Unsupported library naming strategy"
        )

    return Path(definition.name) / relative
