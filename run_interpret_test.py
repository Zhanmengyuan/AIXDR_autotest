"""
告警/事件解读自动化测试执行器（自动化 7 指标重构版）

执行流程:
  ① 触发解读: POST /maxs/szr/interpret/task/start 发起任务(rerun=true)
              → 轮询 GET /maxs/szr/interpret/task/{taskId} 直到 COMPLETED/FAILED
  ② 报告API采集: GET /maxs/szr/interpret/report → 采集结构化JSON报告 + 记录报告接口耗时(report_fetch_time)
  ③ 解析报告: ReportParser → ParsedReport
  ④ 原始数据采集: 告警详情 / 事件详情+关联告警+父告警详情
  ⑤ LLM-judge: 可读性 / 实体忠实度 / 研判结论(N2)
  ⑥ 指标计算(自动化7指标):
       conclusion_accuracy / entity_faithfulness
       format_compliance / chapter_completeness / readability
       core_conclusion_stability(可选 --stability-rounds) / report_fetch_time
     人工走查指标(evidence_logic_accuracy / disposal_recommendation)不在本脚本范围
  ⑦ 生成上传JSON: 按YAML声明组装 → POST /api/v1/results

用法:
  python run_interpret_test.py --module alarm --model 190 --run-id v190_20261221
  python run_interpret_test.py --module event --model 190 --stability-rounds 10
"""
import argparse
import json
import math
import os
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.config_loader import ConfigLoader
from core.api_clients.alarm_client import AlarmAPIClient
from core.api_clients.event_client import EventAPIClient
from core.api_clients.report_client import ReportClient
from core.api_clients.interpret_client import InterpretClient
from core.extractors.report_parser import ReportParser
from core.llm_client import LLMClient
from core.interpret_prompt_utils import build_conclusion_user_prompt
from core.calculators.interpret import (
    ConclusionAccuracyCalculator,
    EntityFaithfulnessCalculator,
    FormatComplianceCalculator,
    ChapterCompletenessCalculator,
    ReadabilityCalculator,
)

SUPPORTED_METRICS = [
    "conclusion_accuracy",
    "entity_faithfulness",
    "format_compliance",
    "chapter_completeness",
    "readability",
]

MODULE_CONFIG = {
    "alarm": {"biz_type": 1, "agent_id": "ai_interpret_alarm", "name": "安全告警解读"},
    "event": {"biz_type": 2, "agent_id": "ai_interpret_event", "name": "安全事件解读"},
}

PROMPT_DIR = os.path.join(os.path.dirname(__file__), "skills", "judge_prompts")


def percentile(values, p: float = 95.0) -> float:
    """最近秩法计算分位数（如 p=95 的 P95），空列表返回 0.0"""
    if not values:
        return 0.0
    s = sorted(values)
    if len(s) == 1:
        return float(s[0])
    k = int(math.ceil(p / 100.0 * len(s))) - 1
    k = max(0, min(k, len(s) - 1))
    return float(s[k])


