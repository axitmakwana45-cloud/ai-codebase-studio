
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
    HOME=/tmp

WORKDIR /sandbox

COPY requirements.txt /sandbox/requirements.txt

RUN python -m pip install \
    --no-cache-dir \
    -r /sandbox/requirements.txt

RUN groupadd --gid 10001 sandbox \
    && useradd \
       --uid 10001 \
       --gid 10001 \
       --no-create-home \
       sandbox

USER 10001:10001

WORKDIR /work

CMD ["python", "-m", "pytest", "-q"]
