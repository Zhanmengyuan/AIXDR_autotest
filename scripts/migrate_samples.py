"""创建 samples / sample_raw_texts 表（幂等）。

用法：
    python scripts/migrate_samples.py
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.db.session import engine  # noqa: E402
from app.models.models import Sample, SampleRawText  # noqa: E402


def main():
    Sample.__table__.create(bind=engine, checkfirst=True)
    print("✅ samples 表就绪")
    SampleRawText.__table__.create(bind=engine, checkfirst=True)
    print("✅ sample_raw_texts 表就绪")


if __name__ == "__main__":
    main()
