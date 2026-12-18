"""Vercel 진입점 — MCP 엔드포인트는 /mcp, 내려받기는 /files, 상태 확인은 /health."""
from imagent.mcp_server import http_app

app = http_app()
