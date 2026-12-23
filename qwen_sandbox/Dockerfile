FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MPLBACKEND=Agg

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        fonts-dejavu-core \
        poppler-utils \
        tesseract-ocr \
        tesseract-ocr-vie \
        tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    fastapi==0.115.6 \
    uvicorn==0.34.0 \
    ruff==0.9.6 \
    mypy==1.15.0 \
    pytest==8.3.4 \
    pandas==2.2.3 \
    numpy==2.2.2 \
    scipy==1.15.1 \
    matplotlib==3.10.1 \
    openpyxl==3.1.5 \
    python-docx==1.1.2 \
    python-pptx==1.0.2 \
    pypdf==5.3.0 \
    pillow==11.1.0 \
    cascadio==0.1.1 \
    trimesh==5.2.6

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin sandbox

WORKDIR /app
COPY server.py /app/server.py
RUN chown -R sandbox:sandbox /app

USER 10001
EXPOSE 8090

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8090", "--workers", "2", "--no-access-log"]
