import hashlib
import shutil
import urllib.request
from pathlib import Path


class DownloadError(Exception):
    """The file could not be downloaded, or is not the file we expect."""


def download(url: str, sha256: str, destination: Path) -> None:
    """Download a file, unless it is already there, and check that its content is what we expect."""
    if destination.exists() and checksum(destination) == sha256:
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    # Written under another name first, so `destination` only ever holds a complete, checked file.
    partial = destination.with_name(destination.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=30) as response, partial.open("wb") as file:
            shutil.copyfileobj(response, file)
        actual = checksum(partial)
        if actual != sha256:
            raise DownloadError(f"Wrong checksum for {url}: expected {sha256}, got {actual}")
        partial.replace(destination)
    except OSError as error:
        # OSError covers network errors, timeouts and a full disk.
        raise DownloadError(f"Could not download {url}: {error}") from error
    finally:
        partial.unlink(missing_ok=True)


def checksum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
