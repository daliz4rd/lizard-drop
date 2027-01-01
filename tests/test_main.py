import logging
import os
import threading

import pytest
from fastapi.testclient import TestClient
from starlette.formparsers import MultiPartParser

from app import main

client = TestClient(main.app)
GOOD_KEY = "test-key-123"


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    """Every test saves into temporary folders and uses a known key."""
    media = tmp_path / "media"
    docs = tmp_path / "docs"
    monkeypatch.setattr(main, "MEDIA_DIR", media)
    monkeypatch.setattr(main, "DOCS_DIR", docs)
    monkeypatch.setenv("LIZARD_DROP_KEY", GOOD_KEY)
    return media, docs


@pytest.fixture(autouse=True)
def toasts(monkeypatch):
    """Record notifications instead of popping real ones up. The real notify_arrival
    still runs; only the last step (Windows showing it) is swapped for a recorder."""
    import windows_toasts

    shown = []

    class RecordingToaster:
        def __init__(self, app_name):
            pass

        def show_toast(self, toast):
            shown.append(toast)

    monkeypatch.setattr(windows_toasts, "WindowsToaster", RecordingToaster)
    return shown


@pytest.fixture(autouse=True)
def countdowns(monkeypatch):
    """Swap the real 5-second countdown for one that rings only when a test says so."""

    class FakeTimer:
        ticking = []

        def __init__(self, seconds, job, args):
            self.job, self.args = job, args

        def start(self):
            self.ticking.append(self)

        def cancel(self):
            if self in self.ticking:
                self.ticking.remove(self)

        @classmethod
        def ring(cls):
            while cls.ticking:
                timer = cls.ticking.pop(0)
                timer.job(*timer.args)

    monkeypatch.setattr(main, "Timer", FakeTimer)
    main.waiting.clear()
    main.timers.clear()
    return FakeTimer


@pytest.fixture
def form_reads(monkeypatch):
    """Count how many times the server reads an upload's body."""
    reads = []
    original_parse = MultiPartParser.parse

    async def counting_parse(self):
        reads.append(1)
        return await original_parse(self)

    monkeypatch.setattr(MultiPartParser, "parse", counting_parse)
    return reads


def upload(name, contents=b"fake file bytes", key=GOOD_KEY, using=client):
    headers = {"X-API-Key": key} if key else {}
    return using.post("/upload", files={"file": (name, contents)}, headers=headers)


def saved_files(folders):
    return [p.name for folder in folders if folder.exists() for p in folder.iterdir()]


# --- secret key ---


def test_correct_key_saves_photo(folders):
    media, _ = folders
    response = upload("IMG_0001.HEIC")
    assert response.status_code == 201
    assert (media / "IMG_0001.heic").read_bytes() == b"fake file bytes"


def test_missing_key_is_refused(folders):
    assert upload("IMG_0001.jpg", key=None).status_code == 401
    assert saved_files(folders) == []


def test_wrong_key_is_refused():
    assert upload("IMG_0001.jpg", key="guess").status_code == 401


def test_no_key_configured_refuses_everything(monkeypatch):
    monkeypatch.delenv("LIZARD_DROP_KEY")
    assert upload("IMG_0001.jpg").status_code == 401


def test_non_ascii_key_is_refused_not_a_crash():
    # Headers arrive as Latin-1, so "é" is a real possibility; it used to cause a 500
    assert upload("IMG_0001.jpg", key="caf\u00e9".encode("latin-1")).status_code == 401


def test_wrong_key_is_refused_before_the_upload_is_read(form_reads):
    assert upload("IMG_0001.jpg", key="guess").status_code == 401
    assert form_reads == []  # the body was never parsed or stored


def test_right_key_does_read_the_upload(form_reads):
    # The other outcome: proves form_reads really notices a read
    assert upload("IMG_0001.jpg").status_code == 201
    assert form_reads == [1]