class InterpretTestExecutor:
    """告警/事件解读自动化测试执行器（自动化 7 指标）"""

    def __init__(self, module: str, config: ConfigLoader = None,
                 poll: float = 2.0, task_timeout: float = 900.0):
        self.module = module
        self.config = config or ConfigLoader()
        self.module_cfg = MODULE_CONFIG[module]
        self.biz_type = self.module_cfg["biz_type"]
        self.agent_id = self.module_cfg["agent_id"]
        self._poll = poll
        self._task_timeout = task_timeout

        self._alarm_client = AlarmAPIClient(self.config)
        self._event_client = EventAPIClient(self.config)
        self._report_client = ReportClient(self.config)
        self._interpret_client = InterpretClient(self.config)
        self._llm_client = LLMClient(self.config)
        self._parser = ReportParser()

        # 5 个自动化计算器（另2个: 稳定性/报告耗时 在 runner 内计算）
        self._calculators = [
            ("conclusion_accuracy", ConclusionAccuracyCalculator()),
            ("entity_faithfulness", EntityFaithfulnessCalculator()),
            ("format_compliance", FormatComplianceCalculator()),
            ("chapter_completeness", ChapterCompletenessCalculator()),
            ("readability", ReadabilityCalculator()),
        ]

        self._prompts = self._load_prompts()
        self.results: List[dict] = []

    def _load_prompts(self) -> Dict[str, str]:
        prompts = {}
        for name in ("conclusion_judge", "entity_faithfulness", "readability_judge"):
            path = os.path.join(PROMPT_DIR, f"{name}.md")
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    prompts[name] = f.read()
        return prompts

    # ──────────────────────────────────────────────
    # 主流程
    # ──────────────────────────────────────────────
    def run(self, biz_ids: List[str], n1_annotations: dict = None, stability_rounds: int = 1) -> Dict[str, Any]:
        n1_annotations = n1_annotations or {}
        print(f"\n{'='*60}")
        print(f"  {self.module_cfg['name']} 自动化测试（7指标）")
        print(f"  样本数: {len(biz_ids)} | 稳定性重复: {stability_rounds}")
        print(f"{'='*60}\n")

        samples: List[dict] = []
        for i, biz_id in enumerate(biz_ids, 1):
            print(f"[{i}/{len(biz_ids)}] 测试 {self.module} ID: {biz_id}")
            try:
                sample = self._collect_sample(biz_id, n1_annotations.get(biz_id, {}), stability_rounds)
            except Exception as e:
                sample = {"biz_id": biz_id, "success": False, "error": str(e),
                          "metrics": {}, "judge_results": {}, "n1_label": None, "outcomes": []}
            samples.append(sample)
            if sample.get("success"):
                print(f"  ✓ 结论: {sample.get('ai_outcome', 'N/A')} | 报告耗时: {sample.get('report_fetch_time', 0):.2f}s\n")
            else:
                print(f"  ✗ 失败: {sample.get('error')}\n")

        # ① N2 judge vs N1 校准
        calibration = self._calibrate(samples)

        # ② 指标计算
        for sample in samples:
            if not sample.get("success"):
                continue
            self._compute_metrics(sample, calibration)
            # 稳定性
            if stability_rounds > 1 and len(sample.get("outcomes", [])) >= stability_rounds:
                outs = sample["outcomes"]
                sample["stability"] = 1.0 if len(set(outs)) == 1 else 0.0
            else:
                sample["stability"] = None
            self.results.append(sample)

        summary = self._summarize(samples, calibration)
        return summary

    # ──────────────────────────────────────────────
    # 单样本采集
    # ──────────────────────────────────────────────
    def _collect_sample(self, biz_id: str, n1_annotation: dict, stability_rounds: int = 1) -> dict:
        sample = {
            "biz_id": biz_id,
            "success": False,
            "error": "",
            "ai_outcome": "",
            "ai_outcome_status": "",
            "report_fetch_time": 0.0,
            "judge_results": {},
            "n1_label": n1_annotation.get("label") or n1_annotation.get("n1_label") or "",
            "outcomes": [],
            "metrics": {},
        }

        # ① 触发解读任务并等待完成（接口: /interpret/task/start + /interpret/task/{taskId}）
        task = self._interpret_client.run_task(
            self.biz_type, biz_id, poll=self._poll, timeout=self._task_timeout)
        if "error" in task:
            sample["error"] = f"触发解读失败: {task['error']}"
            return sample
        if task.get("state") == "FAILED":
            sample["error"] = f"解读任务失败: {task.get('errorCode', '')} {task.get('errorMessage', '')}".strip()
            return sample
        task_id = str(task.get("taskId", ""))
        report_id = task.get("reportId")
        sample["task_id"] = task_id
        sample["report_id"] = str(report_id) if report_id is not None else ""

        # ② 获取报告 + 计时（report_fetch_time 只计 GET report 耗时）
        report_json, fetch_time = self._get_report_timed(biz_id, report_id)
        if "error" in report_json:
            sample["error"] = f"获取报告失败: {report_json['error']}"
            return sample
        if task_id and str(report_json.get("taskId", "")) != task_id:
            sample["error"] = (
                f"报告与任务不匹配: report.taskId={report_json.get('taskId')} vs taskId={task_id}"
            )
            return sample
        sample["report_fetch_time"] = fetch_time

        # ③ 解析
        parsed = self._parser.parse(report_json)
        sample["parsed"] = parsed
        sample["ai_outcome"] = parsed.ai_attack_outcome
        sample["ai_outcome_status"] = parsed.ai_outcome_status
        sample["outcomes"] = [parsed.ai_attack_outcome]

        # ④ 原始数据
        api_data = self._get_raw_data(biz_id)
        sample["api_data"] = api_data

        # ⑤ LLM-judge
        sample["judge_results"] = self._run_judges(parsed, api_data)

        # ⑥ 稳定性：补充 N-1 次（每轮重新发起任务 rerun=true）
        if stability_rounds > 1:
            for _ in range(stability_rounds - 1):
                t = self._interpret_client.run_task(
                    self.biz_type, biz_id, poll=self._poll, timeout=self._task_timeout)
                if "error" in t or t.get("state") != "COMPLETED":
                    break
                rj, _ = self._get_report_timed(biz_id, t.get("reportId"))
                if "error" in rj:
                    break
                sample["outcomes"].append(self._parser.parse(rj).ai_attack_outcome)

        sample["success"] = True
        return sample

    # ──────────────────────────────────────────────
    # 指标计算（自动化 7 指标）
    # ──────────────────────────────────────────────
    def _compute_metrics(self, sample: dict, calibration: dict) -> None:
        parsed = sample["parsed"]
        api_data = sample.get("api_data", {}) or {}
        judges = sample.get("judge_results", {}) or {}
        metrics = {}

        # 轨道B预期结论选择
        expected_label, expected_source = "", ""
        if parsed.ai_outcome_status == "WORKFLOW":
            n2 = (judges.get("conclusion") or {}).get("conclusion", "")
            n1 = sample.get("n1_label", "")
            if calibration.get("enabled") and n2:
                expected_label, expected_source = n2, "N2"
            elif n1:
                expected_label, expected_source = n1, "N1"
            elif n2:
                expected_label, expected_source = n2, "N2"

        # 计算器
        for metric_key, calc in self._calculators:
            ai_data = {"parsed": parsed}
            if metric_key == "conclusion_accuracy":
                ai_data["expected_label"] = expected_label
                ai_data["expected_source"] = expected_source
            elif metric_key == "entity_faithfulness":
                ai_data["llm_judge_result"] = judges.get("entity_faithfulness")
            elif metric_key == "readability":
                ai_data["llm_judge_result"] = judges.get("readability")
            try:
                metrics[metric_key] = calc.calculate(ai_data, api_data).to_dict()
            except Exception as e:
                metrics[metric_key] = {
                    "metric_name": metric_key, "accuracy": None,
                    "error": str(e), "is_passed": False,
                }

        # 性能：report_fetch_time
        metrics["report_fetch_time"] = {"value": round(sample.get("report_fetch_time", 0.0), 3)}

        sample["metrics"] = metrics

    # ──────────────────────────────────────────────
    # 原始数据采集
    # ──────────────────────────────────────────────
    def _get_raw_data(self, biz_id: str) -> dict:
        if self.module == "alarm":
            detail = self._alarm_client.get_alarm_detail_by_id(biz_id)
            return {} if "error" in detail else detail

        # 事件：事件详情 + 事件抽取(relateAlarmList) + 父告警详情
        data: Dict[str, Any] = {}
        detail = self._event_client.get_event_detail_by_id(biz_id)
        if "error" not in detail:
            data["event_detail"] = detail

        extract = self._event_client.get_event_extract(biz_id)
        if "error" not in extract:
            event_info = extract.get("event_info") or {}
            data["event_info"] = event_info
            data["asset_info"] = extract.get("asset_info", [])
            data["intelligence_info"] = extract.get("intelligence_info", {})
            related = event_info.get("relateAlarmList") or []
            data["relateAlarmList"] = related
            data["parent_alarm_details"] = self._get_parent_alarm_details(related)
        return data

    def _get_parent_alarm_details(self, related: list) -> list:
        """对 relateAlarmList 逐条取父告警详情（最多10条，作为忠实度比对基准）"""
        details = []
        for rel in (related or [])[:10]:
            aid = rel.get("SNOW_ID") if isinstance(rel, dict) else None
            if not aid:
                continue
            d = self._alarm_client.get_alarm_detail_by_id(str(aid))
            details.append({"SNOW_ID": str(aid), "detail": {} if "error" in d else d})
        return details

    # ──────────────────────────────────────────────
    # 报告获取（计时）
    # ──────────────────────────────────────────────
    def _get_report_timed(self, biz_id: str, report_id=None) -> tuple:
        t1 = time.time()
        report = self._report_client.get_report(self.biz_type, biz_id, report_id)
        dt = time.time() - t1
        return report, dt

    # ──────────────────────────────────────────────
    # LLM-judge
    # ──────────────────────────────────────────────
    def _run_judges(self, parsed, api_data: dict) -> dict:
        results = {}
        if parsed.behavior_explanation:
            results["readability"] = self._judge_readability(parsed)
        results["entity_faithfulness"] = self._judge_entity_faithfulness(parsed, api_data)
        if parsed.ai_outcome_status == "WORKFLOW":
            results["conclusion"] = self._judge_conclusion(parsed, api_data)
        return results

    def _call_llm_json(self, prompt_name: str, user_prompt: str) -> dict:
        system_prompt = self._prompts.get(prompt_name, "")
        if not system_prompt:
            print(f"  [judge] 缺少prompt: {prompt_name}")
            return {}
        response = self._llm_client.call_llm(system_prompt, user_prompt)
        if not response:
            return {}
        return self._parse_json_response(response)

    @staticmethod
    def _parse_json_response(response: str) -> dict:
        json_str = response.strip()
        if "```json" in json_str:
            json_str = json_str.split("```json", 1)[1].split("```", 1)[0]
        elif "```" in json_str:
            json_str = json_str.split("```", 1)[1].split("```", 1)[0]
        try:
            return json.loads(json_str.strip())
        except Exception:
            # 兜底：截取首个 { 到最后一个 }
            start = json_str.find("{")
            end = json_str.rfind("}")
            if start != -1 and end != -1 and end > start:
                try:
                    return json.loads(json_str[start:end + 1])
                except Exception:
                    pass
        return {}

    def _judge_readability(self, parsed) -> dict:
        user_prompt = f"告警/事件名称: {parsed.alert_name}\n\n攻击行为解释:\n{parsed.behavior_explanation}"
        return self._call_llm_json("readability_judge", user_prompt)

    def _judge_entity_faithfulness(self, parsed, api_data: dict) -> dict:
        if parsed.biz_type == 1:
            entities_str = json.dumps(parsed.entities, ensure_ascii=False, indent=2)
        else:
            entities_str = json.dumps(
                {"entities": parsed.entities_list, "payloadRecords": parsed.payload_records},
                ensure_ascii=False, indent=2,
            )
        raw_str = json.dumps(api_data, ensure_ascii=False)[:8000]
        user_prompt = f"原始数据:\n{raw_str}\n\n报告攻击实体:\n{entities_str}"
        return self._call_llm_json("entity_faithfulness", user_prompt)

    def _judge_conclusion(self, parsed, api_data: dict) -> dict:
        user_prompt = build_conclusion_user_prompt(
            parsed.alert_name or "",
            parsed.judgement_category or "",
            api_data,
        )
        return self._call_llm_json("conclusion_judge", user_prompt)

    # ──────────────────────────────────────────────
    # N2 vs N1 校准
    # ──────────────────────────────────────────────
    def _calibrate(self, samples: List[dict]) -> dict:
        pairs = []
        for s in samples:
            if not s.get("success"):
                continue
            parsed = s.get("parsed")
            if not parsed or parsed.ai_outcome_status != "WORKFLOW":
                continue
            n1 = s.get("n1_label") or ""
            n2 = (s.get("judge_results") or {}).get("conclusion", {}).get("conclusion", "")
            if n1 and n2:
                pairs.append((self._norm_conclusion(n1), self._norm_conclusion(n2)))

        if not pairs:
            # 没有 N1 校准数据：judge 直接用（若存在）
            return {"enabled": True, "agreement": None, "sample_count": 0, "reason": "无N1校准样本，直接采用N2"}

        agree = sum(1 for a, b in pairs if a and a == b) / len(pairs)
        enabled = agree >= 0.9
        return {
            "enabled": enabled,
            "agreement": round(agree, 4),
            "sample_count": len(pairs),
            "threshold": 0.9,
            "reason": "校准通过" if enabled else "校准未通过(<0.9)，仅报N1",
        }

    @staticmethod
    def _norm_conclusion(label: str) -> str:
        return ConclusionAccuracyCalculator.LABEL_TO_ENUM.get(str(label).strip(), "")

    # ──────────────────────────────────────────────
    # 汇总
    # ──────────────────────────────────────────────
    def _summarize(self, samples: List[dict], calibration: dict) -> dict:
        total = len(samples)
        valid_samples = [s for s in samples if s.get("success")]
        failed_samples = [
            {"sample_id": s["biz_id"], "reason": s.get("error", "未知错误")}
            for s in samples if not s.get("success")
        ]

        metric_avgs: Dict[str, List[float]] = {}
        report_times = []
        stability_vals = []
        total_counts = {
            "entity_assertions": 0,
            "entity_fabrications": 0,
            "missing_evidence_assertions": 0,
            "missing_evidence_fabrications": 0,
        }

        for s in valid_samples:
            metrics = s.get("metrics", {})
            for key in SUPPORTED_METRICS:
                m = metrics.get(key)
                if isinstance(m, dict):
                    acc = m.get("accuracy")
                    if acc is not None:
                        metric_avgs.setdefault(key, []).append(acc)
            # 汇总实体计数
            ef = metrics.get("entity_faithfulness", {})
            counts = (ef.get("detail") or {}).get("counts") or {}
            for k in total_counts:
                v = counts.get(k)
                if isinstance(v, int):
                    total_counts[k] += v
            rt = metrics.get("report_fetch_time", {}).get("value")
            if isinstance(rt, (int, float)):
                report_times.append(rt)
            st = s.get("stability")
            if st is not None:
                stability_vals.append(st)

        avg_metrics = {k: round(sum(v) / len(v), 4) for k, v in metric_avgs.items() if v}
        # 性能指标：并发调度下用 P95（避免均值被少数慢样本拉偏/掩盖长尾）
        p95_report_time = round(percentile(report_times, 95.0), 3) if report_times else 0.0
        stability = round(sum(stability_vals) / len(stability_vals), 4) if stability_vals else None

        summary = {
            "module": self.module,
            "agent_id": self.agent_id,
            "total_samples": total,
            "valid_samples": len(valid_samples),
            "failed_samples": failed_samples,
            "metric_averages": avg_metrics,
            "faithfulness_counts": total_counts,
            "report_fetch_time": p95_report_time,
            "report_fetch_time_stat": "p95",
            "stability": stability,
            "calibration": calibration,
        }

        print(f"\n{'='*60}")
        print(f"  测试汇总: {self.module_cfg['name']}")
        print(f"  总样本: {total} | 有效: {len(valid_samples)} | 失败: {total - len(valid_samples)}")
        if avg_metrics:
            print("  指标均值:")
            for k, v in avg_metrics.items():
                print(f"    {k}: {v:.2%}")
        print(f"  report_fetch_time(P95): {p95_report_time}s")
        if stability is not None:
            print(f"  core_conclusion_stability: {stability:.2%}")
        print(f"  calibration: {calibration.get('reason')} (agreement={calibration.get('agreement')})")
        print(f"{'='*60}\n")
        return summary



