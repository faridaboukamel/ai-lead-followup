"""Settings, read from the environment or a .env file."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"
    review_password: str = ""
    webhook_secret: str = ""
    notion_token: str = ""
    notion_data_source_id: str = ""
    database_path: str = "leads.db"

    @property
    def mode(self) -> str:
        return "ai" if self.anthropic_api_key else "demo"


def load_settings() -> Settings:
    load_dotenv()
    # Each setting is the upper-case field name. Empty values keep the default.
    names = Settings.__dataclass_fields__
    values = {name: os.getenv(name.upper(), "").strip() for name in names}
    return Settings(**{name: value for name, value in values.items() if value})
