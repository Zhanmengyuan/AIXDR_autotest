"""AIXDR 智能体测试平台 ORM 模型（MySQL 8）。"""
from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    Column,
    Computed,
    Date,
    DateTime,
    DECIMAL,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    username = Column(String(64), nullable=False, unique=True)
    password_hash = Column(String(255), nullable=False)
    display_name = Column(String(64))
    role = Column(String(16), nullable=False, default="user")
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    last_login_at = Column(DateTime)


class UserSession(Base):
    __tablename__ = "sessions"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    token = Column(String(128), nullable=False, unique=True)
    user_id = Column(BigInteger, ForeignKey("users.id"), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    ip = Column(String(64))
    user_agent = Column(String(255))


class Agent(Base):
    __tablename__ = "agents"

    agent_id = Column(String(64), primary_key=True)
    name = Column(String(128), nullable=False)
    category = Column(String(32), nullable=False)
    description = Column(String(512))
    status = Column(String(16), nullable=False, default="active")
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("idx_agents_category", "category"),)


class AgentConfigVersion(Base):
    __tablename__ = "agent_config_versions"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    agent_id = Column(String(64), ForeignKey("agents.agent_id"), nullable=False)
    config_version = Column(Integer, nullable=False)
    is_current = Column(Boolean, nullable=False, default=False)
    snapshot_json = Column(JSON, nullable=False)
    created_by = Column(BigInteger, ForeignKey("users.id"))
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    note = Column(String(255))

    __table_args__ = (
        UniqueConstraint("agent_id", "config_version", name="uk_agent_config_version"),
        Index("idx_agent_config_current", "agent_id", "is_current"),
    )


class AgentMetricConfig(Base):
    __tablename__ = "agent_metric_configs"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    agent_id = Column(String(64), ForeignKey("agents.agent_id"), nullable=False)
    config_version = Column(Integer, nullable=False)
    metric_key = Column(String(64), nullable=False)
    name_cn = Column(String(128), nullable=False)
    dimension = Column(String(32), nullable=False)
    metric_type = Column(String(32), nullable=False)
    thresholds_json = Column(JSON)
    required_fields_json = Column(JSON)
    sub_weight = Column(DECIMAL(6, 2), nullable=False, default=100)
    is_guardrail = Column(Boolean, nullable=False, default=False)
    regression_threshold = Column(DECIMAL(8, 4))
    source = Column(String(32), nullable=False, default="external_upload")
    enabled = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("agent_id", "metric_key", "config_version", name="uk_agent_metric_version"),
        Index("idx_agent_metric_dims", "agent_id", "config_version", "dimension"),
    )


class ScoringConfig(Base):
    __tablename__ = "scoring_configs"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    version = Column(Integer, nullable=False, unique=True)
    category_weights_json = Column(JSON, nullable=False)
    rating_rules_json = Column(JSON, nullable=False)
    created_by = Column(BigInteger, ForeignKey("users.id"))
    created_at = Column(DateTime, nullable=False, server_default=func.now())


class Batch(Base):
    __tablename__ = "batches"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    run_id = Column(String(128), nullable=False, unique=True)
    model = Column(String(64), nullable=False)
    model_display = Column(String(64), nullable=False)
    test_date = Column(Date, nullable=False)
    description = Column(String(255))
    status = Column(String(16), nullable=False, default="active")
    created_by = Column(BigInteger, ForeignKey("users.id"))
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("idx_batches_test_date", "test_date"),
        Index("idx_batches_model", "model"),
    )


class AgentResult(Base):
    __tablename__ = "agent_results"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    batch_id = Column(BigInteger, ForeignKey("batches.id"), nullable=False)
    agent_id = Column(String(64), ForeignKey("agents.agent_id"), nullable=False)
    category = Column(String(32), nullable=False)
    agent_config_version = Column(Integer, nullable=False)
    scoring_config_version = Column(Integer, nullable=False)
    total_samples = Column(Integer, nullable=False, default=0)
    valid_samples = Column(Integer, nullable=False, default=0)
    agent_score = Column(DECIMAL(5, 2))
    rating = Column(CHAR(1))
    dimension_scores_json = Column(JSON)
    performance_json = Column(JSON)
    raw_json = Column(JSON, nullable=False)
    uploaded_by = Column(BigInteger, ForeignKey("users.id"))
    uploaded_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("batch_id", "agent_id", name="uk_agent_result"),
        Index("idx_agent_results_agent", "agent_id"),
        Index("idx_agent_results_batch", "batch_id"),
    )


