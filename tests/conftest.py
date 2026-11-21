import os

# Pin everything tests depend on. Values are set (not removed) so a developer's .env, which the
# apps load with python-dotenv (never overriding existing variables), cannot leak into tests.
os.environ.update({
    "MOCK_RAIL_DELAY_MS": "0",
    "SAAKSHI_DISABLE_LLM": "1",
    "SIGNING_KEY_PATH": ".data/test_signing_key.pem",
    "SAAKSHI_API_TOKEN": "",
    "MCP_AUTH_TOKEN": "",
    "PAYMENT_RAIL": "mock",
    "STORE": "memory",
    "SIGNER": "local",
    "ANALYTICS": "",
    "MOCK_UPI_AUTH": "",
    "GEMINI_MODEL": "",
    "AGENT_MODEL": "",
    "SAAKSHI_RATE_LIMIT_PER_MIN": "0",
    "SAAKSHI_REVIEW_TOKEN": "",
    "MODEL_ARMOR_TEMPLATE": "",
    "AP2_TRUSTED_ISSUERS": "",
})
