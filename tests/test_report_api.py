"""MySQL 版最小链路 API 测试：上传研判型报告 JSON -> 算分 -> 报告接口返回。"""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import run_server
from app.db.session import SessionLocal
from app.models.models import (
    AgentResult,
    Batch,
    MetricResult,
    ResultFailedSample,
    UploadEvent,
)

client = TestClient(run_server.app)

RUN_IDS = ["v190_test", "v190_split", "v190_rawtext", "v190_empty_sample"]


SAMPLE = {
    "category": "detect",
    "total_samples": 600,
    "valid_samples": 600,
    "dimensions": {
        "accuracy": {
            "f1_score": {
                "black_samples": 300,
                "black_correct": 291,
                "white_samples": 300,
                "white_correct": 295,
            }
        },
        "reliability": {"stability_rate": 1.0},
        "content_quality": {"content_correctness": 0.92},
        "performance": {"avg_response_time": 9.74},
    },
    "failed_samples": [],
    "invalid_samples": [],
}

SPLIT_A = {
    "category": "detect",
    "total_samples": 300,
    "valid_samples": 300,
    "dimensions": {
        "accuracy": {
            "f1_score": {
                "black_samples": 150,
                "black_correct": 145,
                "white_samples": 150,
                "white_correct": 147,
            }
        },
        "reliability": {"stability_rate": 1.0},
        "content_quality": {"content_correctness": 0.92},
        "performance": {"avg_response_time": 9.74},
    },
    "failed_samples": [{"sample_id": "s1", "reason": "timeout"}],
    "invalid_samples": [],
}

SPLIT_B = {
    "category": "detect",
    "total_samples": 300,
    "valid_samples": 300,
    "dimensions": {
        "accuracy": {
            "f1_score": {
                "black_samples": 150,
                "black_correct": 146,
                "white_samples": 150,
                "white_correct": 148,
            }
        },
        "reliability": {"stability_rate": 1.0},
        "content_quality": {"content_correctness": 0.92},
        "performance": {"avg_response_time": 9.74},
    },
    "failed_samples": [{"sample_id": "s1", "reason": "timeout"}],
    "invalid_samples": [],
}


def cleanup_runs():
    db = SessionLocal()
    try:
        batches = db.query(Batch).filter(Batch.run_id.in_(RUN_IDS)).all()
        batch_ids = [b.id for b in batches]
        if batch_ids:
            result_ids = [
                r.id for r in db.query(AgentResult).filter(AgentResult.batch_id.in_(batch_ids)).all()
            ]
            if result_ids:
                db.query(UploadEvent).filter(UploadEvent.result_id.in_(result_ids)).delete(
                    synchronize_session=False
                )
                db.query(MetricResult).filter(MetricResult.result_id.in_(result_ids)).delete(
                    synchronize_session=False
                )
                db.query(ResultFailedSample).filter(
                    ResultFailedSample.result_id.in_(result_ids)
                ).delete(synchronize_session=False)
            db.query(UploadEvent).filter(UploadEvent.batch_id.in_(batch_ids)).delete(
                synchronize_session=False
            )
            db.query(AgentResult).filter(AgentResult.batch_id.in_(batch_ids)).delete(
                synchronize_session=False
            )
            db.query(Batch).filter(Batch.id.in_(batch_ids)).delete(synchronize_session=False)
            db.commit()
    finally:
        db.close()


@pytest.fixture()
def isolated_results():
    cleanup_runs()
    yield
    cleanup_runs()


def _upload(agent_id, run_id, model, data):
    return client.post(
        "/api/v1/results",
        params={"agent_id": agent_id, "run_id": run_id, "model": model},
        json=data,
    )


