-- Active: 1797050533840@@127.0.0.1@3306


# Backup
docker exec -e PGPASSWORD=postgres -e PGUSER=postgres langfuse-postgres pg_dump langfuse > backup/my_db-$(date +%Y-%m-%d).tar.gz

# RESTORE
docker exec -e PGPASSWORD=postgres -e PGUSER=postgres langfuse-postgres pg_dump -U postgres -F t langfuse | gzip > backup/my_db-2026-12-26.tar.gz