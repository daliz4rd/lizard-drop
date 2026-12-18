import pytest
from fastapi.testclient import TestClient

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
    # Record notifications instead of popping real ones up during tests
    notified.clear()
    monkeypatch.setattr(main, "notify_arrival", notified.append)
    return media, docs


notified = []


def upload(name, contents=b"fake file bytes", key=GOOD_KEY):
    headers = {"X-API-Key": key} if key else {}
    return client.post("/upload", files={"file": (name, contents)}, headers=headers)


def saved_files(folders):
    return [p.name for folder in folders if folder.exists() for p in folder.iterdir()]


# --- secret key ---

def test_correct_key_saves_photo(folders):
    media, _ = folders
    response = upload("IMG_0001.HEIC")
    assert response.status_code == 200
    assert (media / "IMG_0001.heic").read_bytes() == b"fake file bytes"


def test_missing_key_is_refused(folders):
    assert upload("IMG_0001.jpg", key=None).status_code == 401
    assert saved_files(folders) == []


def test_wrong_key_is_refused():
    assert upload("IMG_0001.jpg", key="guess").status_code == 401


def test_no_key_configured_refuses_everything(monkeypatch):
    monkeypatch.delenv("LIZARD_DROP_KEY")
    assert upload("IMG_0001.jpg").status_code == 401


# --- file types and where they go ---

def test_video_goes_to_media_folder(folders):
    media, _ = folders
    assert upload("clip.MOV").status_code == 200
    assert (media / "clip.mov").exists()


def test_document_goes_to_docs_folder(folders):
    _, docs = folders
    assert upload("report.pdf").status_code == 200
    assert (docs / "report.pdf").exists()


@pytest.mark.parametrize("name", ["virus.exe", "run.bat", "script.ps1", "noextension"])
def test_runnable_or_unknown_types_are_refused(folders, name):
    assert upload(name).status_code == 415
    assert saved_files(folders) == []


# --- size limit ---

def test_too_large_is_refused_and_cleaned_up(folders, monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    monkeypatch.setattr(main, "CHUNK_BYTES", 4)
    response = upload("big.jpg", contents=b"x" * 11)
    assert response.status_code == 413
    assert saved_files(folders) == []


def test_exactly_at_limit_is_accepted(monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    monkeypatch.setattr(main, "CHUNK_BYTES", 4)
    assert upload("ok.jpg", contents=b"x" * 10).status_code == 200


# --- safe file names ---

@pytest.mark.parametrize("sent_name", [
    "..\\..\\Desktop\\evil.jpg",
    "../../Desktop/evil.jpg",
    "C:\\Windows\\evil.jpg",
])
def test_path_traversal_stays_in_folder(folders, sent_name):
    media, _ = folders
    assert upload(sent_name).status_code == 200
    assert (media / "evil.jpg").exists()


def test_odd_characters_are_replaced():
    assert main.safe_filename("my photo!.JPG") == "my_photo_.jpg"


# --- arrival notification ---

def test_saved_file_triggers_one_notification(folders):
    media, _ = folders
    upload("IMG_0001.jpg")
    assert notified == [media / "IMG_0001.jpg"]


def test_refused_upload_sends_no_notification():
    upload("IMG_0001.jpg", key="guess")
    upload("virus.exe")
    assert notified == []


def test_notification_failure_still_saves(folders, monkeypatch):
    media, _ = folders
    monkeypatch.undo()  # put the real notify_arrival back...
    monkeypatch.setattr(main, "MEDIA_DIR", media)
    monkeypatch.setenv("LIZARD_DROP_KEY", GOOD_KEY)

    def broken_toaster(*args, **kwargs):
        raise RuntimeError("notifications unavailable")

    import windows_toasts
    monkeypatch.setattr(windows_toasts, "WindowsToaster", broken_toaster)  # ...but make Windows refuse
    response = upload("IMG_0001.jpg")
    assert response.status_code == 200
    assert (media / "IMG_0001.jpg").exists()


# --- no silent overwrites ---

def test_same_name_twice_keeps_both(folders):
    media, _ = folders
    upload("IMG_0001.jpg", contents=b"first")
    response = upload("IMG_0001.jpg", contents=b"second")
    assert response.json()["saved_as"] == "IMG_0001-1.jpg"
    assert (media / "IMG_0001.jpg").read_bytes() == b"first"
    assert (media / "IMG_0001-1.jpg").read_bytes() == b"second"
