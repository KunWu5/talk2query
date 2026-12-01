import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 测试始终使用默认销售 schema，不受本机 active profile 影响
os.environ["SCHEMA_PATH"] = str(ROOT / "backend" / "schema.yaml")
from backend.schema_loader import set_runtime_schema  # noqa: E402

set_runtime_schema(None)
