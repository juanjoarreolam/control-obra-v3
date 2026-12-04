# Imagen del cron job de respaldos en Render (render.yaml). pg_dump debe ser de la misma versión
# mayor que el Postgres de Render (postgresMajorVersion en render.yaml), o más nueva.
FROM postgres:16-trixie

RUN apt-get update \
    && apt-get install --yes --no-install-recommends python3 python3-boto3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY __init__.py __main__.py r2.py respaldos/

ENV PYTHONUNBUFFERED=1
USER postgres
ENTRYPOINT ["python3", "-m", "respaldos"]
CMD ["respaldar"]
