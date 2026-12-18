import pytest
from fastapi.testclient import TestClient

from app import main

client = TestClient(main.app)
GOOD_KEY = "test-key-123"


@pytest.fixture(autouse=True)
def test_setup(tmp_path, monkeypatch):
    """Every test saves into a temporary folder and uses a known key."""
    monkeypatch.setattr(main, "SAVE_DIR", tmp_path)
    monkeypatch.setenv("LIZARD_DROP_KEY", GOOD_KEY)
    return tmp_path


def upload(name, contents=b"fake photo bytes", key=GOOD_KEY):
    headers = {"X-API-Key": key} if key else {}
    return client.post("/upload", files={"file": (name, contents)}, headers=headers)


# --- secret key ---

def test_correct_key_saves_photo(test_setup):
    response = upload("IMG_0001.HEIC")
    assert response.status_code == 200
    assert (test_setup / "IMG_0001.heic").read_bytes() == b"fake photo bytes"


def test_missing_key_is_refused(test_setup):
    response = upload("IMG_0001.jpg", key=None)
    assert response.status_code == 401
    assert list(test_setup.iterdir()) == []


def test_wrong_key_is_refused():
    assert upload("IMG_0001.jpg", key="guess").status_code == 401


def test_no_key_configured_refuses_everything(monkeypatch):
    monkeypatch.delenv("LIZARD_DROP_KEY")
    assert upload("IMG_0001.jpg").status_code == 401


# --- file type and size ---

def test_non_photo_type_is_refused(test_setup):
    response = upload("virus.exe")
    assert response.status_code == 415
    assert list(test_setup.iterdir()) == []


def test_too_large_is_refused(test_setup, monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    response = upload("big.jpg", contents=b"x" * 11)
    assert response.status_code == 413
    assert list(test_setup.iterdir()) == []


# --- safe file names ---

@pytest.mark.parametrize("sent_name", [
    "..\\..\\Desktop\\evil.jpg",
    "../../Desktop/evil.jpg",
    "C:\\Windows\\evil.jpg",
])
def test_path_traversal_stays_in_folder(test_setup, sent_name):
    response = upload(sent_name)
    assert response.status_code == 200
    assert (test_setup / "evil.jpg").exists()


def test_odd_characters_are_replaced():
    assert main.safe_filename("my photo!.JPG") == "my_photo_.jpg"


# --- no silent overwrites ---

def test_same_name_twice_keeps_both(test_setup):
    upload("IMG_0001.jpg", contents=b"first")
    response = upload("IMG_0001.jpg", contents=b"second")
    assert response.json()["saved_as"] == "IMG_0001-1.jpg"
    assert (test_setup / "IMG_0001.jpg").read_bytes() == b"first"
    assert (test_setup / "IMG_0001-1.jpg").read_bytes() == b"second"
