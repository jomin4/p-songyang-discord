FROM python:3.12-slim

ENV TZ=Asia/Seoul \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml ./
COPY contest_radar ./contest_radar
RUN pip install .

# config.yaml과 data/는 이미지에 넣지 않고 compose가 볼륨으로 붙인다.
CMD ["python", "-m", "contest_radar"]
