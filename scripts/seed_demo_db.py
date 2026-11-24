"""生成并写入三批次演示数据到 MySQL。

批次：
  v180_20261110 / model=180
  v190_20261118 / model=190
  vcloud_20261101 / model=cloud

用法：
    python scripts/seed_demo_db.py
"""
import copy
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "scripts"))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.db.session import SessionLocal  # noqa: E402
from app.models.models import (  # noqa: E402
    AgentResult,
    Batch,
    MetricResult,
    ResultFailedSample,
    UploadEvent,
)
from app.services.db_report_service import save_upload_to_db  # noqa: E402
from gen_test_data import gen_test_data  # noqa: E402


def perturb(data: dict, f1_delta: int, rate_factor: float, score_factor: float, time_factor: float) -> dict:
    """对演示数据做轻微扰动，让版本对比/趋势有差异。"""
    result = copy.deepcopy(data)
    for dim, metrics in (result.get("dimensions") or {}).items():
        if not isinstance(metrics, dict):
            continue
        for key, value in list(metrics.items()):
            if key == "f1_score" and isinstance(value, dict):
                for prefix in ("black", "white"):
                    total = int(value.get(f"{prefix}_samples", 0) or 0)
                    correct = int(value.get(f"{prefix}_correct", 0) or 0)
                    delta = f1_delta if prefix == "black" else int(f1_delta / 2)
                    value[f"{prefix}_correct"] = max(0, min(total, correct + delta))
            elif dim == "performance" and isinstance(value, (int, float)):
                metrics[key] = round(max(0.01, float(value) * time_factor), 2)
            elif isinstance(value, (int, float)):
                if key == "content_compliance":
                    metrics[key] = round(min(100.0, max(0.0, float(value) * score_factor)), 1)
                else:
                    metrics[key] = round(min(1.0, max(0.0, float(value) * rate_factor)), 4)
    return result


def clear_results(db):
    db.query(UploadEvent).delete(synchronize_session=False)
    db.query(MetricResult).delete(synchronize_session=False)
    db.query(ResultFailedSample).delete(synchronize_session=False)
    db.query(AgentResult).delete(synchronize_session=False)
    db.query(Batch).delete(synchronize_session=False)
    db.commit()


def main():
    batches = [
        ("v180_20261110", "180", dict(f1_delta=-12, rate_factor=0.96, score_factor=0.95, time_factor=1.10)),
        ("v190_20261118", "190", dict(f1_delta=0, rate_factor=1.00, score_factor=1.00, time_factor=1.00)),
        ("vcloud_20261101", "cloud", dict(f1_delta=-5, rate_factor=0.98, score_factor=0.98, time_factor=1.00)),
    ]
    base = gen_test_data()

    db = SessionLocal()
    try:
        clear_results(db)
        for run_id, model, profile in batches:
            for agent_id, raw in base.items():
                data = perturb(raw, **profile)
                save_upload_to_db(db, agent_id, run_id, model, data)
            print(f"✅ 写入批次 {run_id}（{model}）")

        print("\n演示数据写入完成：")
        for run_id, model, _ in batches:
            print(f"  {run_id} / {model}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
