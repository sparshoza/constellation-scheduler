from scripts import check_copy


def test_no_em_dashes():
    assert check_copy.main(["README.md", "docs", "web/src", "backend", "planner"]) == 0


def test_check_copy_flags_em_dash(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_text("one \u2014 two\n", encoding="utf-8")
    assert check_copy.main([str(tmp_path)]) == 1


def test_check_copy_skips_missing_paths_and_binaries(tmp_path):
    (tmp_path / "blob.bin").write_bytes(b"\x00\xe2\x80\x94")
    assert check_copy.main([str(tmp_path), str(tmp_path / "missing")]) == 0