def load_ids_file(filepath: str) -> list:
    """加载 ID 列表文件（兼容扁平数组 / 分类字典 / 纯文本）

    支持:
      · JSON 字符串数组: ["id1", "id2"]
      · JSON 对象数组: [{"biz_id": "id1"}, ...]（也可用 id / snow_id 字段）
      · 分类字典（按类别/轨道分组，递归提取，自动去重）:
          {"恶意程序": ["id1"], "扫描探测": [{"biz_id": "id2", "track": "A"}], "_note": "..."}
        以 `_` 开头的键视为说明，跳过
      · 纯文本: 每行一个 ID
    """
    if not filepath or not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8") as f:
        raw = f.read().strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
        ids: list = []
        seen = set()
        _collect_ids(data, ids, seen)
        if ids:
            return ids
    except Exception:
        pass
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _collect_ids(obj, out: list, seen: set) -> None:
    """递归提取 ID（跳过以 _ 开头的说明键；去重保序）"""
    def _add(val):
        if val is None:
            return
        s = str(val).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)

    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, str):
                _add(item)
            elif isinstance(item, (int, float)):
                _add(item)
            elif isinstance(item, dict):
                id_val = item.get("biz_id") or item.get("id") or item.get("snow_id")
                if id_val is not None:
                    _add(id_val)
                # 其余字段不当作 ID；如需嵌套分组可继续递归
                for k, v in item.items():
                    if k in ("biz_id", "id", "snow_id") or str(k).startswith("_"):
                        continue
                    if isinstance(v, (list, dict)):
                        _collect_ids(v, out, seen)
            elif isinstance(item, (list, dict)):
                _collect_ids(item, out, seen)
    elif isinstance(obj, dict):
        # 字典本身可能是 {"biz_id": "..."} 或分组字典
        direct_id = obj.get("biz_id") or obj.get("id") or obj.get("snow_id")
        if direct_id is not None and not any(isinstance(v, (list, dict)) for v in obj.values()):
            _add(direct_id)
            return
        for k, v in obj.items():
            if str(k).startswith("_"):
                continue
            if k in ("biz_id", "id", "snow_id"):
                _add(v)
                continue
            if isinstance(v, (list, dict)):
                _collect_ids(v, out, seen)
            elif isinstance(v, str):
                # 分类值若是单个 ID 字符串也收录（如 {"类别": "id1"}）
                _add(v)
            elif isinstance(v, (int, float)):
                _add(v)
    elif isinstance(obj, str):
        _add(obj)


