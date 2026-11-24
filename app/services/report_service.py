"""只读报告服务（最小链路）。

从 ``outputs/results/{run_id}/*.json`` 读取各团队上传的报告 JSON，
复用 ``core.reporter.summary_reporter`` 的算分能力，输出前端可直接消费的 JSON。

当前只服务研判型（category=detect，指标类型 f1）智能体。
不修改评分逻辑；后续接入 MySQL 时保持本模块返回结构不变。
"""
import glob
import json
import os
import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.reporter.summary_reporter import (
    process_agent,
    calculate_overall_scores,
)
from core.scoring_engine import calculate_rating
from core.validator import ManifestRegistry

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RESULTS_DIR = os.path.join(BASE_DIR, "outputs", "results")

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

DETECT_CATEGORY = "detect"


def model_display(model: str) -> str:
    """把 model 标识转为展示文本。"""
    return MODEL_DISPLAY.get(model, model or "未知")


def _load_results(run_id: str, results_dir: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """读取某批次的报告 JSON，返回 {agent_id: data}。"""
    base = results_dir or RESULTS_DIR
    run_dir = os.path.join(base, run_id)
    if not os.path.isdir(run_dir):
        return {}

    results: Dict[str, Dict[str, Any]] = {}
    for json_path in glob.glob(os.path.join(run_dir, "*.json")):
        agent_id = os.path.basename(json_path)[:-5]
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                results[agent_id] = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
    return results


def _flatten_dimension_scores(raw: Dict[str, Any]) -> Dict[str, float]:
    """把 process_agent 返回的 {dim: [scores]} 转为 {dim: mean}。"""
    result: Dict[str, float] = {}
    for dim, scores in (raw or {}).items():
        if isinstance(scores, list) and scores:
            result[dim] = round(sum(scores) / len(scores), 2)
        elif isinstance(scores, (int, float)):
            result[dim] = round(float(scores), 2)
    return result


def _infer_test_date(run_id: str, raw_results: Dict[str, Any]) -> str:
    """从 run_id 的 YYYYMMDD 推断测试日期，失败则回退到上传时间。"""
    match = re.search(r"(20\d{6})", run_id)
    if match:
        value = match.group(1)
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}"
    for data in raw_results.values():
        uploaded_at = data.get("_uploaded_at", "")
        if uploaded_at:
            return uploaded_at[:10]
    return datetime.now().strftime("%Y-%m-%d")


def _collect_models(raw_results: Dict[str, Any]) -> List[str]:
    models: List[str] = []
    for data in raw_results.values():
        model = data.get("model", "")
        if model and model not in models:
            models.append(model)
    return models


def _agent_payload(agent_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
    """把 process_agent 的结果整理成前端需要的结构。"""
    dimension_scores = _flatten_dimension_scores(result.get("dimension_scores", {}))
    metric_details = result.get("metric_details", {})
    f1_detail = metric_details.get("accuracy", {}).get("f1_score", {})
    failed_samples = result.get("failed_samples", []) or []
    invalid_samples = result.get("invalid_samples", []) or []

    return {
        "agent_id": agent_id,
        "name": result.get("name", agent_id),
        "category": result.get("category", ""),
        "category_display": CATEGORY_DISPLAY.get(
            result.get("category", ""), result.get("category", "")
        ),
        "model": result.get("model", ""),
        "total_samples": result.get("total_samples", 0),
        "valid_samples": result.get("valid_samples", 0),
        "dimension_scores": dimension_scores,
        "agent_score": result.get("agent_score", 0.0),
        "rating": result.get("rating", "D"),
        "f1": f1_detail.get("detail", {}),
        "metric_details": metric_details,
        "performance": result.get("performance_raw", {}),
        "failed_samples": failed_samples,
        "invalid_samples": invalid_samples,
        "failed_count": len(failed_samples),
        "invalid_count": len(invalid_samples),
    }


def _overall_dimension_scores(agents: List[Dict[str, Any]]) -> Dict[str, float]:
    """各维度整体分：同类内各智能体维度分取均值。"""
    values: Dict[str, List[float]] = defaultdict(list)
    for agent in agents:
        for dim, score in agent.get("dimension_scores", {}).items():
            values[dim].append(score)
    return {
        dim: round(sum(items) / len(items), 1)
        for dim, items in values.items()
        if items
    }


def _rating_counts(agents: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
    for agent in agents:
        rating = agent.get("rating", "D")
        counts[rating] = counts.get(rating, 0) + 1
    return counts


def build_batch_report(
    run_id: str,
    category: str = DETECT_CATEGORY,
    results_dir: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """构建批次报告。

    返回 ``None`` 表示批次不存在，或该批次没有指定分类的智能体数据。
    """
    raw_results = _load_results(run_id, results_dir)
    if not raw_results:
        return None

    registry = ManifestRegistry.get_instance()
    processed: Dict[str, Dict[str, Any]] = {}
    agents: List[Dict[str, Any]] = []

    for agent_id, data in raw_results.items():
        manifest = registry.get_manifest(agent_id)
        if manifest is None:
            continue
        if category and manifest.category != category:
            continue

        result = process_agent(agent_id, data, registry)
        processed[agent_id] = result
        agents.append(_agent_payload(agent_id, result))

    if not agents:
        return None

    overall = calculate_overall_scores(processed)
    overall_dims = _overall_dimension_scores(agents)
    overall_rating = calculate_rating(overall["overall"], overall_dims)

    agents.sort(key=lambda item: item.get("agent_score", 0), reverse=True)

    models = _collect_models({aid: raw_results[aid] for aid in processed})
    return {
        "run_id": run_id,
        "category": category,
        "category_display": CATEGORY_DISPLAY.get(category, category),
        "models": models,
        "model": models[0] if models else "",
        "model_display": "、".join(model_display(m) for m in models) if models else "未知",
        "test_date": _infer_test_date(run_id, raw_results),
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


def list_batches(
    category: str = DETECT_CATEGORY,
    results_dir: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """列出所有包含指定分类智能体数据的批次。"""
    base = results_dir or RESULTS_DIR
    if not os.path.isdir(base):
        return []

    entries: List[Dict[str, Any]] = []
    for name in os.listdir(base):
        run_dir = os.path.join(base, name)
        if not os.path.isdir(run_dir):
            continue
        report = build_batch_report(name, category, base)
        if report is None:
            continue
        entries.append(
            {
                "run_id": report["run_id"],
                "model": report["model"],
                "model_display": report["model_display"],
                "test_date": report["test_date"],
                "agent_count": report["agent_count"],
                "overall_score": report["overall"]["score"],
                "rating": report["overall"]["rating"],
                "category_means": report["overall"]["category_means"],
            }
        )

    entries.sort(key=lambda item: (item["test_date"], item["run_id"]), reverse=True)
    return entries


def list_agents(category: str = DETECT_CATEGORY) -> List[Dict[str, Any]]:
    """列出智能体及其指标配置。"""
    registry = ManifestRegistry.get_instance()
    agents: List[Dict[str, Any]] = []

    for agent_id in registry.list_agents():
        manifest = registry.get_manifest(agent_id)
        if manifest is None:
            continue
        if category and manifest.category != category:
            continue
        agents.append(
            {
                "agent_id": agent_id,
                "name": manifest.name,
                "category": manifest.category,
                "category_display": CATEGORY_DISPLAY.get(manifest.category, manifest.category),
                "metrics": manifest.metrics,
            }
        )

    agents.sort(key=lambda item: item["agent_id"])
    return agents
