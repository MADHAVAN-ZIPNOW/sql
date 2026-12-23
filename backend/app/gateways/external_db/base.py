"""Types shared by external-database drivers. This package is the ONLY code that talks to customer databases."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Target:
    engine: str  # postgresql | mysql | mssql
    host: str
    port: int
    database: str
    username: str
    password: str = field(repr=False)  # never printed/logged
    ssl_mode: str = "require"
    timeout_seconds: int = 30  # connect timeout
    query_timeout_seconds: int = 30  # statement_timeout / max_execution_time for queries

    def fingerprint(self) -> tuple:
        return (self.engine, self.host, self.port, self.database, self.username, self.password, self.ssl_mode,
                self.timeout_seconds, self.query_timeout_seconds)


@dataclass
class TestResult:
    ok: bool
    latency_ms: int | None = None
    server_version: str | None = None
    error_code: str | None = None
    message: str | None = None
    warnings: list[str] = field(default_factory=list)


ERROR_MESSAGES = {
    "AUTH_FAILED": "Authentication failed. Check the username and password.",
    "DATABASE_NOT_FOUND": "The database does not exist or the user cannot access it.",
    "HOST_UNREACHABLE": "Could not reach the host. Check the host, port and network access.",
    "TIMEOUT": "The connection attempt timed out.",
    "SSL_ERROR": "The SSL/TLS handshake failed. Check the SSL mode.",
    "UNKNOWN": "Could not connect to the database.",
}
