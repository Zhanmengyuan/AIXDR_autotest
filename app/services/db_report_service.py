"""MySQL 版报告服务。

写入：上传报告 JSON → 校验（由路由负责）→ 分批聚合 → 算分 → 写库。
读取：批次报告 / 智能体详情 / 版本对比 / 趋势 / 智能体配置。
"""
import hashlib
import json
import os
import re
from collections import defaultdict
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.models import (
    Agent,
    AgentConfigVersion,
    AgentMetricConfig,
    AgentResult,
    Batch,
    MetricResult,
    ResultFailedSample,
    Sample,
    SampleRawText,
    ScoringConfig,
    UploadEvent,
)
from core.aggregator import merge_result
from core.reporter.summary_reporter import calculate_overall_scores, process_agent
from core.scoring_engine import calculate_rating, compare_metric, version_decision
from core.validator import ManifestRegistry, normalize_sample_items

CATEGORY_DISPLAY = {
    "detect": "检测研判类",
    "generate": "内容生成类",
    "query": "查询类",
    "qa": "知识问答类",
}

MODEL_DISPLAY = {
    "180": "180一体机",
    "190": "190一体机",
    "cloud": "云端大模型",
}


def model_display(model: str) -> str:
    return MODEL_DISPLAY.get(model, model or "未知")


def _infer_test_date(run_id: str) -> date:
    match = re.search(r"(20\d{6})", run_id)
    if match:
        value = match.group(1)
        return datetime.strptime(value, "%Y%m%d").date()
    return datetime.now().date()


def _flatten_dimension_scores(raw: Dict[str, Any]) -> Dict[str, float]:
    result: Dict[str, float] = {}
    for dim, scores in (raw or {}).items():
        if isinstance(scores, list) and scores:
            result[dim] = round(sum(scores) / len(scores), 2)
        elif isinstance(scores, (int, float)):
            result[dim] = round(float(scores), 2)
    return result


def _current_config_version(db: Session, agent_id: str) -> Optional[int]:
    row = (
        db.query(AgentConfigVersion)
        .filter_by(agent_id=agent_id, is_current=True)
        .order_by(AgentConfigVersion.config_version.desc())
        .first()
    )
    if row is None:
        row = (
            db.query(AgentConfigVersion)
            .filter_by(agent_id=agent_id)
            .order_by(AgentConfigVersion.config_version.desc())
            .first()
        )
    return row.config_version if row else None


def _latest_scoring_version(db: Session) -> int:
    row = db.query(ScoringConfig).order_by(ScoringConfig.version.desc()).first()
    return row.version if row else 1


def _config_map(db: Session, agent_id: str, config_version: int) -> Dict[str, AgentMetricConfig]:
    rows = (
        db.query(AgentMetricConfig)
        .filter_by(agent_id=agent_id, config_version=config_version)
        .order_by(AgentMetricConfig.sort_order)
        .all()
    )
    return {row.metric_key: row for row in rows}


def _get_or_create_batch(db: Session, run_id: str, model: str) -> Batch:
    batch = db.query(Batch).filter_by(run_id=run_id).with_for_update().one_or_none()
    if batch is None:
        batch = Batch(
            run_id=run_id,
            model=model,
            model_display=model_display(model),
            test_date=_infer_test_date(run_id),
            status="active",
        )
        db.add(batch)
        db.flush()
    return batch


def _sample_text(sample: Dict[str, Any]) -> Optional[str]:
    for key in ("raw_text", "full_text", "raw_output"):
        value = sample.get(key)
        if isinstance(value, str):
            return value
    return None


def _sample_label(sample: Dict[str, Any]) -> Optional[str]:
    value = sample.get("label")
    content = sample.get("sample")
    if value is None and isinstance(content, dict):
        value = content.get("truth") or content.get("label")
    if value is None:
        value = sample.get("truth")
    return str(value)[:255] if value is not None else None


def _sample_source(sample: Dict[str, Any], agent_id: str) -> str:
    value = sample.get("source")
    content = sample.get("sample")
    if value is None and isinstance(content, dict):
        value = content.get("source")
    return str(value or agent_id)[:64]


def _upsert_sample(db: Session, sample: Dict[str, Any], sample_id: str, agent_id: str) -> None:
    content = sample.get("sample")
    if not isinstance(content, dict):
        content = None
    sample_type = str(sample.get("sample_type") or "file")[:32]
    label = _sample_label(sample)
    source = _sample_source(sample, agent_id)

    row = db.get(Sample, sample_id)
    if row is None:
        db.add(
            Sample(
                sample_id=sample_id,
                sample_type=sample_type,
                content_json=content,
                label=label,
                source=source,
            )
        )
        return

    row.sample_type = sample_type
    if content is not None:
        row.content_json = content
    if label is not None:
        row.label = label
    if source:
        row.source = source


