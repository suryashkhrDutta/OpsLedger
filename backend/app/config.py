from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./opsledger.db"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    frontend_origin: str = "http://localhost:5173"
    cors_allowed_origins: str = ""
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    chat_max_message_chars: int = 4000
    chat_history_messages: int = 20
    chat_session_ttl_seconds: int = 3600
    agent_max_tool_rounds: int = 4
    auto_seed_demo_data: bool = False

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        configured = [origin.strip().rstrip("/") for origin in self.cors_allowed_origins.split(",") if origin.strip()]
        if configured:
            return list(dict.fromkeys(configured))
        fallback = self.frontend_origin.strip().rstrip("/")
        origins = [fallback] if fallback else []
        if fallback == "http://localhost:5173":
            origins.append("http://127.0.0.1:5173")
        return list(dict.fromkeys(origins))


settings = Settings()


def groq_configuration_status(config: Settings = settings) -> dict[str, str | bool]:
    """Safe readiness summary; deliberately excludes credential material."""
    return {"configured": bool(config.groq_api_key), "model": config.groq_model.strip(),
            "valid": bool(config.groq_api_key and config.groq_model.strip())}