def test_status_page_needs_no_key():
    assert client.get("/").json() == {"status": "ready"}


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_description_pages_are_not_public(path):
    assert client.get(path, headers={"X-API-Key": GOOD_KEY}).status_code == 404
    assert client.get(path).status_code == 401


def test_refusals_are_logged_with_the_senders_ip(caplog):
    with caplog.at_level(logging.WARNING, logger="lizard_drop"):
        upload("IMG_0001.jpg", key="guess")
    assert "wrong key" in caplog.text
    assert "testclient" in caplog.text  # TestClient's stand-in for an IP address


def test_saves_are_logged(caplog):
    with caplog.at_level(logging.INFO, logger="lizard_drop"):
        upload("IMG_0001.jpg")
    assert "Saved" in caplog.text and "IMG_0001.jpg" in caplog.text


# --- file types and where they go ---


def test_video_goes_to_media_folder(folders):
    media, _ = folders
    assert upload("clip.MOV").status_code == 201
    assert (media / "clip.mov").exists()


def test_document_goes_to_docs_folder(folders):
    _, docs = folders
    assert upload("report.pdf").status_code == 201
    assert (docs / "report.pdf").exists()


@pytest.mark.parametrize("name", ["virus.exe", "run.bat", "script.ps1", "noextension"])
def test_runnable_or_unknown_types_are_refused(folders, name):
    assert upload(name).status_code == 415
    assert saved_files(folders) == []


# --- Mark of the Web ---


def zone_tag(path):
    with open(f"{path}:Zone.Identifier", encoding="ascii") as tag:
        return tag.read()


@pytest.mark.skipif(os.name != "nt", reason="Mark of the Web is a Windows (NTFS) feature")
def test_documents_are_tagged_as_downloaded(folders):
    _, docs = folders
    upload("report.docx")
    assert "ZoneId=3" in zone_tag(docs / "report.docx")


@pytest.mark.skipif(os.name != "nt", reason="Mark of the Web is a Windows (NTFS) feature")
def test_photos_are_not_tagged(folders):
    media, _ = folders
    upload("IMG_0001.jpg")
    with pytest.raises(FileNotFoundError):
        zone_tag(media / "IMG_0001.jpg")


# --- size limit and cleanup ---


