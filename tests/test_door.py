import psutil
import pytest

from app import door


class FakeProcess:
    """Stands in for a real program, so tests never start or stop anything."""

    def __init__(self, command, parents=(), obeys_ctrl_c=True):
        self.command, self.family, self.obeys = command, list(parents), obeys_ctrl_c
        self.killed = False

    def cmdline(self):
        return self.command.split()

    def parents(self):
        return self.family

    def kill(self):
        self.killed = True


@pytest.fixture(autouse=True)
def world(monkeypatch):
    """A pretend PC: what's on the port, which windows opened, and what was said."""

    class World:
        ready = False
        on_port = None
        opened = 0
        ctrl_c = []
        said = []

    pc = World()
    pc.ctrl_c, pc.said = [], []

    def open_window():
        pc.opened += 1
        pc.ready = True

    def wait_procs(processes, timeout):
        return [p for p in processes if p.obeys], [p for p in processes if not p.obeys]

    monkeypatch.setattr(door, "is_ready", lambda: pc.ready)
    monkeypatch.setattr(door, "who_has_the_port", lambda: pc.on_port)
    monkeypatch.setattr(door, "open_window_minimised", open_window)
    monkeypatch.setattr(door, "press_ctrl_c", pc.ctrl_c.append)
    monkeypatch.setattr(door, "say", lambda title, detail: pc.said.append(title))
    monkeypatch.setattr(door.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(psutil, "wait_procs", wait_procs)
    return pc


def test_hi_opens_the_receiver_and_says_so(world):
    door.hi()
    assert world.opened == 1
    assert world.said == ["Lizard Drop is open"]


def test_hi_twice_opens_only_one(world):
    door.hi()
    door.hi()
    assert world.opened == 1
    assert world.said[-1] == "Lizard Drop is already open"


def test_hi_does_not_fight_another_program_for_the_port(world):
    world.on_port = FakeProcess("other-server.exe")
    door.hi()
    assert world.opened == 0
    assert world.said == ["Lizard Drop can't open"]


def test_hi_says_when_the_receiver_never_answers(world, monkeypatch):
    monkeypatch.setattr(door, "open_window_minimised", lambda: None)
    monkeypatch.setattr(door, "START_SECONDS", 0)
    door.hi()
    assert world.said == ["Lizard Drop didn't open"]


def test_bye_stops_the_receiver_and_closes_its_window(world):
    window = FakeProcess("cmd.exe /c start-lizard-drop.cmd")
    helper = FakeProcess("uv run uvicorn app.main:app")
    desktop = FakeProcess("explorer.exe")
    world.on_port = FakeProcess("python uvicorn app.main:app", [helper, window, desktop])
    door.bye()
    assert world.ctrl_c == [world.on_port]  # asked nicely first
    assert window.killed
    assert not world.on_port.killed and not helper.killed  # they stopped by themselves
    assert not desktop.killed
    assert world.said == ["Lizard Drop is closed"]


def test_bye_forces_a_frozen_receiver(world):
    world.on_port = FakeProcess("python uvicorn app.main:app", obeys_ctrl_c=False)
    door.bye()
    assert world.on_port.killed


def test_bye_never_stops_another_program(world):
    world.on_port = FakeProcess("other-server.exe")
    door.bye()
    assert world.ctrl_c == [] and not world.on_port.killed
    assert world.said == ["Nothing was closed"]


def test_bye_when_already_closed(world):
    door.bye()
    assert world.said == ["Lizard Drop is already closed"]
