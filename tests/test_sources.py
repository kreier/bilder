"""Tests for Bilder read-only source connectors."""

from types import SimpleNamespace
import sys

import pytest

from bilder.sources import (
    FilesystemSourceConnector,
    InvalidSourcePathError,
    SmbSourceConnector,
    UnconfiguredSourceConnector,
    load_source_from_env,
    normalize_relative_path,
    parse_smb_credentials_file,
)


def test_normalize_relative_path_rejects_traversal():
    assert normalize_relative_path("") == ""
    assert normalize_relative_path("2024/05/") == "2024/05"
    assert normalize_relative_path("2024\\05") == "2024/05"

    with pytest.raises(InvalidSourcePathError):
        normalize_relative_path("../secret")

    with pytest.raises(InvalidSourcePathError):
        normalize_relative_path("2024/../../etc")

    with pytest.raises(InvalidSourcePathError):
        normalize_relative_path("/etc/passwd")


def test_filesystem_source_connect_and_single_layer_listing(tmp_path):
    (tmp_path / "2024" / "01").mkdir(parents=True)
    (tmp_path / "2023").mkdir()
    (tmp_path / "@eaDir").mkdir()
    (tmp_path / "#recycle").mkdir()
    (tmp_path / "root_photo.jpg").write_bytes(b"jpg")
    (tmp_path / ".DS_Store").write_bytes(b"meta")

    connector = FilesystemSourceConnector(name="Synthetic NAS", root_path=tmp_path)

    status = connector.test_connection()
    assert status.connected is True
    assert status.source_type == "filesystem"
    assert status.read_only_mode is True

    root_listing = connector.list_layer("")
    assert root_listing.rel_path == ""
    assert root_listing.parent_path is None
    assert [f.name for f in root_listing.folders] == ["2023", "2024"]
    assert root_listing.folder_count == 2
    assert root_listing.file_count == 1
    assert root_listing.hidden_count == 3  # @eaDir, #recycle, .DS_Store

    with_hidden = connector.list_layer("", include_hidden=True)
    assert [f.name for f in with_hidden.folders] == ["#recycle", "2023", "2024", "@eaDir"]

    sub_listing = connector.list_layer("2024")
    assert sub_listing.rel_path == "2024"
    assert sub_listing.parent_path == ""
    assert [f.name for f in sub_listing.folders] == ["01"]
    assert sub_listing.folders[0].rel_path == "2024/01"


def test_parse_smb_credentials_file_and_env_loader_never_leaks_password(tmp_path):
    cred_file = tmp_path / "smbcreds"
    cred_file.write_text(
        "# Read-only NAS account\nusername=bilder_ro\npassword=super-secret-value\n",
        encoding="utf-8",
    )

    user, pwd = parse_smb_credentials_file(cred_file)
    assert user == "bilder_ro"
    assert pwd == "super-secret-value"

    connector = load_source_from_env(
        {
            "BILDER_SOURCE_NAME": "Test NAS",
            "BILDER_SOURCE_TYPE": "smb",
            "BILDER_SMB_HOST": "nas.example.local",
            "BILDER_SMB_SHARE": "photo",
            "BILDER_SMB_CREDENTIALS_FILE": str(cred_file),
        }
    )

    assert isinstance(connector, SmbSourceConnector)
    status = connector.describe()
    assert status.source_type == "smb"
    assert status.target == "//nas.example.local/photo"
    assert status.username == "bilder_ro"
    assert status.credentials_configured is True
    assert "super-secret-value" not in str(status.to_dict())


def test_smb_source_connector_mocked_scandir(monkeypatch):
    class FakeEntry:
        def __init__(self, name: str, is_dir: bool) -> None:
            self.name = name
            self._is_dir = is_dir

        def is_dir(self, follow_symlinks: bool = False) -> bool:
            return self._is_dir

        def stat(self, follow_symlinks: bool = False):
            return SimpleNamespace(st_mtime=1700000000.0)

    class FakeScandir:
        def __init__(self, entries):
            self._entries = entries

        def __enter__(self):
            return iter(self._entries)

        def __exit__(self, exc_type, exc, tb):
            return False

    seen_calls: list[tuple[str, dict]] = []

    def fake_scandir(path: str, **kwargs):
        seen_calls.append((path, kwargs))
        return FakeScandir(
            [
                FakeEntry("2025", True),
                FakeEntry("2024", True),
                FakeEntry("@eaDir", True),
                FakeEntry("readme.txt", False),
            ]
        )

    fake_module = SimpleNamespace(scandir=fake_scandir)
    monkeypatch.setitem(sys.modules, "smbclient", fake_module)

    connector = SmbSourceConnector(
        name="Mock DiskStation",
        host="nas.example.local",
        share="photo",
        username="bilder_ro",
        password="secret",
    )

    status = connector.test_connection()
    assert status.connected is True
    assert "secret" not in str(status.to_dict())

    listing = connector.list_layer("")
    assert [f.name for f in listing.folders] == ["2024", "2025"]
    assert listing.file_count == 1
    assert listing.hidden_count == 1
    assert seen_calls[0][0] == "\\\\nas.example.local\\photo"
    assert seen_calls[0][1]["username"] == "bilder_ro"


def test_unconfigured_source_when_no_env_vars():
    connector = load_source_from_env({})
    if isinstance(connector, UnconfiguredSourceConnector):
        status = connector.describe()
        assert status.configured is False
        assert status.connected is False


def test_filesystem_estimate_tree_counts_folders_files_and_bytes(tmp_path):
    (tmp_path / "1993" / "summer").mkdir(parents=True)
    (tmp_path / "2024").mkdir()
    (tmp_path / "@eaDir" / "thumbs").mkdir(parents=True)

    (tmp_path / "root.jpg").write_bytes(b"a" * 100)
    (tmp_path / "1993" / "a.jpg").write_bytes(b"b" * 250)
    (tmp_path / "1993" / "summer" / "b.jpg").write_bytes(b"c" * 350)
    (tmp_path / "2024" / "c.jpg").write_bytes(b"d" * 1000)
    (tmp_path / "@eaDir" / "thumbs" / "t.jpg").write_bytes(b"e" * 9999)

    connector = FilesystemSourceConnector(name="Synthetic NAS", root_path=tmp_path)
    estimate = connector.estimate_tree("")

    assert estimate.total_folders == 3  # 1993, 1993/summer, 2024
    assert estimate.total_files == 4  # root + 3 in year folders (skips @eaDir)
    assert estimate.total_bytes == 1700
    assert estimate.root_files_count == 1
    assert estimate.root_files_bytes == 100
    assert estimate.skipped_hidden == 1

    by_name = {c.name: c for c in estimate.children}
    assert by_name["1993"].folder_count == 1
    assert by_name["1993"].file_count == 2
    assert by_name["1993"].total_bytes == 600
    assert by_name["2024"].folder_count == 0
    assert by_name["2024"].file_count == 1
    assert by_name["2024"].total_bytes == 1000
