FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv
FROM docker.io/library/python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017 AS python

FROM python AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
WORKDIR /opt/accounts
COPY pyproject.toml uv.lock README.md ./
COPY src/ src/
RUN uv sync --locked --no-default-groups --no-editable

FROM python AS runtime
COPY --from=build /opt/accounts/.venv /opt/accounts/.venv
ENV PATH="/opt/accounts/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["uvicorn", "accounts.main:app", "--uds", "/run/accounts/app.sock", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-access-log"]
