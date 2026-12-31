"""Which programs load the video card and the memory: the machine bar's «Видеокарта» and «Память» panels."""
from __future__ import annotations

import sys

from buildbible.onboarding import machine, process_load as pl

GB = 1024 ** 3


def test_processes_of_one_program_add_up_into_one_row():
    names = {1: "chrome", 2: "chrome", 3: "game", 4: "editor"}
    out = pl.summarize(names, ram=[(1, 1 * GB), (2, 2 * GB), (3, 0.5 * GB), (4, 0)], vram=[(3, 4 * GB)], engines={},
                       top=8)
    assert out["available"] is True
    assert [(r["name"], r["processes"], r["gb"]) for r in out["ram"]["items"]] == [("chrome", 2, 3.0), ("game", 1, 0.5)], \
        "a program that uses nothing is not listed"
    assert out["vram"]["items"] == [{"name": "game", "processes": 1, "gb": 4.0}]


def test_beyond_the_top_the_rest_is_one_sum():
    names = {i: f"p{i}" for i in range(1, 11)}
    out = pl.summarize(names, ram=[(i, i * GB) for i in range(1, 11)], vram=[], engines={}, top=3)
    assert [r["name"] for r in out["ram"]["items"]] == ["p10", "p9", "p8"]
    assert out["ram"]["others"] == {"programs": 7, "gb": float(sum(range(1, 8)))}


def test_video_load_counts_engines_the_way_task_manager_does():
    rows = [("pid_7_luid_0x0_0x1_phys_0_eng_0_engtype_3D", 30.0), ("pid_7_luid_0x0_0x1_phys_0_eng_1_engtype_3D", 25.0),
            ("pid_7_luid_0x0_0x1_phys_0_eng_9_engtype_VideoEncode", 40.0),
            ("pid_8_luid_0x0_0x1_phys_0_eng_9_engtype_VideoEncode", 97.0), ("garbage", 50.0)]
    engines = pl.gpu_engines(rows)
    assert engines == {7: (55.0, "3D"), 8: (97.0, "VideoEncode")}, "engines of one type add up, types do not"
    two_cards = [("pid_9_luid_0x0_0x1_phys_0_eng_0_engtype_3D", 70.0), ("pid_9_luid_0x0_0x2_phys_0_eng_0_engtype_3D", 60.0)]
    assert pl.gpu_engines(two_cards) == {9: (70.0, "3D")}, "two video cards are not added together"
    out = pl.summarize({7: "game", 8: "ffmpeg"}, [], [], engines)
    assert [(r["name"], r["percent"], r["engine"]) for r in out["gpu_load"]["items"]] == \
        [("ffmpeg", 97.0, "VideoEncode"), ("game", 55.0, "3D")]


def test_a_process_without_a_name_is_still_shown_by_its_number():
    out = pl.summarize({}, [], [(4242, GB)], {})
    assert out["vram"]["items"][0]["name"] == "процесс 4242"
    assert pl.instance_pid("pid_4242_luid_0x0_0x1_phys_0") == 4242 and pl.instance_pid("chrome") is None


def test_counter_arrays_are_paired_by_position_because_names_repeat():
    # Windows gives every process of one program the same instance name in a counter array.
    pids = [("chrome", 10.0), ("chrome", 11.0), ("_Total", 0.0), ("Idle", 0.0), ("game", 12.0)]
    ram = [("chrome", 100.0), ("chrome", 200.0), ("_Total", 999.0), ("Idle", 0.0), ("game", None)]
    names, rows = pl.pair_processes(pids, ram)
    assert names == {10: "chrome", 11: "chrome", 12: "game"}
    assert rows == [(10, 100.0), (11, 200.0)], "a value the system could not read is left out"
    # arrays that do not line up: only names that occur once are trusted
    names, rows = pl.pair_processes(pids, [("game", 5.0), ("chrome", 1.0)])
    assert names == {12: "game"} and rows == [(12, 5.0)]


def test_linux_sources_are_parsed():
    status = "Name:\tpython3\nVmRSS:\t  2048 kB\nRssAnon:\t  1024 kB\n"
    assert pl.parse_proc_status(status) == ("python3", 1024 * 1024)
    assert pl.parse_proc_status("Name:\tsh\nVmRSS:\t 8 kB\n") == ("sh", 8 * 1024)
    apps = "1234, 512\n99, [N/A]\nbad line\n"
    assert pl.parse_compute_apps(apps) == [(1234, 512 * 1024 * 1024)], "Windows drivers give [N/A]: left out"


def test_a_real_measurement_of_this_computer_has_the_expected_shape():
    out = pl.snapshot()
    if sys.platform == "win32" or sys.platform.startswith("linux"):
        assert out["available"] is True, out
        assert out["ram"]["items"], "some program always uses memory"
        for key in ("ram", "vram", "gpu_load"):
            assert set(out[key]) == {"items", "others"}
    else:
        assert out["available"] is False and out["note"]


def test_the_measurement_is_cached_for_a_few_seconds(monkeypatch):
    calls = []
    monkeypatch.setattr(pl, "_measure", lambda: calls.append(1) or {"available": False, "note": "x"})
    pl.forget()
    first, second = machine.processes(), machine.processes()
    assert len(calls) == 1 and first["note"] == second["note"] == "x" and first["at"]
    pl.forget()


def test_a_failing_system_call_is_a_note_not_a_broken_page(monkeypatch):
    def broken(*_):
        raise TypeError("bad argument")
    monkeypatch.setattr(pl, "_windows", broken)
    monkeypatch.setattr(pl, "_linux", broken)
    pl.forget()
    out = pl.snapshot()
    assert out["available"] is False and "bad argument" in out["note"]
    pl.forget()