def load_n1_annotations(filepath: str) -> dict:
    """加载N1人工标注（仅用于 conclusion_accuracy 的 judge 校准）"""
    if not filepath or not os.path.exists(filepath):
        return {}
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for item in data:
        biz_id = item.get("biz_id") or item.get("id")
        if biz_id:
            out[str(biz_id)] = item
    return out


def build_upload_json(summary: dict, module: str, model: str, run_id: str) -> dict:
    """构建上传 JSON（只含 7 个自动化指标）"""
    agent_id = MODULE_CONFIG[module]["agent_id"]
    metric_avg = summary.get("metric_averages", {})
    counts = summary.get("faithfulness_counts", {})

    dimensions = {
        "accuracy": {},
        "content_quality": {},
        "reliability": {},
        "performance": {},
    }

    # accuracy
    if "conclusion_accuracy" in metric_avg:
        dimensions["accuracy"]["conclusion_accuracy"] = metric_avg["conclusion_accuracy"]
    # entity_faithfulness 上传 4 个计数（平台按公式算分）
    dimensions["accuracy"]["entity_faithfulness"] = {
        "entity_assertions": counts.get("entity_assertions", 0),
        "entity_fabrications": counts.get("entity_fabrications", 0),
        "missing_evidence_assertions": counts.get("missing_evidence_assertions", 0),
        "missing_evidence_fabrications": counts.get("missing_evidence_fabrications", 0),
    }

    # content_quality
    for key in ("format_compliance", "chapter_completeness", "readability"):
        if key in metric_avg:
            dimensions["content_quality"][key] = metric_avg[key]

    # reliability
    if summary.get("stability") is not None:
        dimensions["reliability"]["core_conclusion_stability"] = summary["stability"]

    # performance
    dimensions["performance"]["report_fetch_time"] = summary.get("report_fetch_time", 0)

    return {
        "agent_id": agent_id,
        "category": "generate",
        "total_samples": summary["total_samples"],
        "valid_samples": summary["valid_samples"],
        "dimensions": dimensions,
        "failed_samples": summary["failed_samples"],
        "invalid_samples": [],
    }