def test_upload_then_report(isolated_results):
    resp = _upload("waf_dedup", "v190_test", "190", SAMPLE)
    assert resp.status_code == 200, resp.text

    report = client.get("/api/v1/batches/v190_test/report", params={"category": "detect"})
    assert report.status_code == 200, report.text
    data = report.json()["data"]
    assert data["agent_count"] == 1
    agent = data["agents"][0]
    assert agent["agent_id"] == "waf_dedup"
    assert agent["agent_score"] == 97.5
    assert agent["rating"] == "S"
    assert agent["f1"]["f1_score"] == 0.9765
    assert data["overall"]["score"] == 97.5
    assert data["overall"]["rating"] == "S"


def test_split_upload_aggregates_like_single(isolated_results):
    assert _upload("waf_dedup", "v190_split", "190", SPLIT_A).status_code == 200
    assert _upload("waf_dedup", "v190_split", "190", SPLIT_B).status_code == 200

    report = client.get("/api/v1/batches/v190_split/report", params={"category": "detect"}).json()["data"]
    agent = report["agents"][0]
    assert agent["total_samples"] == 600
    assert agent["valid_samples"] == 600
    assert agent["f1"]["f1_score"] == 0.9765
    assert agent["failed_count"] == 1  # sample_id 去重


def test_duplicate_upload_rejected(isolated_results):
    first = _upload("waf_dedup", "v190_test", "190", SAMPLE)
    assert first.status_code == 200, first.text
    duplicate = _upload("waf_dedup", "v190_test", "190", SAMPLE)
    assert duplicate.status_code == 409, duplicate.text
    detail = duplicate.json()["detail"]
    assert detail["code"] == "DUPLICATE_UPLOAD"
    assert detail["existing"]["upload_id"] == first.json()["upload_id"]


def test_delete_upload_recomputes(isolated_results):
    a = _upload("waf_dedup", "v190_split", "190", SPLIT_A)
    b = _upload("waf_dedup", "v190_split", "190", SPLIT_B)
    assert a.status_code == 200 and b.status_code == 200
    upload_a = a.json()["upload_id"]
    upload_b = b.json()["upload_id"]

    deleted = client.delete(f"/api/v1/uploads/{upload_a}")
    assert deleted.status_code == 200, deleted.text
    data = deleted.json()["data"]
    assert data["already_deleted"] is False
    assert data["remaining_active_uploads"] == 1
    assert data["result_deleted"] is False

    detail = client.get("/api/v1/batches/v190_split/agents/waf_dedup").json()["data"]
    assert detail["total_samples"] == 300
    assert detail["f1"]["tp"] == 146
    assert detail["f1"]["fn"] == 4
    assert detail["f1"]["fp"] == 2
    assert detail["f1"]["tn"] == 148

    # 删除后重复删除应幂等
    again = client.delete(f"/api/v1/uploads/{upload_a}")
    assert again.status_code == 200
    assert again.json()["data"]["already_deleted"] is True

    # 删除最后一条：派生结果消失
    last = client.delete(f"/api/v1/uploads/{upload_b}")
    assert last.status_code == 200
    last_data = last.json()["data"]
    assert last_data["remaining_active_uploads"] == 0
    assert last_data["result_deleted"] is True
    assert last_data["aggregate"] is None
    assert client.get("/api/v1/batches/v190_split/report").status_code == 404

    # 软删除后允许重新上传同一文件
    reup = _upload("waf_dedup", "v190_split", "190", SPLIT_A)
    assert reup.status_code == 200, reup.text
    detail = client.get("/api/v1/batches/v190_split/agents/waf_dedup").json()["data"]
    assert detail["total_samples"] == 300
    assert detail["f1"]["tp"] == 145

    history = client.get("/api/v1/uploads", params={"run_id": "v190_split"}).json()["data"]
    assert history["total"] == 3
    assert sum(1 for item in history["items"] if item["is_deleted"]) == 2
    assert history["items"][0]["result_status"] == "success"


def test_model_run_id_mismatch(isolated_results):
    resp = _upload("waf_dedup", "v180_test", "190", SAMPLE)
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "MODEL_BATCH_MISMATCH"