def _sample_items(raw: Dict[str, Any]) -> Dict[str, tuple]:
    """按 sample_id 去重合并 failed/invalid 样本，failed 优先。"""
    items: Dict[str, tuple] = {}
    for sample_type, field in (("failed", "failed_samples"), ("invalid", "invalid_samples")):
        for sample in raw.get(field, []) or []:
            if not isinstance(sample, dict):
                continue
            sample_id = str(sample.get("sample_id") or "")[:128]
            if not sample_id:
                continue
            items.setdefault(sample_id, (sample_type, sample))
    return items


class DuplicateUploadError(Exception):
    """同一 batch+agent 已存在相同规范化 payload。"""

    def __init__(self, existing: Dict[str, Any]):
        self.existing = existing
        super().__init__("duplicate upload")


def canonical_payload_hash(data: Dict[str, Any]) -> str:
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _duplicate_info(event: UploadEvent, run_id: str) -> Dict[str, Any]:
    return {
        "upload_id": event.id,
        "agent_id": event.agent_id,
        "run_id": run_id,
        "file_name": event.file_name,
        "uploaded_at": (
            event.uploaded_at.strftime("%Y-%m-%d %H:%M:%S")
            if event.uploaded_at
            else None
        ),
    }


def _delete_agent_result(db: Session, batch_id: int, agent_id: str) -> None:
    result = (
        db.query(AgentResult)
        .filter_by(batch_id=batch_id, agent_id=agent_id)
        .one_or_none()
    )
    if result is None:
        return
    db.query(SampleRawText).filter_by(result_id=result.id).delete(synchronize_session=False)
    db.query(ResultFailedSample).filter_by(result_id=result.id).delete(
        synchronize_session=False
    )
    db.query(MetricResult).filter_by(result_id=result.id).delete(synchronize_session=False)
    db.query(UploadEvent).filter(
        UploadEvent.batch_id == batch_id,
        UploadEvent.agent_id == agent_id,
    ).update({UploadEvent.result_id: None}, synchronize_session=False)
    db.delete(result)
    db.flush()


def _rebuild_agent_result(
    db: Session,
    batch: Batch,
    agent_id: str,
    manifest,
    config_version: int,
    scoring_version: int,
    uploaded_by: Optional[int] = None,
) -> Optional[AgentResult]:
    """按有效 upload_events 重放，重建派生结果。"""
    events = (
        db.query(UploadEvent)
        .filter(
            UploadEvent.batch_id == batch.id,
            UploadEvent.agent_id == agent_id,
            UploadEvent.deleted_at.is_(None),
        )
        .order_by(UploadEvent.id.asc())
        .all()
    )
    if not events:
        _delete_agent_result(db, batch.id, agent_id)
        return None

    raw = dict(events[0].payload_json or {})
    raw["model"] = batch.model
    for event in events[1:]:
        raw = merge_result(raw, event.payload_json or {}, manifest)
        raw["model"] = batch.model

    registry = ManifestRegistry.get_instance()
    processed = process_agent(agent_id, raw, registry)
    dimension_scores = _flatten_dimension_scores(processed.get("dimension_scores", {}))
    performance = processed.get("performance_raw", {}) or {}

    result = (
        db.query(AgentResult)
        .filter_by(batch_id=batch.id, agent_id=agent_id)
        .with_for_update()
        .one_or_none()
    )
    agent = db.get(Agent, agent_id)
    category = raw.get("category", agent.category if agent else None)

    if result is None:
        result = AgentResult(
            batch_id=batch.id,
            agent_id=agent_id,
            category=category,
            agent_config_version=config_version,
            scoring_config_version=scoring_version,
            raw_json=raw,
            uploaded_by=uploaded_by,
            uploaded_at=datetime.now(),
        )
        db.add(result)
        db.flush()
    else:
        result.category = category
        result.agent_config_version = config_version
        result.scoring_config_version = scoring_version
        result.raw_json = raw
        if uploaded_by is not None:
            result.uploaded_by = uploaded_by
        result.uploaded_at = datetime.now()

    result.total_samples = int(raw.get("total_samples", 0) or 0)
    result.valid_samples = int(raw.get("valid_samples", 0) or 0)
    result.agent_score = processed.get("agent_score", 0)
    result.rating = processed.get("rating", "D")
    result.dimension_scores_json = dimension_scores
    result.performance_json = performance
    db.flush()

    db.query(MetricResult).filter_by(result_id=result.id).delete(synchronize_session=False)
    cfg_by_key = _config_map(db, agent_id, config_version)
    for dim, metrics in (processed.get("metric_details", {}) or {}).items():
        for key, detail in metrics.items():
            cfg = cfg_by_key.get(key)
            if cfg is None:
                continue
            db.add(
                MetricResult(
                    result_id=result.id,
                    metric_config_id=cfg.id,
                    metric_key=key,
                    raw_value_json=detail.get("raw_value"),
                    standard_score=detail.get("score"),
                    detail_json=detail.get("detail") or {},
                )
            )
    for key, value in performance.items():
        cfg = cfg_by_key.get(key)
        if cfg is None or cfg.metric_type != "display_only":
            continue
        db.add(
            MetricResult(
                result_id=result.id,
                metric_config_id=cfg.id,
                metric_key=key,
                raw_value_json=value,
                standard_score=None,
                detail_json={"unit": "s"},
            )
        )

    sample_items = _sample_items(raw)

    db.query(SampleRawText).filter_by(result_id=result.id).delete(synchronize_session=False)
    for sample_id, (_sample_type, sample) in sample_items.items():
        _upsert_sample(db, sample, sample_id, agent_id)
    db.flush()
    for sample_id, (_sample_type, sample) in sample_items.items():
        db.add(
            SampleRawText(
                result_id=result.id,
                sample_id=sample_id,
                raw_text=_sample_text(sample),
            )
        )

    db.query(ResultFailedSample).filter_by(result_id=result.id).delete(
        synchronize_session=False
    )
    for sample_id, (sample_type, sample) in sample_items.items():
        payload = dict(sample)
        for key in ("raw_text", "full_text", "raw_output"):
            payload.pop(key, None)
        reason_value = sample.get("reason")
        db.add(
            ResultFailedSample(
                result_id=result.id,
                sample_id=sample_id,
                sample_type=sample_type,
                reason=(str(reason_value)[:255] if reason_value else None),
                payload_json=payload,
            )
        )

    db.query(UploadEvent).filter(
        UploadEvent.batch_id == batch.id,
        UploadEvent.agent_id == agent_id,
        UploadEvent.deleted_at.is_(None),
    ).update({UploadEvent.result_id: result.id}, synchronize_session=False)
    db.flush()
    return result