def test_too_large_is_refused_and_cleaned_up(folders, monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    monkeypatch.setattr(main, "CHUNK_BYTES", 4)
    response = upload("big.jpg", contents=b"x" * 11)
    assert response.status_code == 413
    assert saved_files(folders) == []


def test_exactly_at_limit_is_accepted(monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    monkeypatch.setattr(main, "CHUNK_BYTES", 4)
    assert upload("ok.jpg", contents=b"x" * 10).status_code == 201


def test_declared_too_large_is_refused_before_reading(monkeypatch, form_reads):
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    monkeypatch.setattr(main, "FORM_OVERHEAD_BYTES", 0)
    assert upload("big.jpg", contents=b"x" * 100).status_code == 413
    assert form_reads == []


def test_error_mid_copy_leaves_no_half_file(folders, monkeypatch):
    def disk_fills_up(source, target, limit):
        target.write(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(main, "copy_with_limit", disk_fills_up)
    crash_reporting_client = TestClient(main.app, raise_server_exceptions=False)
    assert upload("IMG_0001.jpg", using=crash_reporting_client).status_code == 500
    assert saved_files(folders) == []


# --- safe file names ---


@pytest.mark.parametrize(
    "sent_name",
    ["..\\..\\Desktop\\evil.jpg", "../../Desktop/evil.jpg", "C:\\Windows\\evil.jpg"],
)
def test_path_traversal_stays_in_folder(folders, sent_name):
    media, _ = folders
    assert upload(sent_name).status_code == 201
    assert (media / "evil.jpg").exists()


@pytest.mark.parametrize(
    ("sent_name", "expected"),
    [
        ("my photo!.JPG", "my_photo_.jpg"),
        ("Café 🦎.jpg", "Café__.jpg"),  # other languages kept; space and emoji replaced
        ("Cafe\u0301.jpg", "Café.jpg"),  # "e" + separate accent mark joined into "é"
        ("invoice\u202egpj.exe", "invoice_gpj.exe"),  # invisible right-to-left flip removed
        ("photo.j:pg", "photo"),  # an extension that isn't plain is dropped
        ("", "file"),
    ],
)
def test_names_are_cleaned(sent_name, expected):
    assert main.safe_filename(sent_name) == expected


# --- arrival notification ---


def test_one_file_is_announced_by_name(folders, toasts, countdowns):
    media, _ = folders
    upload("IMG_0001.jpg")
    assert toasts == []  # not yet: more files may be coming
    countdowns.ring()
    assert len(toasts) == 1
    assert toasts[0].text_fields[0] == "Received IMG_0001.jpg"
    assert toasts[0].launch_action == media.as_uri()  # opens the folder, not the file


def test_several_files_share_one_notification(toasts, countdowns):
    for number in range(18):
        upload(f"IMG_{number}.jpg")
    countdowns.ring()
    assert [toast.text_fields[0] for toast in toasts] == ["Received 18 files"]


def test_new_file_replaces_the_countdown(countdowns):
    upload("a.jpg")
    upload("b.jpg")
    assert len(countdowns.ticking) == 1  # the first one was cancelled, not left ticking


def test_list_is_emptied_after_the_notification(toasts, countdowns):
    upload("a.jpg")
    upload("b.jpg")
    countdowns.ring()
    upload("c.jpg")
    countdowns.ring()
    assert [toast.text_fields[0] for toast in toasts] == ["Received 2 files", "Received c.jpg"]


def test_each_folder_gets_its_own_notification(folders, toasts, countdowns):
    media, docs = folders
    upload("a.jpg")
    upload("b.jpg")
    upload("report.pdf")
    countdowns.ring()
    assert {toast.launch_action: toast.text_fields[0] for toast in toasts} == {
        media.as_uri(): "Received 2 files",
        docs.as_uri(): "Received report.pdf",
    }


def test_countdown_that_rings_too_late_to_cancel_is_harmless(folders, toasts, countdowns):
    media, _ = folders
    upload("a.jpg")
    main.show_batch(media)
    main.show_batch(media)
    assert len(toasts) == 1


def test_real_countdown_restarts_and_rings_once(folders, toasts, monkeypatch):
    media, _ = folders
    monkeypatch.setattr(main, "Timer", threading.Timer)
    monkeypatch.setattr(main, "BATCH_SECONDS", 0.3)
    main.announce_later(media / "a.jpg")
    first = main.timers[media]
    main.announce_later(media / "b.jpg")
    main.timers[media].join(timeout=5)
    first.join(timeout=5)
    assert [toast.text_fields[0] for toast in toasts] == ["Received 2 files"]


def test_refused_upload_sends_no_notification(toasts, countdowns):
    upload("IMG_0001.jpg", key="guess")
    upload("virus.exe")
    countdowns.ring()
    assert toasts == []


def test_notification_failure_still_saves(folders, monkeypatch, countdowns, caplog):
    media, _ = folders
    import windows_toasts

    def broken_toaster(app_name):
        raise RuntimeError("notifications unavailable")

    monkeypatch.setattr(windows_toasts, "WindowsToaster", broken_toaster)
    assert upload("IMG_0001.jpg").status_code == 201
    countdowns.ring()
    assert (media / "IMG_0001.jpg").exists()
    assert "notification failed" in caplog.text


# --- no silent overwrites ---


def test_same_name_twice_keeps_both(folders):
    media, _ = folders
    upload("IMG_0001.jpg", contents=b"first")
    response = upload("IMG_0001.jpg", contents=b"second")
    assert response.json()["saved_as"] == "IMG_0001-1.jpg"
    assert (media / "IMG_0001.jpg").read_bytes() == b"first"
    assert (media / "IMG_0001-1.jpg").read_bytes() == b"second"


def test_reply_does_not_reveal_the_pc_folder_path():
    assert "saved_in" not in upload("IMG_0001.jpg").json()
