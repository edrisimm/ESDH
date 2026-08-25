FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    python3-dev \
    build-essential \
    pkg-config \
    libhdf5-dev \
    python3-h5py \
    python3-numpy \
    && rm -rf /var/lib/apt/lists/*
COPY src/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy gateway source
COPY src/ /app/src/

# CESDM toolbox (needed by validator at runtime)
COPY cesdm/sweet-cosi-cesdm/cesdm_toolbox.py /app/cesdm_toolbox.py
COPY cesdm/sweet-cosi-cesdm/ear_toolbox.py /app/ear_toolbox.py
COPY cesdm/sweet-cosi-cesdm/schemas /app/schemas
COPY cesdm/sweet-cosi-cesdm/library /app/library
COPY cesdm/sweet-cosi-cesdm/tools/ /app/tools/

ENV PYTHONPATH=/app

CMD ["uvicorn", "src.gateway.main:app", "--host", "0.0.0.0", "--port", "8080"]
