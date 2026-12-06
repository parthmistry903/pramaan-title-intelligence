# PostgreSQL 19 + PostGIS 3 for the `db` service (ARCHITECTURE §6).
# The postgis/postgis image is published for amd64 only, so we add the same PostGIS package
# from the PostgreSQL apt repository to the official multi-arch image: native on Apple Silicon and on x86 servers.
FROM postgres:19
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-19-postgis-3 \
 && rm -rf /var/lib/apt/lists/*
