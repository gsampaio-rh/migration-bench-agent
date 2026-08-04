# migbench-pipeline sandbox (Podman): Python 3.11 + JDK 17 + Maven.
FROM python:3.11-bookworm

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MIGBENCH_RUNS_ROOT=/workspace/runs \
    MIGBENCH_FIXTURES_DIR=/bench \
    JAVA_HOME=/usr/lib/jvm/java-17-openjdk-arm64

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        openjdk-17-jdk-headless \
        maven \
        git \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && java -version \
    && mvn -version \
    && python --version

# JAVA_HOME differs on amd64 vs arm64 — detect at build time.
RUN ARCH="$(dpkg --print-architecture)" \
    && if [ "$ARCH" = "amd64" ]; then \
         ln -sfn /usr/lib/jvm/java-17-openjdk-amd64 /usr/lib/jvm/java-17; \
       else \
         ln -sfn /usr/lib/jvm/java-17-openjdk-arm64 /usr/lib/jvm/java-17; \
       fi
ENV JAVA_HOME=/usr/lib/jvm/java-17

WORKDIR /workspace

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir -e ".[dev]"

CMD ["bash"]
