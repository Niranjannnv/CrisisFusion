# Decisions

Important choices and the reasons for them, newest first.

## 2026-12-30: Follow the 8-week plan dated 27 December 2026
niranjan chose this PDF over the longer online plan. It means 50 incidents and
300 messages, React for the dashboard, and a week for verification. Rules from
the online plan that do not conflict with the PDF stay in `CLAUDE.md`.

## 2026-12-30: Set up the database and queue at the start
The build plan has this in Week 2. niranjan chose to include it in the first
setup. It covers PostgreSQL and Redis only; the API is added in Week 2.

## 2026-12-30: Build our own database image
The project needs PostGIS and pgvector in one database. `db/Dockerfile` starts
from the PostGIS image and copies in pgvector from its official image.

## 2026-12-30: Keep the locked test set outside the repository
The plan locks away 100 messages, with their incidents, for one final test in
Week 8. Keeping them elsewhere means they cannot influence the work before then. `.gitignore` also blocks
that folder in case it is created by accident.
