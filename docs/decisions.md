# Decisions

Important choices and the reasons for them, newest first.

## 2026-12-30: Set up the database and queue at the start
The build plan has this in Week 2. niranjan chose to include it in the first
setup. It covers PostgreSQL and Redis only; the API is added in Week 2.

## 2026-12-30: Build our own database image
The project needs PostGIS and pgvector in one database. `db/Dockerfile` starts
from the PostGIS image and copies in pgvector from its official image.

## 2026-12-30: Keep the locked test set outside the repository
The plan's folder layout shows `data/locked/`, but its text advises keeping
those files elsewhere until Week 8. We follow the text. `.gitignore` also blocks
that folder in case it is created by accident.
