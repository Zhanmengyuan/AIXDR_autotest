"""为 upload_events 增加判重/软删除字段（幂等）。

用法：
    python scripts/migrate_upload_events_lifecycle.py
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import pymysql  # noqa: E402

from app.config import (  # noqa: E402
    MYSQL_DB,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_USER,
)


def column_exists(cur, table, column):
    cur.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_schema=%s AND table_name=%s AND column_name=%s
        """,
        (MYSQL_DB, table, column),
    )
    return cur.fetchone() is not None


def index_exists(cur, table, index):
    cur.execute(
        """
        SELECT 1 FROM information_schema.statistics
        WHERE table_schema=%s AND table_name=%s AND index_name=%s
        """,
        (MYSQL_DB, table, index),
    )
    return cur.fetchone() is not None


def constraint_exists(cur, table, name):
    cur.execute(
        """
        SELECT 1 FROM information_schema.table_constraints
        WHERE table_schema=%s AND table_name=%s AND constraint_name=%s
        """,
        (MYSQL_DB, table, name),
    )
    return cur.fetchone() is not None


def main():
    conn = pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DB,
        charset="utf8mb4",
        connect_timeout=10,
    )
    try:
        with conn.cursor() as cur:
            additions = [
                ("file_name", "VARCHAR(255) NULL"),
                ("total_samples", "INT NOT NULL DEFAULT 0"),
                ("valid_samples", "INT NOT NULL DEFAULT 0"),
                ("deleted_at", "DATETIME NULL"),
                ("deleted_by", "BIGINT NULL"),
                (
                    "active_payload_hash",
                    "CHAR(64) GENERATED ALWAYS AS "
                    "(IF(deleted_at IS NULL, payload_hash, NULL)) STORED",
                ),
            ]
            for column, definition in additions:
                if not column_exists(cur, "upload_events", column):
                    cur.execute(
                        f"ALTER TABLE upload_events ADD COLUMN `{column}` {definition}"
                    )
                    print(f"✅ 新增列 {column}")

            cur.execute(
                """
                SELECT batch_id, agent_id, payload_hash, COUNT(*) n
                FROM upload_events
                WHERE deleted_at IS NULL AND payload_hash IS NOT NULL
                GROUP BY batch_id, agent_id, payload_hash
                HAVING n > 1
                """
            )
            duplicates = cur.fetchall()
            if duplicates:
                raise RuntimeError(f"存在重复有效 hash，请先处理：{duplicates[:5]}")

            if not index_exists(cur, "upload_events", "idx_upload_events_active"):
                cur.execute(
                    "ALTER TABLE upload_events "
                    "ADD INDEX idx_upload_events_active (batch_id, agent_id, deleted_at)"
                )
                print("✅ 新增索引 idx_upload_events_active")

            if not index_exists(cur, "upload_events", "uk_upload_active_hash"):
                cur.execute(
                    "ALTER TABLE upload_events "
                    "ADD UNIQUE KEY uk_upload_active_hash "
                    "(batch_id, agent_id, active_payload_hash)"
                )
                print("✅ 新增唯一键 uk_upload_active_hash")

            if not constraint_exists(cur, "upload_events", "fk_upload_events_deleted_by"):
                cur.execute(
                    "ALTER TABLE upload_events "
                    "ADD CONSTRAINT fk_upload_events_deleted_by "
                    "FOREIGN KEY (deleted_by) REFERENCES users (id)"
                )
                print("✅ 新增外键 fk_upload_events_deleted_by")

            cur.execute(
                """
                UPDATE upload_events
                SET total_samples = COALESCE(
                        CAST(JSON_UNQUOTE(JSON_EXTRACT(payload_json, '$.total_samples')) AS UNSIGNED),
                        0
                    ),
                    valid_samples = COALESCE(
                        CAST(JSON_UNQUOTE(JSON_EXTRACT(payload_json, '$.valid_samples')) AS UNSIGNED),
                        0
                    )
                WHERE total_samples = 0 AND valid_samples = 0
                """
            )
            print(f"✅ 回填样本数 {cur.rowcount} 行")

        conn.commit()
        print("✅ upload_events 生命周期字段迁移完成")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
