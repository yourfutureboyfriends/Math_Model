#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════════
# Macro Research Platform — Start Script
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

echo -e "${BLUE}╔════════════════════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║        Macro Research Platform — Starting Services           ║${NC}"
echo -e "${BLUE}╚════════════════════════════════════════════════════════════════╝${NC}"
echo ""

# Check if .env exists
if [ ! -f .env ]; then
    echo -e "${YELLOW}⚠ .env file not found. Copying from .env.example...${NC}"
    cp .env.example .env
    echo "✓ Created .env file. Please edit it with your API keys before continuing."
    exit 1
fi

# Check if docker is installed
if ! command -v docker &> /dev/null; then
    echo "❌ Docker is not installed. Please install Docker first."
    exit 1
fi

# Resolve Docker Compose v2 (`docker compose`) with fallback to v1 (`docker-compose`)
if docker compose version &> /dev/null; then
    COMPOSE_CMD=(docker compose)
elif command -v docker-compose &> /dev/null; then
    COMPOSE_CMD=(docker-compose)
else
    echo "❌ Docker Compose is not installed. Please install Docker Compose first."
    exit 1
fi

# Build and start services
echo "🔨 Building containers..."
"${COMPOSE_CMD[@]}" build api frontend

echo "🚀 Starting services..."
"${COMPOSE_CMD[@]}" up -d

echo ""
echo "⏳ Waiting for health checks..."
sleep 10

echo ""
echo "🔍 Checking service health..."

# Check API health
if curl -fsS http://localhost:8000/health > /dev/null 2>&1; then
    echo -e "${GREEN}✓ API is healthy${NC}"
    HEALTH_STATUS=$(curl -s http://localhost:8000/health | python3 -m json.tool 2>/dev/null || echo "Health check response received")
    echo "$HEALTH_STATUS"
else
    echo -e "${YELLOW}⚠ API health check pending (may need more time)${NC}"
fi

# Check frontend
if curl -fsS http://localhost:3000 > /dev/null 2>&1; then
    echo -e "${GREEN}✓ Frontend is responding${NC}"
else
    echo -e "${YELLOW}⚠ Frontend may still be starting${NC}"
fi

echo ""
echo -e "${GREEN}╔════════════════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║  Platform running successfully!                              ║${NC}"
echo -e "${GREEN}║  • Frontend: http://localhost:3000                           ║${NC}"
echo -e "${GREEN}║  • API:      http://localhost:8000                           ║${NC}"
echo -e "${GREEN}║  • Swagger:  http://localhost:8000/docs                      ║${NC}"
echo -e "${GREEN}╚════════════════════════════════════════════════════════════════╝${NC}"
echo ""
echo "Useful commands:"
echo "  make logs     - View live logs"
echo "  make status   - Check health"
echo "  make shell    - Access backend shell"
echo "  make stop     - Stop the platform"
