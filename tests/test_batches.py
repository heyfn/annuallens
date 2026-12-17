"""Batch caching and resume, with a fake converter (no Docling models needed)."""
import pytest

from ingest import parse_pdf as pp


class FakeConverter:
    """Records page ranges; raises on a chosen batch to simulate a crash."""

    def __init__(self, calls, crash_on=None):
        self.calls, self.crash_on = calls, crash_on

    def convert(self, path, page_range):
        if page_range[0] == self.crash_on:
            raise RuntimeError("simulated crash")
        self.calls.append(page_range)

        class Doc:
            def save_as_json(self, p, ensure_ascii=False):
                p.write_text("{}")

        class Result:
            document = Doc()

        return Result()


def run(tmp_path, monkeypatch, num_pages, calls, crash_on=None, logs=None):
    monkeypatch.setattr(pp, "make_converter", lambda: FakeConverter(calls, crash_on))
    pp.convert_in_batches(tmp_path / "x.pdf", tmp_path / "cache", num_pages,
                          log=(logs.append if logs is not None else lambda m: None), batch_pages=25)


def test_batches_cover_all_pages(tmp_path, monkeypatch):
    calls, logs = [], []
    run(tmp_path, monkeypatch, 60, calls, logs=logs)
    assert calls == [(1, 25), (26, 50), (51, 60)]
    assert [(a, b) for a, b, _ in pp.finished_batches(tmp_path / "cache")] == calls
    assert "25/60 pages done" in logs[0] and "60/60 pages done" in logs[-1] and "min left" in logs[0]


def test_resume_after_crash_redoes_only_the_lost_batch(tmp_path, monkeypatch):
    calls = []
    with pytest.raises(RuntimeError):
        run(tmp_path, monkeypatch, 60, calls, crash_on=26)
    assert calls == [(1, 25)]
    calls.clear()
    run(tmp_path, monkeypatch, 60, calls)
    assert calls == [(26, 50), (51, 60)]


def test_batch_without_meta_counts_as_unfinished(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "pages_0001-0025.docling.json").write_text("{}")  # crashed before meta was written
    calls = []
    run(tmp_path, monkeypatch, 30, calls)
    assert calls == [(1, 25), (26, 30)]


def test_new_batch_stops_before_an_existing_one(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    for name in ("pages_0011-0035.docling.json", "pages_0011-0035.meta.json"):
        (cache / name).write_text('{"docling_seconds": 1}')
    calls = []
    run(tmp_path, monkeypatch, 40, calls)
    assert calls == [(1, 10), (36, 40)]


def test_nothing_to_do_builds_no_converter(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    for name in ("pages_0001-0079.docling.json", "pages_0001-0079.meta.json"):
        (cache / name).write_text('{"docling_seconds": 1}')

    def boom():
        raise AssertionError("converter should not be built")

    monkeypatch.setattr(pp, "make_converter", boom)
    pp.convert_in_batches(tmp_path / "x.pdf", cache, 79, log=lambda m: None)
