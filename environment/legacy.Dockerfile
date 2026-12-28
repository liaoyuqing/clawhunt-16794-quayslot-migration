FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /var/www
COPY legacy/php-static /usr/local/bin/php
COPY legacy/index.php /var/www/index.php
COPY app/quayslot/seed_data.json /var/www/seed.json
RUN chmod 0755 /usr/local/bin/php && useradd --system --uid 10002 --create-home legacyuser && chown -R legacyuser:legacyuser /var/www
USER legacyuser
EXPOSE 8080
CMD ["/usr/local/bin/php", "-S", "0.0.0.0:8080", "/var/www/index.php"]
