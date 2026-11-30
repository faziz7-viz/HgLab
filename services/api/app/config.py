from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr
    workspace_id: UUID = UUID("00000000-0000-4000-8000-000000000001")
    research_gene: str = Field(default="HSD17B13", min_length=1, max_length=100)
    research_disease: str = Field(default="metabolic liver disease", min_length=1, max_length=200)
    langsmith_enabled: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = Field(default="human-genetics-evidence-lab-local", pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    external_context_cache_hours: int = Field(default=24, ge=0)
    artifact_dir: Path = ROOT / "data" / "artifacts"
    openai_api_key: SecretStr | None = None
    embedding_model: Literal["text-embedding-3-small"] = "text-embedding-3-small"
    embedding_dimensions: Literal[1536] = 1536
    pinecone_api_key: SecretStr | None = None
    pinecone_index_name: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,44}$")
    neo4j_enabled: bool = False
    neo4j_uri: str = "bolt://127.0.0.1:17687"
    neo4j_username: str = Field(default="neo4j", min_length=1, max_length=80)
    neo4j_password: SecretStr | None = None
    neo4j_database: str = Field(default="neo4j", pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,62}$")
    import_allowed_hosts: str = "www.ebi.ac.uk,pmc.ncbi.nlm.nih.gov,link.springer.com"

    @field_validator("embedding_dimensions", mode="before")
    @classmethod
    def canonical_embedding_dimensions(cls,value):
        if type(value) is str and value=="1536": return 1536
        if type(value) is not int or value!=1536:
            raise ValueError("Embedding dimensions must be 1536")
        return value

    @field_validator("pinecone_index_name", "openai_api_key", "pinecone_api_key", mode="before")
    @classmethod
    def blank_optional_dense_configuration(cls,value):
        raw=value.get_secret_value() if isinstance(value,SecretStr) else value
        return None if isinstance(raw,str) and not raw.strip() else value

    @model_validator(mode="after")
    def validate_local_configuration(self):
        try:
            url = urlsplit(self.database_url.get_secret_value())
            valid = (url.scheme in {"postgresql", "postgres"} and url.hostname in {"localhost", "127.0.0.1", "::1"} and not url.query and not url.fragment and bool(url.path.strip("/")))
            _ = url.port
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("DATABASE_URL must name a loopback PostgreSQL database without query overrides")
        try:
            graph_url = urlsplit(self.neo4j_uri)
            graph_valid = (graph_url.scheme == "bolt" and graph_url.hostname in {"127.0.0.1", "::1"}
                           and graph_url.username is None and graph_url.password is None and not graph_url.path
                           and not graph_url.query and not graph_url.fragment and graph_url.port is not None)
        except ValueError:
            graph_valid = False
        if not graph_valid:
            raise ValueError("NEO4J_URI must use a literal loopback Bolt address")
        if self.neo4j_enabled and (not self.neo4j_password or not self.neo4j_password.get_secret_value().strip()):
            raise ValueError("NEO4J_ENABLED requires a private password")
        if self.langsmith_enabled and (not self.langsmith_api_key or not self.langsmith_api_key.get_secret_value().strip()):
            raise ValueError("LANGSMITH_ENABLED requires a locally configured LANGSMITH_API_KEY")
        return self
