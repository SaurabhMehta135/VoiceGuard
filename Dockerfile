FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS dependencies
WORKDIR /app
COPY requirements-runtime.txt ./
ARG PIP_CACHE_ID=voiceguard-runtime
RUN --mount=type=cache,id=${PIP_CACHE_ID},target=/root/.cache/pip \
    python -m venv --without-pip .venv \
    && python -m pip --disable-pip-version-check --python .venv install \
        --index-url https://pypi.org/simple --require-hashes --only-binary=:all: --no-deps \
        --requirement requirements-runtime.txt \
    && python -m pip --disable-pip-version-check --python .venv check

FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
ENV PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/src
WORKDIR /app
COPY --from=dependencies /app/.venv /app/.venv
COPY src ./src
RUN mkdir /app/runtime && chown 10001:10001 /app/runtime
USER 10001:10001
ENTRYPOINT ["python", "-m", "voiceguard"]
CMD ["sample"]

