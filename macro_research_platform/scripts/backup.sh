#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════════
# Macro Research Platform — Backup Script
# ═══════════════════════════════════════════════════════════════════════════════

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_DIR"

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="./backups/$DATE"

echo -e "${BLUE}╔════════════════════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║           Creating Backup — $DATE             ║${NC}"
echo -e "${BLUE}╚════════════════════════════════════════════════════════════════╝${NC}"
echo ""

mkdir -p "$BACKUP_DIR"

# Check if API container is running
if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' | grep -qx "macro-api"; then
    echo "📦 Backing up database from macro-api container..."
    # Create an online WAL-safe SQLite backup inside the container
    docker exec macro-api sqlite3 /app/data/macro_terminal.db ".backup '/tmp/macro_terminal_backup.db'"
    docker cp macro-api:/tmp/macro_terminal_backup.db "$BACKUP_DIR/macro_terminal.db"
    docker exec macro-api rm -f /tmp/macro_terminal_backup.db
    echo -e "${GREEN}✓ Database backed up${NC}"

    echo "📄 Backing up reports..."
    if docker exec macro-api test -d /app/reports/archive; then
        docker cp macro-api:/app/reports/archive "$BACKUP_DIR/reports"
        echo -e "${GREEN}✓ Reports backed up${NC}"
    else
        echo -e "${YELLOW}⚠ No reports archive found in container${NC}"
    fi
else
    echo -e "${YELLOW}⚠ macro-api container not running, attempting local backup...${NC}"
    LOCAL_DB=""
    for candidate in "data/macro_terminal.db" "macro_terminal.db" "database/macro_platform.db"; do
        if [ -f "$candidate" ]; then
            LOCAL_DB="$candidate"
            break
        fi
    done

    if [ -n "$LOCAL_DB" ]; then
        if command -v sqlite3 >/dev/null 2>&1; then
            sqlite3 "$LOCAL_DB" ".backup '$BACKUP_DIR/macro_terminal.db'"
            echo -e "${GREEN}✓ Local database backed up via sqlite3 .backup ($LOCAL_DB)${NC}"
        else
            cp "$LOCAL_DB" "$BACKUP_DIR/macro_terminal.db"
            echo -e "${GREEN}✓ Local database copied ($LOCAL_DB)${NC}"
        fi
    else
        echo -e "${YELLOW}⚠ No local SQLite database found to back up${NC}"
    fi

    if [ -d "reports/archive" ]; then
        cp -R "reports/archive" "$BACKUP_DIR/reports"
        echo -e "${GREEN}✓ Local reports backed up${NC}"
    fi
fi

# Create metadata file
cat > "$BACKUP_DIR/backup_info.txt" << EOF
Macro Research Platform Backup
Generated: $(date)
Hostname: $(hostname)
User: $(whoami)

Contents:
- macro_terminal.db: SQLite database (WAL-safe snapshot)
- reports/: Archived reports (if present)
EOF

echo ""
echo -e "${GREEN}╔════════════════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║  Backup complete!                                            ║${NC}"
echo -e "${GREEN}║  Location: $BACKUP_DIR              ║${NC}"
echo -e "${GREEN}╚════════════════════════════════════════════════════════════════╝${NC}"

# Cleanup old backups (keep last 30 — POSIX/macOS & Linux compatible)
echo ""
echo "🧹 Cleaning up old backups..."
OLD_BACKUPS=$(ls -1dt ./backups/*/ 2>/dev/null | tail -n +31 || true)
if [ -n "$OLD_BACKUPS" ]; then
    echo "$OLD_BACKUPS" | while IFS= read -r dir; do
        [ -n "$dir" ] && rm -rf "$dir"
    done
    echo -e "${GREEN}✓ Kept 30 most recent backups${NC}"
fi

echo ""
echo "Available backups:"
ls -lt ./backups | head -11
