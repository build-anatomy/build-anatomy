"""Declared ZIP sizes, independent of build observations and presentation.

Reading the central directory does not check payload integrity or wheel
compliance. No member is decompressed, imported or extracted here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import hashlib
import os
from pathlib import Path
import re
import zipfile

from packaging.utils import InvalidWheelFilename, parse_wheel_filename


@dataclass(frozen=True)
class WheelMember:
    path: str
    compressed_bytes: int
    uncompressed_bytes: int


@dataclass(frozen=True)
class WheelIdentity:
    distribution: str
    version: str
    build_tag: str
    tags: tuple[str, ...]


def filename_identity(filename: str) -> WheelIdentity | None:
    try:
        name, version, build, tags = parse_wheel_filename(filename)
    except InvalidWheelFilename:
        return None
    return WheelIdentity(
        str(name), str(version), "".join(map(str, build)), tuple(sorted(map(str, tags)))
    )


def validate_member_path(path: str) -> None:
    # Inspect the original string, before PurePosixPath can erase '.' or empty
    # components. Backslashes/drive paths are unsafe on a different host too.
    if (
        not path
        or "\x00" in path
        or "\\" in path
        or re.match(r"^[A-Za-z]:", path)
        or any(part in {"", ".", ".."} for part in path.split("/"))
    ):
        raise ValueError(f"Unsafe wheel member path: {path!r}")


@dataclass(frozen=True)
class WheelObservation:
    filename: str
    archive_bytes: int
    members: tuple[WheelMember, ...]
    sha256: str | None = None
    identity: WheelIdentity | None = None
    latest_member_date: str | None = None

    @property
    def compressed_bytes(self) -> int:
        return sum(m.compressed_bytes for m in self.members)

    @property
    def uncompressed_bytes(self) -> int:
        return sum(m.uncompressed_bytes for m in self.members)

    @property
    def overhead_bytes(self) -> int:
        return self.archive_bytes - self.compressed_bytes


def validate_observation(wheel: WheelObservation) -> None:
    seen: set[str] = set()
    if wheel.archive_bytes < 0:
        raise ValueError("Negative archive size")
    if wheel.latest_member_date is not None:
        date.fromisoformat(wheel.latest_member_date)
    for member in wheel.members:
        validate_member_path(member.path)
        if member.path in seen:
            raise ValueError(f"Duplicate wheel members: {member.path!r}")
        seen.add(member.path)
        if member.compressed_bytes < 0 or member.uncompressed_bytes < 0:
            raise ValueError(f"Negative member size: {member.path!r}")
    if wheel.overhead_bytes < 0:
        raise ValueError("Wheel member sizes exceed the archive size")


def read_wheel(path: Path, *, fingerprint: bool = False) -> WheelObservation:
    """Collect inventory; optionally hash archive bytes and parse its filename.

    Build reports don't need a digest. Standalone snapshots do, so hash the same
    open file used for the inventory, without opening any ZIP member streams.
    """
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        digest = (
            hashlib.file_digest(stream, "sha256").hexdigest() if fingerprint else None
        )
        stream.seek(0)
        try:
            with zipfile.ZipFile(stream) as archive:
                members = []
                dates = []
                for info in archive.infolist():
                    # ZipInfo truncates filename at NUL; do not silently accept it.
                    original = info.orig_filename
                    validate_member_path(original[:-1] if info.is_dir() else original)
                    if not info.is_dir():
                        # ZIP stores file modification dates, not a build date.
                        # They may be normalized for reproducibility; retain the
                        # latest valid date without implying a timezone or using
                        # the downloaded archive's host filesystem timestamp.
                        try:
                            dates.append(date(*info.date_time[:3]))
                        except ValueError:
                            pass
                        members.append(
                            WheelMember(original, info.compress_size, info.file_size)
                        )
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Cannot read wheel ZIP {path.name!r}: {exc}") from exc
    result = WheelObservation(
        path.name,
        size,
        tuple(members),
        digest,
        filename_identity(path.name) if fingerprint else None,
        max(dates).isoformat() if dates else None,
    )
    validate_observation(result)
    return result