def _result_summary(result: Optional[AgentResult]) -> Optional[Dict[str, Any]]:
    if result is None:
        return None
    return {
        "agent_score": float(result.agent_score) if result.agent_score is not None else 0.0,
        "rating": result.rating,
        "total_samples": result.total_samples,
        "valid_samples": result.valid_samples,
    }


def save_upload_to_db(
    db: Session,
    agent_id: str,
    run_id: str,
    model: str,
    data: Dict[str, Any],
    uploaded_by: Optional[int] = None,
    file_name: Optional[str] = None,
) -> Dict[str, Any]:
    """上传报告 JSON 写入 MySQL；按有效事件重放聚合。"""
    normalize_sample_items(data)

    registry = ManifestRegistry.get_instance()
    manifest = registry.get_manifest(agent_id)
    agent = db.get(Agent, agent_id)
    if manifest is None or agent is None:
        raise ValueError(f"agent_id '{agent_id}' 未注册")

    config_version = _current_config_version(db, agent_id)
    if config_version is None:
        raise ValueError(f"agent_id '{agent_id}' 没有配置版本")

    batch = _get_or_create_batch(db, run_id, model)
    payload_hash = canonical_payload_hash(data)

    existing = (
        db.query(UploadEvent)
        .filter(
            UploadEvent.batch_id == batch.id,
            UploadEvent.agent_id == agent_id,
            UploadEvent.payload_hash == payload_hash,
            UploadEvent.deleted_at.is_(None),
        )
        .order_by(UploadEvent.id.asc())
        .first()
    )
    if existing is not None:
        raise DuplicateUploadError(_duplicate_info(existing, run_id))

    safe_file_name = None
    if file_name:
        safe_file_name = (
            os.path.basename(str(file_name).replace("\\", "/")).strip()[:255] or None
        )

    event = UploadEvent(
        batch_id=batch.id,
        agent_id=agent_id,
        file_name=safe_file_name,
        uploaded_by=uploaded_by,
        uploaded_at=datetime.now(),
        payload_json=data,
        payload_hash=payload_hash,
        total_samples=int(data.get("total_samples", 0) or 0),
        valid_samples=int(data.get("valid_samples", 0) or 0),
    )
    db.add(event)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(UploadEvent)
            .filter(
                UploadEvent.batch_id == batch.id,
                UploadEvent.agent_id == agent_id,
                UploadEvent.payload_hash == payload_hash,
                UploadEvent.deleted_at.is_(None),
            )
            .order_by(UploadEvent.id.asc())
            .first()
        )
        if existing is not None:
            raise DuplicateUploadError(_duplicate_info(existing, run_id))
        raise

    scoring_version = _latest_scoring_version(db)
    result = _rebuild_agent_result(
        db,
        batch,
        agent_id,
        manifest,
        config_version,
        scoring_version,
        uploaded_by,
    )
    event.result_id = result.id if result is not None else None

    db.commit()
    return {
        "agent_id": agent_id,
        "run_id": run_id,
        "model": model,
        "upload_id": event.id,
        "payload_hash": payload_hash,
        "result_id": result.id if result is not None else None,
        "agent_score": (
            float(result.agent_score) if result is not None and result.agent_score is not None else None
        ),
        "rating": result.rating if result is not None else None,
        "saved_to": f"mysql://{run_id}/{agent_id}",
    }