class MetricResult(Base):
    __tablename__ = "metric_result"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    result_id = Column(BigInteger, ForeignKey("agent_results.id"), nullable=False)
    metric_config_id = Column(BigInteger, ForeignKey("agent_metric_configs.id"), nullable=False)
    metric_key = Column(String(64), nullable=False)
    raw_value_json = Column(JSON)
    standard_score = Column(DECIMAL(5, 2))
    detail_json = Column(JSON)
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("result_id", "metric_config_id", name="uk_metric_result"),
        Index("idx_metric_result_key", "metric_key"),
    )


class ResultFailedSample(Base):
    __tablename__ = "result_failed_samples"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    result_id = Column(BigInteger, ForeignKey("agent_results.id"), nullable=False)
    sample_id = Column(String(128), nullable=False)
    sample_type = Column(String(16), nullable=False)
    reason = Column(String(255))
    payload_json = Column(JSON)
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("result_id", "sample_type", "sample_id", name="uk_result_failed_sample"),
        Index("idx_result_failed_type", "result_id", "sample_type"),
    )


class Sample(Base):
    __tablename__ = "samples"

    sample_id = Column(String(128), primary_key=True)
    sample_type = Column(String(32), nullable=False, default="file")
    content_json = Column(JSON)
    label = Column(String(255))
    source = Column(String(64))
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())


class SampleRawText(Base):
    __tablename__ = "sample_raw_texts"

    result_id = Column(
        BigInteger,
        ForeignKey("agent_results.id", ondelete="CASCADE"),
        primary_key=True,
    )
    sample_id = Column(
        String(128),
        ForeignKey("samples.sample_id"),
        primary_key=True,
    )
    raw_text = Column(LONGTEXT, nullable=True)

    __table_args__ = (Index("idx_raw_text_sample", "sample_id"),)


class UploadEvent(Base):
    __tablename__ = "upload_events"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    batch_id = Column(BigInteger, ForeignKey("batches.id"), nullable=False)
    agent_id = Column(String(64), nullable=False)
    file_name = Column(String(255))
    uploaded_by = Column(BigInteger, ForeignKey("users.id"))
    uploaded_at = Column(DateTime, nullable=False, server_default=func.now())
    payload_json = Column(JSON, nullable=False)
    payload_hash = Column(CHAR(64))
    total_samples = Column(Integer, nullable=False, default=0)
    valid_samples = Column(Integer, nullable=False, default=0)
    deleted_at = Column(DateTime)
    deleted_by = Column(BigInteger, ForeignKey("users.id"))
    active_payload_hash = Column(
        CHAR(64),
        Computed("IF(deleted_at IS NULL, payload_hash, NULL)", persisted=True),
    )
    result_id = Column(BigInteger, ForeignKey("agent_results.id"))

    __table_args__ = (
        Index("idx_upload_events_lookup", "batch_id", "agent_id", "uploaded_at"),
        Index("idx_upload_events_active", "batch_id", "agent_id", "deleted_at"),
        UniqueConstraint(
            "batch_id",
            "agent_id",
            "active_payload_hash",
            name="uk_upload_active_hash",
        ),
    )


class TestSample(Base):
    __tablename__ = "test_samples"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    agent_id = Column(String(64), nullable=False)
    name = Column(String(128))
    sample_type = Column(String(32))
    content_json = Column(JSON, nullable=False)
    tags = Column(String(255))
    created_by = Column(BigInteger, ForeignKey("users.id"))
    created_at = Column(DateTime, nullable=False, server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("users.id"))
    action = Column(String(64), nullable=False)
    target_type = Column(String(32))
    target_id = Column(String(128))
    detail_json = Column(JSON)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
