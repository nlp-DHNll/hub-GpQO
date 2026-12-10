"""历史详情：实时评分快照随归档一起返回。"""
import storage.archive
from models import InterviewEvaluationReport, LiveScoreRecord
from storage.archive import SessionArchive


def test_detail_returns_live_scores_from_archive(monkeypatch, tmp_path):
    monkeypatch.setattr(storage.archive, "ARCHIVE_ROOT", tmp_path)
    archive = SessionArchive.create("d" * 32, {"status": "completed", "title": "算法工程师"})
    archive.write_json("report.json", InterviewEvaluationReport(overall_score=42))
    for index, overall in enumerate([20.0, None], 1):
        archive.append_jsonl("live_scores.jsonl", LiveScoreRecord(
            recorded_at=f"2026-12-09T00:0{index}:00+00:00", elapsed_seconds=60 * index, turn_count=4,
            available=overall is not None, overall=overall, error="" if overall is not None else "JEV 请求失败",
        ), LiveScoreRecord)

    detail = archive.detail()

    assert [item["elapsed_seconds"] for item in detail["live_scores"]] == [60, 120]
    assert detail["live_scores"][0]["overall"] == 20.0
    assert detail["live_scores"][1]["available"] is False and detail["live_scores"][1]["error"] == "JEV 请求失败"
    assert "live_evaluations" not in detail
    assert detail["report"]["overall_score"] == 42
