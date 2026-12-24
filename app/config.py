"""Settings that come from the machine: the product name, paths and .env values."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# The only place the product name is written for the app. scripts/common.sh has the one for the scripts.
PRODUCT_NAME = "Lanternkeep"
VERSION = "0.2.0"
REPO = "Azzzooiho/lanternkeep"  # also in packaging/install.sh
DEFAULT_PORT = 5268  # also in scripts/common.sh
USER_AGENT = f"{PRODUCT_NAME}/{VERSION} (homelab monitor)"


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


@dataclass(frozen=True)
class Config:
    data_dir: Path
    host: str = "0.0.0.0"
    port: int = DEFAULT_PORT
    secure_cookie: bool = False
    run_checker: bool = True
    update_dir: Path = Path(f"/var/lib/{PRODUCT_NAME.lower()}-update")          # the update helper writes here, we only read
    update_socket: Path = Path(f"/run/{PRODUCT_NAME.lower()}-update.sock")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def backup_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def key_path(self) -> Path:
        """Encrypts the secrets in the database. Never part of a backup."""
        return self.data_dir / "secret.key"

    @property
    def setup_code_path(self) -> Path:
        return self.data_dir / "setup-code"

    @property
    def project_dir(self) -> Path:
        return self.data_dir / "projects"


def load_config() -> Config:
    """Real environment variables win over the .env file."""
    values = {**read_env_file(Path(os.environ.get("APP_ENV_FILE", ".env"))), **os.environ}

    def flag(name: str) -> bool:
        return values.get(name, "").strip().lower() in {"1", "true", "yes", "on"}

    return Config(
        data_dir=Path(values.get("APP_DATA_DIR") or "data").resolve(),
        host=values.get("APP_HOST") or "0.0.0.0",
        port=int(values.get("APP_PORT") or DEFAULT_PORT),
        secure_cookie=flag("APP_SECURE_COOKIE"),
    )
