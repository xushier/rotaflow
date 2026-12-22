FROM node:20-alpine AS web

WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY seed.py .
# 前端构建产物：管理端静态资源与 H5 页面
COPY --from=web /web/dist ./frontend/dist

RUN mkdir -p /app/data
EXPOSE 8000

# 单进程运行，内置 APScheduler 定时器；不要开多 worker，否则通知会重复发送
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
