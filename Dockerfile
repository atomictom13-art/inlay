FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml README.md ./
COPY inlay ./inlay
RUN uv pip install --system .
COPY tenants ./tenants
COPY vorlagen ./vorlagen
COPY beispiele ./beispiele
EXPOSE 8000
CMD ["inlay"]
