"""One image, four Cloud Run services. SERVICE picks which app this container runs.

SERVICE=api | mcp | mock-upi | agents     (PORT is set by Cloud Run)
"""

from __future__ import annotations

import os

import uvicorn

APPS = {
    "api": "saakshi.api.main:app",
    "mcp": "demo.mcp_server.server:app",
    "mock-upi": "saakshi.rails.mock_upi:app",
    "agents": "demo.agents.service:app",
}


def main() -> None:
    service = os.environ.get("SERVICE", "api")
    if service not in APPS:
        raise SystemExit(f"SERVICE must be one of {sorted(APPS)}, got {service!r}")
    uvicorn.run(APPS[service], host="0.0.0.0", port=int(os.environ.get("PORT", "8080")),
                proxy_headers=True, forwarded_allow_ips="*", log_level=os.environ.get("LOG_LEVEL", "info"))


if __name__ == "__main__":
    main()
