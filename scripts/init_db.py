"""初始化 MySQL：建库、建表、同步 YAML 指标配置、写入评分配置 v1。

用法：
    python scripts/init_db.py
"""
import glob
import os
import sys

import pymysql
import yaml

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from app.config import (  # noqa: E402
    MYSQL_DB,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_USER,
)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def ensure_database():
    conn = pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        charset="utf8mb4",
        connect_timeout=10,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DB}` "
                "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        conn.commit()
    finally:
        conn.close()
    print(f"✅ 数据库就绪: {MYSQL_DB}")


def infer_source(metric: dict) -> str:
    if metric.get("type") == "f1":
        return "framework_f1"
    if metric.get("key") == "content_compliance":
        return "framework_llm_audit"
    if metric.get("dimension") == "reliability":
        return "framework_stability"
    return "external_upload"


def sync_agents(session):
    from app.models.models import Agent, AgentConfigVersion, AgentMetricConfig, ScoringConfig
    from core.scoring_engine import WEIGHT_PROFILES

    yaml_paths = sorted(glob.glob(os.path.join(BASE_DIR, "config", "agents", "*.yaml")))
    agent_count = 0
    metric_count = 0

    for path in yaml_paths:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        agent_data = data["agent"]
        agent_id = agent_data["id"]

        agent = session.get(Agent, agent_id)
        if agent is None:
            agent = Agent(agent_id=agent_id)
            session.add(agent)
        agent.name = agent_data.get("name", agent_id)
        agent.category = agent_data.get("category", "")
        agent.description = agent_data.get("description")
        agent.status = "active"

        version = session.query(AgentConfigVersion).filter_by(
            agent_id=agent_id, config_version=1
        ).one_or_none()
        if version is None:
            version = AgentConfigVersion(
                agent_id=agent_id,
                config_version=1,
                is_current=True,
                snapshot_json=data,
            )
            session.add(version)
        else:
            version.is_current = True
            version.snapshot_json = data

        for idx, metric in enumerate(data.get("metrics", [])):
            row = session.query(AgentMetricConfig).filter_by(
                agent_id=agent_id,
                metric_key=metric["key"],
                config_version=1,
            ).one_or_none()
            if row is None:
                row = AgentMetricConfig(
                    agent_id=agent_id,
                    metric_key=metric["key"],
                    config_version=1,
                    name_cn=metric.get("name_cn", metric["key"]),
                )
                session.add(row)
            row.name_cn = metric.get("name_cn", metric["key"])
            row.dimension = metric.get("dimension", "")
            row.metric_type = metric.get("type", "higher_better")
            row.thresholds_json = metric.get("thresholds") or {}
            row.required_fields_json = metric.get("required_fields") or []
            row.sub_weight = metric.get("sub_weight", 100)
            row.is_guardrail = bool(metric.get("is_guardrail", False))
            row.regression_threshold = metric.get("regression_threshold")
            row.source = infer_source(metric)
            row.enabled = True
            row.sort_order = idx
            metric_count += 1

        agent_count += 1

    scoring = session.query(ScoringConfig).filter_by(version=1).one_or_none()
    weights = {
        category: {
            "accuracy": values.get("accuracy", 0),
            "reliability": values.get("reliability", 0),
            "content_quality": values.get("content_quality", 0),
            "performance": 0,
        }
        for category, values in WEIGHT_PROFILES.items()
    }
    rating_rules = {
        "S": {"min_score": 90, "min_dimension": 85},
        "A": {"min_score": 80, "min_dimension": 70},
        "B": {"min_score": 70, "min_dimension": 60},
        "C": {"min_score": 60, "min_dimension": 0},
        "D": {"min_score": 0, "min_dimension": 0},
    }
    if scoring is None:
        scoring = ScoringConfig(
            version=1,
            category_weights_json=weights,
            rating_rules_json=rating_rules,
        )
        session.add(scoring)
    else:
        scoring.category_weights_json = weights
        scoring.rating_rules_json = rating_rules

    session.commit()
    print(f"✅ 同步智能体 {agent_count} 个，指标 {metric_count} 条")


def main():
    ensure_database()

    # 建库后再导入 engine
    from app.db.session import engine
    from app.models.models import Base
    from app.db.session import SessionLocal

    Base.metadata.create_all(bind=engine)
    print("✅ 表结构创建完成")

    session = SessionLocal()
    try:
        sync_agents(session)
    finally:
        session.close()


if __name__ == "__main__":
    main()
