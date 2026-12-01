#!/bin/sh
set -e

# 挂载空 data/ 时生成一份合成演示库，保证首次启动可用
if [ ! -f /app/data/riyhua.duckdb ]; then
  python backend/make_demo_data.py
fi

exec "$@"
