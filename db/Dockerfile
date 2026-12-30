# PostgreSQL 17 with PostGIS (maps), plus pgvector (text similarity).
# pgvector is copied ready-built from its official image. Both images must use
# the same PostgreSQL version (17) and the same Debian version (trixie).
FROM pgvector/pgvector:1.0.0-pg17-trixie AS pgvector

FROM postgis/postgis:17-3.6
COPY --from=pgvector /usr/lib/postgresql/17/lib/vector.so /usr/lib/postgresql/17/lib/
COPY --from=pgvector /usr/share/postgresql/17/extension/vector* /usr/share/postgresql/17/extension/
COPY init/ /docker-entrypoint-initdb.d/