def delete_upload_event_db(
    db: Session,
    upload_id: int,
    deleted_by: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """软删除一次上传，并按剩余有效事件重算聚合结果。"""
    event = db.query(UploadEvent).filter_by(id=upload_id).one_or_none()
    if event is None:
        return None

    batch_id = event.batch_id
    agent_id = event.agent_id
    batch = db.query(Batch).filter_by(id=batch_id).with_for_update().one()
    event = db.query(UploadEvent).filter_by(id=upload_id).with_for_update().one()
    run_id = batch.run_id

    remaining_query = db.query(UploadEvent).filter(
        UploadEvent.batch_id == batch_id,
        UploadEvent.agent_id == agent_id,
        UploadEvent.deleted_at.is_(None),
    )

    if event.deleted_at is not None:
        result = db.query(AgentResult).filter_by(batch_id=batch_id, agent_id=agent_id).one_or_none()
        return {
            "upload_id": upload_id,
            "run_id": run_id,
            "agent_id": agent_id,
            "deleted_at": event.deleted_at.strftime("%Y-%m-%d %H:%M:%S"),
            "already_deleted": True,
            "remaining_active_uploads": remaining_query.count(),
            "result_deleted": result is None,
            "aggregate": _result_summary(result),
        }

    event.deleted_at = datetime.now()
    if deleted_by is not None:
        event.deleted_by = deleted_by
    # SessionLocal 关闭了 autoflush，重放前必须显式落盘软删除
    db.flush()

    manifest = ManifestRegistry.get_instance().get_manifest(agent_id)
    config_version = _current_config_version(db, agent_id)
    scoring_version = _latest_scoring_version(db)
    if manifest is not None and config_version is not None:
        result = _rebuild_agent_result(
            db,
            batch,
            agent_id,
            manifest,
            config_version,
            scoring_version,
        )
    else:
        _delete_agent_result(db, batch_id, agent_id)
        result = None

    remaining = remaining_query.count()
    db.commit()
    return {
        "upload_id": upload_id,
        "run_id": run_id,
        "agent_id": agent_id,
        "deleted_at": event.deleted_at.strftime("%Y-%m-%d %H:%M:%S"),
        "already_deleted": False,
        "remaining_active_uploads": remaining,
        "result_deleted": result is None,
        "aggregate": _result_summary(result),
    }


def _sample_payload(
    row: ResultFailedSample,
    raw_text_map: Optional[Dict[str, Optional[str]]] = None,
    include_raw_text: bool = True,
) -> Dict[str, Any]:
    """把 result_failed_samples 还原成前端可展示的样本对象。"""
    payload = dict(row.payload_json or {})
    payload.setdefault("sample_id", row.sample_id)
    if row.reason and not payload.get("reason"):
        payload["reason"] = row.reason

    if include_raw_text:
        if raw_text_map is not None and row.sample_id in raw_text_map:
            payload["raw_text"] = raw_text_map[row.sample_id] or ""
        elif not payload.get("raw_text"):
            raw = payload.get("full_text") or payload.get("raw_output")
            if raw:
                payload["raw_text"] = raw
    else:
        for key in ("raw_text", "full_text", "raw_output"):
            payload.pop(key, None)
    return payload


def _payload_from_prefetched(
    result: AgentResult,
    batch: Batch,
    agent: Agent,
    metric_rows: List[MetricResult],
    sample_rows: List[ResultFailedSample],
    cfg_by_id: Dict[int, AgentMetricConfig],
    raw_text_map: Optional[Dict[str, Optional[str]]] = None,
    include_raw_text: bool = True,
) -> Dict[str, Any]:
    metric_details: Dict[str, Dict[str, Any]] = defaultdict(dict)
    f1_detail: Dict[str, Any] = {}
    for row in metric_rows:
        cfg = cfg_by_id.get(row.metric_config_id)
        if cfg is None:
            continue
        metric_details[cfg.dimension][cfg.metric_key] = {
            "raw_value": row.raw_value_json,
            "score": float(row.standard_score) if row.standard_score is not None else None,
            "detail": row.detail_json or {},
            "name_cn": cfg.name_cn,
            "type": cfg.metric_type,
        }
        if cfg.metric_key == "f1_score":
            f1_detail = row.detail_json or {}

    failed_samples = [
        _sample_payload(s, raw_text_map, include_raw_text)
        for s in sample_rows
        if s.sample_type == "failed"
    ]
    invalid_samples = [
        _sample_payload(s, raw_text_map, include_raw_text)
        for s in sample_rows
        if s.sample_type == "invalid"
    ]
    dimension_scores = result.dimension_scores_json or {}

    return {
        "agent_id": result.agent_id,
        "name": agent.name,
        "category": result.category,
        "category_display": CATEGORY_DISPLAY.get(result.category, result.category),
        "model": batch.model,
        "agent_config_version": result.agent_config_version,
        "total_samples": result.total_samples,
        "valid_samples": result.valid_samples,
        "dimension_scores": dimension_scores,
        "agent_score": float(result.agent_score) if result.agent_score is not None else 0.0,
        "rating": result.rating or "D",
        "f1": f1_detail,
        "metric_details": dict(metric_details),
        "performance": result.performance_json or {},
        "failed_samples": failed_samples,
        "invalid_samples": invalid_samples,
        "failed_count": len(failed_samples),
        "invalid_count": len(invalid_samples),
    }


def _result_payload(db: Session, result: AgentResult, batch: Batch, agent: Agent) -> Dict[str, Any]:
    metric_rows = db.query(MetricResult).filter_by(result_id=result.id).all()
    sample_rows = db.query(ResultFailedSample).filter_by(result_id=result.id).all()
    raw_rows = db.query(SampleRawText).filter_by(result_id=result.id).all()
    raw_text_map = {row.sample_id: row.raw_text for row in raw_rows}
    cfg_ids = {row.metric_config_id for row in metric_rows}
    if cfg_ids:
        cfg_by_id = {
            cfg.id: cfg
            for cfg in db.query(AgentMetricConfig).filter(AgentMetricConfig.id.in_(cfg_ids)).all()
        }
    else:
        cfg_by_id = {}
    return _payload_from_prefetched(
        result,
        batch,
        agent,
        metric_rows,
        sample_rows,
        cfg_by_id,
        raw_text_map=raw_text_map,
        include_raw_text=True,
    )


def _overall_dimension_scores(agents: List[Dict[str, Any]]) -> Dict[str, float]:
    values: Dict[str, List[float]] = defaultdict(list)
    for agent in agents:
        for dim, score in (agent.get("dimension_scores") or {}).items():
            values[dim].append(float(score))
    return {dim: round(sum(items) / len(items), 1) for dim, items in values.items() if items}


def _rating_counts(agents: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
    for agent in agents:
        rating = agent.get("rating", "D")
        counts[rating] = counts.get(rating, 0) + 1
    return counts


def build_batch_report_db(
    db: Session,
    run_id: str,
    category: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    batch = db.query(Batch).filter_by(run_id=run_id).one_or_none()
    if batch is None:
        return None

    query = db.query(AgentResult).filter_by(batch_id=batch.id)
    if category:
        query = query.filter_by(category=category)
    results = query.all()
    if not results:
        return None

    result_ids = [row.id for row in results]
    agent_ids = {row.agent_id for row in results}
    metric_rows = (
        db.query(MetricResult).filter(MetricResult.result_id.in_(result_ids)).all()
        if result_ids
        else []
    )
    sample_rows = (
        db.query(ResultFailedSample)
        .filter(ResultFailedSample.result_id.in_(result_ids))
        .all()
        if result_ids
        else []
    )
    configs = (
        db.query(AgentMetricConfig).filter(AgentMetricConfig.agent_id.in_(agent_ids)).all()
        if agent_ids
        else []
    )
    cfg_by_id = {cfg.id: cfg for cfg in configs}
    agents_by_id = {
        agent.agent_id: agent
        for agent in db.query(Agent).filter(Agent.agent_id.in_(agent_ids)).all()
    } if agent_ids else {}

    metrics_by_result = defaultdict(list)
    samples_by_result = defaultdict(list)
    for row in metric_rows:
        metrics_by_result[row.result_id].append(row)
    for row in sample_rows:
        samples_by_result[row.result_id].append(row)

    agents = []
    processed = {}
    for result in results:
        agent = agents_by_id.get(result.agent_id)
        if agent is None:
            continue
        payload = _payload_from_prefetched(
            result,
            batch,
            agent,
            metrics_by_result[result.id],
            samples_by_result[result.id],
            cfg_by_id,
            include_raw_text=False,
        )
        agents.append(payload)
        processed[result.agent_id] = {
            "category": payload["category"],
            "agent_score": payload["agent_score"],
        }

    if not agents:
        return None

    overall = calculate_overall_scores(processed)
    overall_dims = _overall_dimension_scores(agents)
    overall_rating = calculate_rating(overall["overall"], overall_dims)
    agents.sort(key=lambda item: item.get("agent_score", 0), reverse=True)

    return {
        "batch_id": batch.id,
        "run_id": batch.run_id,
        "category": category,
        "category_display": CATEGORY_DISPLAY.get(category, category) if category else "全部类别",
        "models": [batch.model],
        "model": batch.model,
        "model_display": batch.model_display,
        "test_date": str(batch.test_date),
        "agent_count": len(agents),
        "overall": {
            "score": overall["overall"],
            "rating": overall_rating,
            "category_means": overall.get("category_means", {}),
            "dimension_scores": overall_dims,
        },
        "rating_counts": _rating_counts(agents),
        "agents": agents,
    }


def get_agent_detail_db(db: Session, run_id: str, agent_id: str) -> Optional[Dict[str, Any]]:
    batch = db.query(Batch).filter_by(run_id=run_id).one_or_none()
    if batch is None:
        return None
    result = db.query(AgentResult).filter_by(batch_id=batch.id, agent_id=agent_id).one_or_none()
    agent = db.get(Agent, agent_id)
    if result is None or agent is None:
        return None
    payload = _result_payload(db, result, batch, agent)
    payload.update(
        {
            "batch_id": batch.id,
            "run_id": batch.run_id,
            "model_display": batch.model_display,
            "test_date": str(batch.test_date),
        }
    )
    return payload


def list_batches_db(
    db: Session,
    category: Optional[str] = None,
    model: Optional[str] = None,
    rating: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    keyword: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """批次列表（批次索引）。

    一次性预取所有批次的 agent_results 与最近上传时间，避免逐批次 N+1。
    """
    query = db.query(Batch)
    if model:
        query = query.filter(Batch.model == model)
    if start_date:
        query = query.filter(Batch.test_date >= start_date)
    if end_date:
        query = query.filter(Batch.test_date <= end_date)
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(Batch.run_id.like(like), Batch.description.like(like)))

    batches = query.all()
    if not batches:
        return []

    batch_ids = [batch.id for batch in batches]

    # 一次查完所有批次的结果，按 batch_id 分组
    results_query = db.query(AgentResult).filter(AgentResult.batch_id.in_(batch_ids))
    if category:
        results_query = results_query.filter(AgentResult.category == category)
    results_by_batch: Dict[int, List[AgentResult]] = defaultdict(list)
    for row in results_query.all():
        results_by_batch[row.batch_id].append(row)

    # 一次查完最近上传时间
    last_upload_rows = (
        db.query(UploadEvent.batch_id, func.max(UploadEvent.uploaded_at))
        .filter(UploadEvent.batch_id.in_(batch_ids))
        .group_by(UploadEvent.batch_id)
        .all()
    )
    last_upload_by_batch = {batch_id: uploaded_at for batch_id, uploaded_at in last_upload_rows}

    entries = []
    for batch in batches:
        results = results_by_batch.get(batch.id, [])
        if not results:
            continue

        processed = {
            row.agent_id: {
                "category": row.category,
                "agent_score": float(row.agent_score) if row.agent_score is not None else 0.0,
            }
            for row in results
        }
        overall = calculate_overall_scores(processed)
        dimension_values: Dict[str, List[float]] = defaultdict(list)
        for row in results:
            for dim, score in (row.dimension_scores_json or {}).items():
                dimension_values[dim].append(float(score))
        overall_dims = {
            dim: round(sum(items) / len(items), 1)
            for dim, items in dimension_values.items()
            if items
        }
        batch_rating = calculate_rating(overall["overall"], overall_dims)
        if rating and batch_rating != rating:
            continue

        last_uploaded_at = last_upload_by_batch.get(batch.id)
        entries.append(
            {
                "run_id": batch.run_id,
                "model": batch.model,
                "model_display": batch.model_display,
                "test_date": str(batch.test_date),
                "agent_count": len(results),
                "total_samples": sum(int(row.total_samples or 0) for row in results),
                "valid_samples": sum(int(row.valid_samples or 0) for row in results),
                "last_uploaded_at": (
                    last_uploaded_at.strftime("%Y-%m-%d %H:%M:%S") if last_uploaded_at else None
                ),
                "overall_score": overall["overall"],
                "rating": batch_rating,
                "category_means": overall.get("category_means", {}),
            }
        )

    entries.sort(
        key=lambda entry: (
            entry["last_uploaded_at"] or "",
            entry["test_date"] or "",
            entry["run_id"],
        ),
        reverse=True,
    )
    return entries


def get_scoring_config_db(db: Session) -> Optional[Dict[str, Any]]:
    """返回当前最新的评分配置（分类权重 + 评级规则）。"""
    row = db.query(ScoringConfig).order_by(ScoringConfig.version.desc()).first()
    if row is None:
        return None
    return {
        "version": row.version,
        "category_weights": row.category_weights_json or {},
        "rating_rules": row.rating_rules_json or {},
        "created_at": (
            row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else None
        ),
    }


def list_upload_events_db(
    db: Session,
    run_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    """历史上传记录（upload_events）。

    只返回成功写入的上传动作；run_id/agent_id 可选。
    """
    query = (
        db.query(UploadEvent, Batch, Agent)
        .join(Batch, UploadEvent.batch_id == Batch.id)
        .outerjoin(Agent, UploadEvent.agent_id == Agent.agent_id)
    )
    count_query = (
        db.query(func.count(UploadEvent.id))
        .select_from(UploadEvent)
        .join(Batch, UploadEvent.batch_id == Batch.id)
    )

    if run_id:
        query = query.filter(Batch.run_id == run_id)
        count_query = count_query.filter(Batch.run_id == run_id)
    if agent_id:
        query = query.filter(UploadEvent.agent_id == agent_id)
        count_query = count_query.filter(UploadEvent.agent_id == agent_id)

    total = count_query.scalar() or 0
    rows = (
        query.order_by(UploadEvent.uploaded_at.desc(), UploadEvent.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    items = []
    for event, batch, agent in rows:
        items.append(
            {
                "upload_id": event.id,
                "run_id": batch.run_id,
                "model": batch.model,
                "model_display": batch.model_display,
                "agent_id": event.agent_id,
                "agent_name": agent.name if agent else event.agent_id,
                "file_name": event.file_name,
                "uploaded_at": (
                    event.uploaded_at.strftime("%Y-%m-%d %H:%M:%S")
                    if event.uploaded_at
                    else None
                ),
                "uploaded_by": event.uploaded_by,
                "payload_hash": event.payload_hash,
                "total_samples": event.total_samples,
                "valid_samples": event.valid_samples,
                "is_deleted": event.deleted_at is not None,
                "deleted_at": (
                    event.deleted_at.strftime("%Y-%m-%d %H:%M:%S")
                    if event.deleted_at
                    else None
                ),
                "result_id": event.result_id,
                "result_status": "deleted" if event.deleted_at is not None else "success",
            }
        )

    return {"items": items, "total": int(total), "limit": limit, "offset": offset}


def list_agents_db(db: Session, category: Optional[str] = None) -> List[Dict[str, Any]]:
    query = db.query(Agent)
    if category:
        query = query.filter_by(category=category)
    agents = query.order_by(Agent.agent_id).all()
    if not agents:
        return []

    agent_ids = [agent.agent_id for agent in agents]

    # 一次查完所有配置版本，再按 agent 选 current / 最高版本
    versions = (
        db.query(AgentConfigVersion)
        .filter(AgentConfigVersion.agent_id.in_(agent_ids))
        .order_by(AgentConfigVersion.agent_id, AgentConfigVersion.config_version.desc())
        .all()
    )
    version_by_agent: Dict[str, AgentConfigVersion] = {}
    for version in versions:
        current = version_by_agent.get(version.agent_id)
        if current is None:
            version_by_agent[version.agent_id] = version
        elif version.is_current and not current.is_current:
            version_by_agent[version.agent_id] = version
        elif (
            bool(version.is_current) == bool(current.is_current)
            and version.config_version > current.config_version
        ):
            version_by_agent[version.agent_id] = version

    # 一次查完所有指标配置，按 (agent_id, config_version) 分组
    metric_rows = (
        db.query(AgentMetricConfig)
        .filter(AgentMetricConfig.agent_id.in_(agent_ids))
        .order_by(
            AgentMetricConfig.agent_id,
            AgentMetricConfig.config_version,
            AgentMetricConfig.sort_order,
        )
        .all()
    )
    metrics_by_version: Dict[tuple, List[AgentMetricConfig]] = defaultdict(list)
    for row in metric_rows:
        metrics_by_version[(row.agent_id, row.config_version)].append(row)

    output = []
    for agent in agents:
        version = version_by_agent.get(agent.agent_id)
        metric_configs = []
        dimensions = []
        if version is not None:
            rows = metrics_by_version.get((agent.agent_id, version.config_version), [])
            for row in rows:
                if row.dimension not in dimensions:
                    dimensions.append(row.dimension)
                metric_configs.append(
                    {
                        "key": row.metric_key,
                        "name_cn": row.name_cn,
                        "dimension": row.dimension,
                        "type": row.metric_type,
                        "thresholds": row.thresholds_json or {},
                        "required_fields": row.required_fields_json or [],
                        "sub_weight": float(row.sub_weight) if row.sub_weight is not None else 100,
                        "is_guardrail": bool(row.is_guardrail),
                        "regression_threshold": float(row.regression_threshold)
                        if row.regression_threshold is not None
                        else None,
                        "source": row.source,
                        "enabled": bool(row.enabled),
                        "sort_order": row.sort_order,
                    }
                )
        output.append(
            {
                "agent_id": agent.agent_id,
                "name": agent.name,
                "category": agent.category,
                "category_display": CATEGORY_DISPLAY.get(agent.category, agent.category),
                "description": agent.description,
                "status": agent.status,
                "agent_config_version": version.config_version if version else None,
                "dimensions": dimensions,
                "metric_configs": metric_configs,
            }
        )
    return output


def _guardrail_triggered(
    cfg_a: Dict[str, AgentMetricConfig],
    rows_a: Dict[str, MetricResult],
    rows_b: Dict[str, MetricResult],
) -> bool:
    """判断版本对比是否触发门禁（使用预取好的配置与指标，避免 N+1）。"""
    for key, cfg in cfg_a.items():
        if not cfg.is_guardrail or key not in rows_a or key not in rows_b:
            continue
        row_a, row_b = rows_a[key], rows_b[key]
        if cfg.metric_type == "f1":
            value_a = (row_a.detail_json or {}).get("f1_score")
            value_b = (row_b.detail_json or {}).get("f1_score")
        else:
            value_a = row_a.raw_value_json
            value_b = row_b.raw_value_json
        if value_a is None or value_b is None:
            continue
        threshold = float(cfg.regression_threshold or 0)
        if cfg.metric_type == "score_based":
            threshold *= 100
        if float(value_b) < float(value_a) - threshold:
            return True
    return False


def compare_runs_db(
    db: Session,
    run_a: str,
    run_b: str,
    category: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    report_a = build_batch_report_db(db, run_a, category)
    report_b = build_batch_report_db(db, run_b, category)
    if report_a is None or report_b is None:
        return None

    a_map = {item["agent_id"]: item for item in report_a["agents"]}
    b_map = {item["agent_id"]: item for item in report_b["agents"]}
    common_ids = sorted(set(a_map) & set(b_map))

    # 预取两个批次的 result / metric / 配置，避免逐智能体查询
    batch_a_id = report_a["batch_id"]
    batch_b_id = report_b["batch_id"]
    result_rows = (
        db.query(AgentResult)
        .filter(AgentResult.batch_id.in_([batch_a_id, batch_b_id]))
        .all()
    )
    result_map = {(row.batch_id, row.agent_id): row for row in result_rows}

    result_ids = [row.id for row in result_rows]
    metric_rows = (
        db.query(MetricResult).filter(MetricResult.result_id.in_(result_ids)).all()
        if result_ids
        else []
    )
    metrics_by_result: Dict[int, Dict[str, MetricResult]] = defaultdict(dict)
    for row in metric_rows:
        metrics_by_result[row.result_id][row.metric_key] = row

    agent_ids = {row.agent_id for row in result_rows}
    config_rows = (
        db.query(AgentMetricConfig).filter(AgentMetricConfig.agent_id.in_(agent_ids)).all()
        if agent_ids
        else []
    )
    configs_by_version: Dict[tuple, Dict[str, AgentMetricConfig]] = defaultdict(dict)
    for cfg in config_rows:
        configs_by_version[(cfg.agent_id, cfg.config_version)][cfg.metric_key] = cfg

    comparisons = []
    guardrail = False
    for agent_id in common_ids:
        a = a_map[agent_id]
        b = b_map[agent_id]
        cmp = compare_metric(a["agent_score"], b["agent_score"], "accuracy_rate")
        if cmp["direction"] == "up" and cmp["significant"]:
            conclusion = "提升"
        elif cmp["direction"] == "down" and cmp["significant"]:
            conclusion = "退化"
        else:
            conclusion = "持平"
        comparisons.append(
            {
                "agent_id": agent_id,
                "name": a["name"],
                "category": a["category"],
                "category_display": a["category_display"],
                "score_a": a["agent_score"],
                "score_b": b["agent_score"],
                "delta": cmp["delta"],
                "direction": cmp["direction"],
                "significant": cmp["significant"],
                "conclusion": conclusion,
            }
        )

        result_a = result_map.get((batch_a_id, agent_id))
        result_b = result_map.get((batch_b_id, agent_id))
        if result_a is None or result_b is None:
            continue
        cfg_a = configs_by_version.get(
            (result_a.agent_id, result_a.agent_config_version), {}
        )
        if _guardrail_triggered(
            cfg_a,
            metrics_by_result.get(result_a.id, {}),
            metrics_by_result.get(result_b.id, {}),
        ):
            guardrail = True

    decision = version_decision(comparisons, guardrail)
    overall_delta = round(report_b["overall"]["score"] - report_a["overall"]["score"], 1)
    comparisons.sort(key=lambda item: item["delta"], reverse=True)

    return {
        "run_a": {
            "run_id": report_a["run_id"],
            "overall_score": report_a["overall"]["score"],
            "rating": report_a["overall"]["rating"],
        },
        "run_b": {
            "run_id": report_b["run_id"],
            "overall_score": report_b["overall"]["score"],
            "rating": report_b["overall"]["rating"],
        },
        "overall_delta": overall_delta,
        "decision": decision,
        "guardrail_triggered": guardrail,
        "agents": comparisons,
    }


def trend_agent_db(db: Session, agent_id: str) -> Optional[Dict[str, Any]]:
    agent = db.get(Agent, agent_id)
    if agent is None:
        return None
    rows = (
        db.query(AgentResult, Batch)
        .join(Batch, AgentResult.batch_id == Batch.id)
        .filter(AgentResult.agent_id == agent_id)
        .order_by(Batch.test_date, Batch.run_id)
        .all()
    )
    points = []
    previous = None
    for result, batch in rows:
        score = float(result.agent_score) if result.agent_score is not None else 0.0
        points.append(
            {
                "run_id": batch.run_id,
                "model": batch.model,
                "model_display": batch.model_display,
                "test_date": str(batch.test_date),
                "score": score,
                "rating": result.rating or "D",
                "delta": None if previous is None else round(score - previous, 1),
            }
        )
        previous = score
    return {"agent_id": agent.agent_id, "name": agent.name, "points": points}
