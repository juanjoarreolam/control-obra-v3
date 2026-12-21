# Imagen del cron job de respaldos en Render (render.yaml). pg_dump debe ser de la misma versión
# mayor que el Postgres de Render (postgresMajorVersion en render.yaml), o más nueva.
# Fijada por la huella (digest) que publica Docker Hub: cambia solo a propósito. La de hoy sale de
# `docker buildx imagetools inspect postgres:16-trixie`; scripts/restaurar-respaldo.sh usa la misma.
FROM postgres:16-trixie@sha256:a58e0deb74f7f4e9241cabc21dc18b9ba9d1e6d311fe099edbfd52fc8692c811

RUN apt-get update \
    && apt-get install --yes --no-install-recommends python3 python3-boto3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY __init__.py __main__.py r2.py respaldos/

ENV PYTHONUNBUFFERED=1
USER postgres
ENTRYPOINT ["python3", "-m", "respaldos"]
CMD ["respaldar"]
