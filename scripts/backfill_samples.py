"""把历史 result_failed_samples 回填到 samples / sample_raw_texts。

用法：
    python scripts/backfill_samples.py
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.db.session import SessionLocal  # noqa: E402
from app.models.models import (  # noqa: E402
    AgentResult,
    ResultFailedSample,
    Sample,
    SampleRawText,
)


def _sample_text(payload):
    for key in ("raw_text", "full_text", "raw_output"):
        value = payload.get(key)
        if isinstance(value, str):
            return value
    return None


def main():
    db = SessionLocal()
    sample_created = sample_updated = raw_created = raw_updated = 0
    sample_cache = {}
    raw_cache = {}
    try:
        rows = db.query(ResultFailedSample).all()
        for row in rows:
            sample_id = str(row.sample_id or "")[:128]
            if not sample_id:
                continue
            payload = row.payload_json or {}
            content = payload.get("sample")
            if not isinstance(content, dict):
                content = None
            label = payload.get("label")
            if label is None and content:
                label = content.get("truth") or content.get("label")
            if label is None:
                label = payload.get("truth")
            label = str(label)[:255] if label is not None else None

            result = db.get(AgentResult, row.result_id)
            agent_id = result.agent_id if result else None
            source = payload.get("source") or (content or {}).get("source") or agent_id
            source = str(source)[:64] if source else None
            sample_type = str(payload.get("sample_type") or "legacy")[:32]

            sample = sample_cache.get(sample_id) or db.get(Sample, sample_id)
            if sample is None:
                sample = Sample(
                    sample_id=sample_id,
                    sample_type=sample_type,
                    content_json=content,
                    label=label,
                    source=source,
                )
                db.add(sample)
                sample_cache[sample_id] = sample
                sample_created += 1
            else:
                sample_cache[sample_id] = sample
                changed = False
                if content is not None and sample.content_json is None:
                    sample.content_json = content
                    changed = True
                if label is not None and sample.label is None:
                    sample.label = label
                    changed = True
                if source is not None and sample.source is None:
                    sample.source = source
                    changed = True
                if changed:
                    sample_updated += 1

            raw_text = _sample_text(payload)
            raw_key = (row.result_id, sample_id)
            raw = raw_cache.get(raw_key) or db.get(SampleRawText, raw_key)
            if raw is None:
                raw = SampleRawText(
                    result_id=row.result_id,
                    sample_id=sample_id,
                    raw_text=raw_text,
                )
                db.add(raw)
                raw_cache[raw_key] = raw
                raw_created += 1
            else:
                raw_cache[raw_key] = raw
                if raw_text and not raw.raw_text:
                    raw.raw_text = raw_text
                    raw_updated += 1

        db.commit()
        print(
            f"✅ 回填完成：samples 新增 {sample_created}、更新 {sample_updated}；"
            f"raw_texts 新增 {raw_created}、更新 {raw_updated}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
