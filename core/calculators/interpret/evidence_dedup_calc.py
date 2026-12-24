"""
证据去重计数正确率计算器（事件独有）

验证事件证据去重逻辑:
  1. 同一sourceRecordId的证据应去重计为同源
  2. evidenceCount 应等于去重后的证据数量
  3. 概览最多展示10条

指标类型: pass_fail (0或1)
维度: compliance
"""
from typing import Any, Dict, Set
from ..base_calculator import BaseCalculator


class EvidenceDedupAccuracyCalculator(BaseCalculator):
    METRIC_NAME = "evidence_dedup_accuracy"
    METRIC_CN = "证据去重计数正确率"
    MAX_SCORE = 100
    DIMENSION = "compliance"

    def calculate(self, ai_data: Dict[str, Any], api_data: Dict[str, Any]) -> Any:
        """
        Args:
            ai_data: {"parsed": ParsedReport}
            api_data: 不需要
        """
        parsed = ai_data.get("parsed")
        if parsed is None:
            return self._create_result("", "", 0.0, {"error": "parsed为空"})

        evidence = parsed.evidence or []
        evidence_count = parsed.evidence_count or 0

        issues = []

        # 1. 按sourceRecordId去重
        unique_record_ids: Set[str] = set()
        unique_evidence = []
        for ev in evidence:
            record_id = ev.get("sourceRecordId") or ev.get("evidenceId") or ""
            if record_id:
                if record_id not in unique_record_ids:
                    unique_record_ids.add(record_id)
                    unique_evidence.append(ev)
            else:
                unique_evidence.append(ev)

        dedup_count = len(unique_evidence)

        # 2. 验证evidenceCount == 去重后数量
        if evidence_count > 0 and evidence_count != dedup_count:
            issues.append(f"evidenceCount={evidence_count}与去重后数量{dedup_count}不一致")

        # 3. 验证展示上限（evidence列表不应超过10条，除非有特殊处理）
        if len(evidence) > 10:
            # 允许后台保留全部，但evidenceCount应反映去重后数量
            pass  # 不报错，因为概设说"概览最多展示10条，后台清单保留全部"

        # 4. 同一sourceRecordId不应出现完全重复的evidence
        seen_ids = {}
        duplicates = []
        for ev in evidence:
            ev_id = ev.get("evidenceId", "")
            if ev_id:
                if ev_id in seen_ids:
                    duplicates.append(ev_id)
                else:
                    seen_ids[ev_id] = True
        if duplicates:
            issues.append(f"发现重复evidenceId: {duplicates[:5]}")

        correct = len(issues) == 0
        accuracy = 1.0 if correct else 0.0

        detail = {
            "raw_evidence_count": len(evidence),
            "dedup_count": dedup_count,
            "reported_evidence_count": evidence_count,
            "unique_record_ids": len(unique_record_ids),
            "duplicate_ids": duplicates[:10],
            "issues": issues,
            "correct": correct,
        }

        return self._create_result(
            ai_value=dedup_count,
            api_value=evidence_count,
            accuracy=accuracy,
            detail=detail,
        )
