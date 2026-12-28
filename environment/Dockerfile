FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY wheels /opt/wheels
COPY requirements.txt /opt/requirements.txt
RUN pip install --no-index --find-links=/opt/wheels -r /opt/requirements.txt
COPY app /app
RUN useradd --system --uid 10001 --create-home quayslot && chown -R quayslot:quayslot /app
USER quayslot
EXPOSE 8101 8102 8103 8104
CMD ["bash", "-c", "python -m quayslot.seed --reset && exec python -m quayslot.launcher"]
