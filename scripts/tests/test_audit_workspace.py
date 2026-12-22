"""Tests use throwaway fixtures in tmp_path, never official data."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_workspace as audit  # noqa: E402


def test_env_values_are_never_exposed(tmp_path):
    (tmp_path / ".env").write_text(
        "GEMINI_API_KEY=fixture-secret\nexport JWT_SECRET=''\nOTHER=hidden\n", encoding="utf-8"
    )
    status = audit.env_status(tmp_path / ".env")
    assert status["GEMINI_API_KEY"] == "set"
    assert status["JWT_SECRET"] == "empty"
    assert status["MYSQL_HOST"] == "missing"
    report = audit.build_report(tmp_path)
    assert "fixture-secret" not in report and "hidden" not in report


def test_describe_counts_without_copying_records(tmp_path):
    source = tmp_path / "fixture.csv"
    source.write_text('id,name\n1,"two\nlines"\n2,b\n', encoding="utf-8")
    summary = audit.describe(source)
    assert summary == "rows=2; columns=['id', 'name']"


def test_bad_json_is_reported(tmp_path):
    source = tmp_path / "bad.json"
    source.write_text("{", encoding="utf-8")
    assert audit.describe(source).startswith("could not parse")


def test_existing_report_is_not_overwritten(tmp_path):
    target = tmp_path / "docs" / "AUDIT_REPORT.md"
    target.parent.mkdir()
    target.write_text("keep", encoding="utf-8")
    assert audit.main(["--root", str(tmp_path)]) == 1
    assert target.read_text(encoding="utf-8") == "keep"
