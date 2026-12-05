"""A drawing already read is skipped, so running again costs nothing."""
from drawing_parts.run_folder import already_read


def _run(folder, name, hash_text=None):
    run = folder / name
    run.mkdir(parents=True)
    (run / "part_list.json").write_text("{}", encoding="utf-8")
    if hash_text is not None:
        (run / "drawing_hash.txt").write_text(hash_text, encoding="utf-8")


def test_a_newer_recheck_without_a_hash_still_skips(tmp_path):
    # A re-check saves a newer run with no drawing_hash.txt. It must not make the drawing look unread (it once cost ~$10).
    _run(tmp_path / "D1", "run_1", "abc")
    _run(tmp_path / "D1", "run_2")
    assert already_read(tmp_path, "D1", "abc")


def test_a_revised_pdf_is_read_again(tmp_path):
    _run(tmp_path / "D1", "run_1", "abc")
    assert not already_read(tmp_path, "D1", "xyz")


def test_no_reading_means_not_read(tmp_path):
    _run(tmp_path / "D1", "run_1")
    assert not already_read(tmp_path, "D1", "abc")
    assert not already_read(tmp_path, "D2", "abc")
