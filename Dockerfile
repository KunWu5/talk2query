FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 国内构建可传 --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PIP_INDEX_URL=https://pypi.org/simple

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir --index-url ${PIP_INDEX_URL} --timeout 60 --retries 5 \
    -r /app/backend/requirements.txt

COPY backend /app/backend
COPY src /app/src
COPY index.html /app/index.html

# 仓库不包含业务数据，构建时生成合成演示数据
RUN mkdir -p /app/data && python backend/make_demo_data.py

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
