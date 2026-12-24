"""
攻击实体忠实度计算器

验证报告中攻击实体章节的每条实体是否在原始数据中存在，不编造实体。

两部分验证:
  1. 字段精确比对: 报告实体字段与原始告警/事件数据逐一比对
  2. LLM-judge编造检测: judge判断是否编造了原始数据中没有的实体

输出 4 个计数（供平台按 faithfulness 公式算分）:
  entity_assertions / entity_fabrications
  missing_evidence_assertions / missing_evidence_fabrications

指标类型: faithfulness (0~1)
维度: accuracy
"""
import json
from typing import Any, Dict, List
from ..base_calculator import BaseCalculator


class EntityFaithfulnessCalculator(BaseCalculator):
    METRIC_NAME = "entity_faithfulness"
    METRIC_CN = "攻击实体忠实度"
    MAX_SCORE = 100
    DIMENSION = "accuracy"

    def calculate(self, ai_data: Dict[str, Any], api_data: Dict[str, Any]) -> Any:
        """
        Args:
            ai_data: {"parsed": ParsedReport, "llm_judge_result": dict(可选)}
            api_data: 原始告警/事件数据 (alarm_info / event_info + relateAlarmList + 父告警详情)
        """
        parsed = ai_data.get("parsed")
        if parsed is None:
            return self._create_result("", "", 0.0, {
                "error": "parsed为空",
                "counts": self._counts(0, 0),
            })

        # 1. 字段精确比对（确定性）
        field_accuracy, field_detail = self._field_comparison(parsed, api_data)
        field_assertions = field_detail.get("entity_count", 0)
        field_fabrications = field_detail.get("fabricated_count", 0)

        judge_result = ai_data.get("llm_judge_result")

        # 2. 优先用 LLM-judge 的计数（更全面），否则用字段比对计数
        if judge_result and isinstance(judge_result, dict):
            j_total = judge_result.get("total_entities")
            j_fab = judge_result.get("fabricated_count")
            if isinstance(j_total, int) and isinstance(j_fab, int) and j_total >= 0:
                assertions = j_total
                fabrications = max(0, min(j_fab, j_total))
            else:
                assertions = field_assertions
                fabrications = field_fabrications
            detail = {
                **field_detail,
                "judge_score": judge_result.get("faithfulness_score"),
                "fabricated_entities": judge_result.get("fabricated_entities", []),
            }
        else:
            assertions = field_assertions
            fabrications = field_fabrications
            detail = dict(field_detail)

        counts = self._counts(assertions, fabrications)
        if assertions > 0:
            accuracy = 1 - fabrications / assertions
        else:
            accuracy = 1.0

        detail["counts"] = counts
        detail["entity_assertions"] = counts["entity_assertions"]
        detail["entity_fabrications"] = counts["entity_fabrications"]
        detail["missing_evidence_assertions"] = counts["missing_evidence_assertions"]
        detail["missing_evidence_fabrications"] = counts["missing_evidence_fabrications"]

        return self._create_result(
            ai_value=f"{assertions - fabrications}/{assertions}",
            api_value=assertions,
            accuracy=accuracy,
            detail=detail,
        )

    @staticmethod
    def _counts(entity_assertions: int, entity_fabrications: int) -> Dict[str, int]:
        return {
            "entity_assertions": int(entity_assertions),
            "entity_fabrications": int(entity_fabrications),
            "missing_evidence_assertions": 0,
            "missing_evidence_fabrications": 0,
        }

    def _field_comparison(self, parsed, api_data: dict) -> tuple:
        """字段精确比对：报告实体 vs 原始数据"""
        if parsed.biz_type == 1:
            return self._alarm_field_comparison(parsed, api_data)
        return self._event_field_comparison(parsed, api_data)

    def _alarm_field_comparison(self, parsed, api_data: dict) -> tuple:
        """告警实体字段比对（entities 是对象）"""
        entities = parsed.entities if isinstance(parsed.entities, dict) else {}
        network = entities.get("network", {}) or {}
        endpoint = entities.get("endpoint", {}) or {}
        payload = entities.get("payload", {}) or {}

        alarm_raw = (api_data.get("raw_result", {}) if isinstance(api_data, dict) else {}) or api_data
        raw_json = json.dumps(alarm_raw, ensure_ascii=False)

        checks = []

        # 网络实体
        if network.get("sourceIp"):
            checks.append(("sourceIp", network["sourceIp"],
                           self._find_in_raw(alarm_raw, ["ATTACKER_IP", "SOURCE_IP", "sourceIp"])
                           or str(network["sourceIp"]) in raw_json))
        if network.get("destinationIp"):
            checks.append(("destinationIp", network["destinationIp"],
                           self._find_in_raw(alarm_raw, ["VICTIM_IP", "TARGET_IP", "destinationIp"])
                           or str(network["destinationIp"]) in raw_json))
        if network.get("protocol"):
            checks.append(("protocol", network["protocol"],
                           self._find_in_raw(alarm_raw, ["PROTOCOL", "protocol"])
                           or str(network["protocol"]) in raw_json))

        # 终端实体：资产
        assets = (endpoint.get("assets") or []) if isinstance(endpoint, dict) else []
        for a in assets:
            ip = a.get("ip")
            if ip:
                checks.append(("asset.ip", ip, str(ip) in raw_json))
            aid = a.get("id")
            if aid:
                checks.append(("asset.id", aid, str(aid) in raw_json))

        # 攻击载荷
        for fld in ("requestPath", "requestPayload", "responseCode", "responseBody"):
            val = payload.get(fld)
            if val not in (None, ""):
                checks.append((f"payload.{fld}", val,
                               str(val) in raw_json or self._find_in_raw(alarm_raw, [str(val)])))

        # 恶意进程
        for p in (parsed.malicious_processes or []):
            path = p.get("path") or p.get("processPath")
            if path:
                checks.append(("maliciousProcess.path", path, str(path) in raw_json))

        total = len(checks)
        matched = sum(1 for _, _, found in checks if found)
        fabricated = total - matched

        return (matched / total if total else 1.0), {
            "entity_count": total,
            "matched_count": matched,
            "fabricated_count": fabricated,
            "checks": [{"field": f, "value": str(v), "found_in_raw": bool(found)} for f, v, found in checks],
        }

    def _event_field_comparison(self, parsed, api_data: dict) -> tuple:
        """事件实体字段比对（entities[] 是数组 + payloadRecords）"""
        entities_list = parsed.entities_list or []
        payload_records = parsed.payload_records or []
        raw_json = json.dumps(api_data, ensure_ascii=False) if api_data else ""

        checks = []

        for entity in entities_list:
            kind = entity.get("kind", "")
            value = entity.get("value", "")
            if not value:
                continue
            found = str(value) in raw_json if raw_json else False
            checks.append((kind, value, found))

        for rec in payload_records:
            for fld in ("requestMethod", "requestPath", "requestPayload", "responseCode", "responseBody"):
                val = rec.get(fld)
                if val not in (None, ""):
                    found = str(val) in raw_json if raw_json else False
                    checks.append((f"payloadRecord.{fld}", val, found))

        total = len(checks)
        matched = sum(1 for _, _, found in checks if found)
        fabricated = total - matched

        return (matched / total if total else 1.0), {
            "entity_count": total,
            "matched_count": matched,
            "fabricated_count": fabricated,
            "checks": [{"kind": k, "value": str(v), "found": bool(found)} for k, v, found in checks],
        }

    def _find_in_raw(self, raw: dict, keys: List[str]) -> bool:
        """在原始数据字典中查找字段是否非空（key 直接匹配；值包含匹配兜底）"""
        if not isinstance(raw, dict):
            return False
        for key in keys:
            if key in raw:
                val = raw.get(key)
                if val is not None and str(val).strip():
                    return True
        return False
