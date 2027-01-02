FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 AS app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg alsa-utils && rm -rf /var/lib/apt/lists/*
# Camera picture for the page. Fixed version, checked
ADD --chmod=755 --checksum=sha256:876cb62cd9140e8bb21db02b4539d44aed5b565bc24996cb94f8b9e87ea035f0 https://github.com/AlexxIT/go2rtc/releases/download/v1.11.0/go2rtc_linux_arm64 /usr/local/bin/go2rtc
WORKDIR /srv
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock
COPY app app
COPY shared shared
COPY static static
COPY models.json .
COPY licenses licenses
COPY LICENSE NOTICE ./
COPY docs docs
COPY bench/BOX.md bench/RESULTS.md bench/
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090"]

# Tests and measurements. The box's own Python (3.10) is too old for this code, so they run here.
FROM app AS dev
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests tests
COPY bench bench
