FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-install-project --no-dev --group analysis
COPY . .
RUN uv sync --frozen --no-dev --group analysis
ENV PATH="/app/.venv/bin:$PATH"
CMD ["uvicorn", "bustracker.api:app", "--host", "0.0.0.0"]
