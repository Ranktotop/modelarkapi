FROM python:3.12-slim

ARG IMG_VERSION=dev
ENV APP_VERSION=$IMG_VERSION

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY prompt_guides ./prompt_guides
COPY model_prices.yaml ./
RUN pip install --no-cache-dir .

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data/references /app/data/outputs /app/state \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080
CMD ["uvicorn", "modelark_proxy.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