def test_invalid_run_id(isolated_results):
    resp = _upload("waf_dedup", "v190_../evil", "190", SAMPLE)
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "INVALID_RUN_ID"


RAW_TEXT_SAMPLE = {
    "category": "detect",
    "total_samples": 20,
    "valid_samples": 18,
    "dimensions": {
        "accuracy": {
            "f1_score": {
                "black_samples": 10,
                "black_correct": 9,
                "white_samples": 10,
                "white_correct": 9,
            }
        },
        "reliability": {"stability_rate": 1.0},
        "content_quality": {"content_correctness": 0.9},
        "performance": {"avg_response_time": 9.0},
    },
    "failed_samples": [
        {
            # 兼容 results.json 的样本级格式：file / full_text / correct
            "file": "01267f7a26ae9b6ef958c27b8082f2ac77419f0e2577c8f6fb52e4c2d6bd63eb.zip",
            "truth": "恶意",
            "verdict": "正常",
            "correct": False,
            "full_text": "# AI 分析\n该文件为正常文件。",
            "full_thinking": "推理过程……",
            "elapsed": 40.41,
        },
        {
            # 新契约：显式 sample_id + raw_text，不要求 reason
            "sample_id": "explicit_raw_text_001",
            "raw_text": "AI 原始输出……",
            "elapsed": 1.2,
        },
    ],
    "invalid_samples": [],
}


def test_failed_sample_allows_empty_reason_and_raw_text(isolated_results):
    data = {
        **SAMPLE,
        "total_samples": 601,
        "failed_samples": [{"sample_id": "empty-001"}],
    }
    resp = _upload("waf_dedup", "v190_empty_sample", "190", data)
    assert resp.status_code == 200, resp.text

    detail = client.get("/api/v1/batches/v190_empty_sample/agents/waf_dedup").json()["data"]
    assert detail["failed_count"] == 1
    sample = detail["failed_samples"][0]
    assert sample["sample_id"] == "empty-001"
    assert "reason" not in sample
    assert not sample.get("raw_text")


def test_failed_sample_raw_text_compatible(isolated_results):
    """failed_samples 兼容 raw_text / full_text / file / correct 新格式。"""
    resp = _upload("waf_dedup", "v190_rawtext", "190", RAW_TEXT_SAMPLE)
    assert resp.status_code == 200, resp.text

    detail = client.get("/api/v1/batches/v190_rawtext/agents/waf_dedup")
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["failed_count"] == 2

    by_id = {s["sample_id"]: s for s in data["failed_samples"]}
    alias = by_id["01267f7a26ae9b6ef958c27b8082f2ac77419f0e2577c8f6fb52e4c2d6bd63eb.zip"]
    assert alias["reason"] == "模型判定与真值不一致"
    assert alias["raw_text"] == "# AI 分析\n该文件为正常文件。"
    assert alias["truth"] == "恶意"
    assert alias["verdict"] == "正常"
    assert alias["full_thinking"] == "推理过程……"

    explicit = by_id["explicit_raw_text_001"]
    assert explicit["raw_text"] == "AI 原始输出……"
    assert "reason" not in explicit


def test_batches_enhanced_fields_and_filters(isolated_results):
    assert _upload("waf_dedup", "v190_test", "190", SAMPLE).status_code == 200

    data = client.get(
        "/api/v1/batches", params={"category": "detect", "keyword": "v190_test"}
    ).json()["data"]
    row = next(item for item in data if item["run_id"] == "v190_test")
    assert row["total_samples"] == 600
    assert row["valid_samples"] == 600
    assert row["last_uploaded_at"]

    # model / rating 过滤
    assert client.get(
        "/api/v1/batches",
        params={"keyword": "v190_test", "model": "190", "rating": "S"},
    ).json()["data"]
    assert (
        client.get(
            "/api/v1/batches", params={"keyword": "v190_test", "rating": "A"}
        ).json()["data"]
        == []
    )

    # 日期过滤
    assert (
        client.get(
            "/api/v1/batches", params={"keyword": "v190_test", "start_date": "2100-01-01"}
        ).json()["data"]
        == []
    )
    assert client.get(
        "/api/v1/batches",
        params={
            "keyword": "v190_test",
            "start_date": "2000-01-01",
            "end_date": "2100-01-01",
        },
    ).json()["data"]

    # 非法日期
    bad = client.get("/api/v1/batches", params={"start_date": "not-a-date"})
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "INVALID_DATE"


