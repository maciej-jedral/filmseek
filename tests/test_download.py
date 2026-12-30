import hashlib
from pathlib import Path

import pytest

from filmseek.loading.download import DownloadError, download

CONTENT = b"forty-two thousand films"
SHA256 = hashlib.sha256(CONTENT).hexdigest()


# The tests download from file:// addresses, which need no web server.
def test_a_file_is_downloaded_only_once(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_bytes(CONTENT)
    destination = tmp_path / "data" / "films"

    download(source.as_uri(), SHA256, destination)
    assert destination.read_bytes() == CONTENT

    source.unlink()
    download(source.as_uri(), SHA256, destination)


def test_a_failed_download_leaves_no_file_and_the_next_one_works(tmp_path: Path) -> None:
    source = tmp_path / "source"
    destination = tmp_path / "data" / "films"

    with pytest.raises(DownloadError, match="No such file"):
        download(source.as_uri(), SHA256, destination)
    assert list(destination.parent.iterdir()) == []

    source.write_bytes(CONTENT)
    download(source.as_uri(), SHA256, destination)
    assert destination.read_bytes() == CONTENT


def test_a_wrong_checksum_leaves_no_file(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_bytes(CONTENT[:10])
    destination = tmp_path / "data" / "films"

    with pytest.raises(DownloadError, match="Wrong checksum"):
        download(source.as_uri(), SHA256, destination)
    assert list(destination.parent.iterdir()) == []


def test_a_damaged_file_is_downloaded_again(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_bytes(CONTENT)
    destination = tmp_path / "films"
    destination.write_bytes(b"damaged")

    download(source.as_uri(), SHA256, destination)
    assert destination.read_bytes() == CONTENT