def main():
    parser = argparse.ArgumentParser(description="告警/事件解读自动化测试（自动化7指标）")
    parser.add_argument("--module", required=True, choices=["alarm", "event"], help="模块: alarm/event")
    parser.add_argument("--model", default="190", help="大模型标识")
    parser.add_argument("--run-id", default="", help="批次ID（省略自动生成）")
    parser.add_argument("--ids", nargs="*", default=[], help="告警/事件ID列表")
    parser.add_argument("--ids-file", default="", help="告警/事件ID列表文件（JSON数组 或 每行一个ID）")
    parser.add_argument("--n1-file", default="", help="N1人工标注JSON文件（仅用于校准）")
    parser.add_argument("--stability-rounds", type=int, default=1, help="稳定性重复次数(>=2 才计算 core_conclusion_stability)")
    parser.add_argument("--poll", type=float, default=2.0, help="任务轮询间隔秒数（默认2）")
    parser.add_argument("--task-timeout", type=float, default=900.0, help="单条任务最长等待秒数（默认900）")
    parser.add_argument("--server", default="http://localhost:8080", help="上传服务地址")
    parser.add_argument("--no-upload", action="store_true", help="不上传，只本地输出")
    args = parser.parse_args()

    # 获取ID列表
    biz_ids = list(args.ids)
    if args.ids_file:
        biz_ids.extend(load_ids_file(args.ids_file))

    if not biz_ids:
        # 默认读取 config/test_ids_<module>.json
        default_ids_file = os.path.join(os.path.dirname(__file__), "config", f"test_ids_{args.module}.json")
        if os.path.exists(default_ids_file):
            biz_ids = load_ids_file(default_ids_file)
            print(f"未指定ID，默认使用 {default_ids_file}")

    if not biz_ids:
        config = ConfigLoader()
        biz_ids = config.test_alarms if args.module == "alarm" else config.test_events

    if not biz_ids:
        print("未提供测试ID，请使用 --ids 或 --ids-file，或配置 config/test_ids_<module>.json")
        return

    run_id = args.run_id or f"v{args.model}_{datetime.now().strftime('%Y%m%d')}"
    n1_annotations = load_n1_annotations(args.n1_file)

    executor = InterpretTestExecutor(args.module, poll=args.poll, task_timeout=args.task_timeout)
    summary = executor.run(biz_ids, n1_annotations, stability_rounds=args.stability_rounds)

    # 保存结果
    output_dir = os.path.join("outputs", "interpret_test", run_id)
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, f"{args.module}_result.json")
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"结果已保存: {output_file}")

    # 构建上传JSON并上传
    if not args.no_upload:
        upload_json = build_upload_json(summary, args.module, args.model, run_id)
        upload_file = os.path.join(output_dir, f"{args.module}_upload.json")
        with open(upload_file, "w", encoding="utf-8") as f:
            json.dump(upload_json, f, ensure_ascii=False, indent=2)

        import requests
        upload_url = f"{args.server}/api/v1/results"
        try:
            resp = requests.post(
                upload_url,
                params={
                    "agent_id": summary["agent_id"],
                    "run_id": run_id,
                    "model": args.model,
                    "file_name": f"{args.module}_upload.json",
                },
                json=upload_json,
                timeout=30,
            )
            print(f"上传结果: {resp.status_code} {resp.json() if resp.status_code == 200 else resp.text}")
        except Exception as e:
            print(f"上传失败: {e}")
            print(f"可手动上传: curl -X POST '{upload_url}?agent_id={summary['agent_id']}&run_id={run_id}&model={args.model}' -d @{upload_file}")


if __name__ == "__main__":
    main()