def test_scoring_config():
    resp = client.get("/api/v1/scoring-config")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["version"] >= 1
    weights = data["category_weights"]
    assert {"detect", "generate", "query", "qa"} <= set(weights)
    assert weights["detect"]["accuracy"] == 90
    rules = data["rating_rules"]
    assert rules["S"]["min_score"] == 90
    assert rules["S"]["min_dimension"] == 85


def test_uploads_list(isolated_results):
    assert _upload("waf_dedup", "v190_test", "190", SAMPLE).status_code == 200
    assert _upload("waf_dedup", "v190_split", "190", SPLIT_A).status_code == 200
    assert _upload("waf_dedup", "v190_split", "190", SPLIT_B).status_code == 200

    resp = client.get("/api/v1/uploads", params={"run_id": "v190_split"})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["total"] == 2
    assert len(data["items"]) == 2
    first, second = data["items"]
    assert first["upload_id"] > second["upload_id"]  # 最新的在前
    assert first["run_id"] == "v190_split"
    assert first["agent_id"] == "waf_dedup"
    assert first["agent_name"] == "WAF降噪"
    assert first["model"] == "190"
    assert first["model_display"] == "190一体机"
    assert first["uploaded_at"]
    assert first["result_status"] == "success"

    # 分页
    page = client.get(
        "/api/v1/uploads", params={"run_id": "v190_split", "limit": 1, "offset": 1}
    ).json()["data"]
    assert page["total"] == 2
    assert len(page["items"]) == 1
    assert page["items"][0]["upload_id"] == second["upload_id"]

    # agent 过滤
    empty = client.get(
        "/api/v1/uploads", params={"run_id": "v190_test", "agent_id": "not_exists"}
    ).json()["data"]
    assert empty["total"] == 0
    assert empty["items"] == []

    # 错误分支
    missing = client.get("/api/v1/uploads", params={"run_id": "v190_missing"})
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "BATCH_NOT_FOUND"

    bad = client.get("/api/v1/uploads", params={"limit": 0})
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "INVALID_PAGINATION"


def test_compare_prefetch(isolated_results):
    assert _upload("waf_dedup", "v190_test", "190", SAMPLE).status_code == 200
    assert _upload("waf_dedup", "v190_split", "190", SPLIT_A).status_code == 200
    assert _upload("waf_dedup", "v190_split", "190", SPLIT_B).status_code == 200

    resp = client.get(
        "/api/v1/compare", params={"run_a": "v190_test", "run_b": "v190_split"}
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["run_a"]["run_id"] == "v190_test"
    assert data["run_b"]["run_id"] == "v190_split"
    assert len(data["agents"]) == 1
    assert data["agents"][0]["agent_id"] == "waf_dedup"
    assert "guardrail_triggered" in data


def test_agents_and_batches(isolated_results):
    assert _upload("waf_dedup", "v190_test", "190", SAMPLE).status_code == 200

    agents = client.get("/api/v1/agents", params={"category": "detect"}).json()["data"]
    assert len(agents) == 5
    assert all(a["category"] == "detect" for a in agents)

    batches = client.get("/api/v1/batches", params={"category": "detect"}).json()["data"]
    assert any(b["run_id"] == "v190_test" for b in batches)
