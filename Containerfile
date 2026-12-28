FROM ghcr.io/astral-sh/uv:0.13.13 AS uv
FROM docker.io/library/python:3.15.3-slim AS python

FROM python AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
WORKDIR /opt/accounts
COPY pyproject.toml uv.lock README.md ./
COPY src/ src/
ARG BUILD_TAG=local
RUN sed -i "s|/static/|/static/${BUILD_TAG}/|g" src/accounts/templates/*.html
RUN uv sync --locked --no-default-groups --no-editable

FROM python AS runtime
COPY --from=build /opt/accounts/.venv /opt/accounts/.venv
ENV PATH="/opt/accounts/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["uvicorn", "accounts.main:app", "--host", "127.0.0.1", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1", "--no-access-log"]
