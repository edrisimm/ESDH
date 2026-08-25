from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    fuseki_url: str = "http://fuseki:3030/energy-ds"
    fuseki_user: str = "admin"
    fuseki_password: str = "adminpassword"

    lakefs_url: str = "http://lakefs:8000"
    lakefs_access_key_id: str = "lakefs_access_key"
    lakefs_secret_access_key: str = "lakefs_secret_key"

    # MinIO admin credentials for bucket autoprovision (must match docker-compose MinIO env).
    minio_url: str = "http://minio:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadminpassword"

    cesdm_schema_dir: str = "/app/schemas"
    cesdm_library_yaml: str = "/app/library/default_library.yaml"

    openai_api_key: Optional[str] = None
    llm_base_url: Optional[str] = None   # e.g. "http://ollama:11434/v1" for local Ollama
    llm_model: str = "llama3.1:8b"

    multipart_threshold_mb: int = 50
    scenario_base_dir: str = ""
    max_registry_size: int = 200

    class Config:
        env_file = ".env"
        case_sensitive = False
        extra = "ignore"


settings = Settings()
