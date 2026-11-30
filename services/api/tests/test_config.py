import pytest
from pydantic import ValidationError

from app.config import Settings


def test_database_url_is_required_and_remote_hosts_are_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="postgresql://user:private@remote.example/db")


def test_enabled_tracing_requires_a_local_key_without_echoing_it():
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url="postgresql://user:private@localhost/db", langsmith_enabled=True)
    assert "private" not in str(error.value)


def test_research_topic_is_configurable():
    config = Settings(_env_file=None, database_url="postgresql://u:p@localhost/db", research_gene="OTHER-GENE", research_disease="another phenotype")
    assert config.research_gene == "OTHER-GENE"
    assert config.research_disease == "another phenotype"


@pytest.mark.parametrize('value',[None,'',' ','\t\n'])
def test_optional_dense_index_omitted_or_blank_reaches_unconfigured_state(value):
    kwargs={} if value is None else {'pinecone_index_name':value}
    settings=Settings(_env_file=None,database_url='postgresql://localhost/illustrative',**kwargs)
    assert settings.pinecone_index_name is None


@pytest.mark.parametrize('value',['illustrative','illustrative-index-1'])
def test_optional_dense_index_accepts_safe_names(value):
    assert Settings(_env_file=None,database_url='postgresql://localhost/illustrative',pinecone_index_name=value).pinecone_index_name==value


@pytest.mark.parametrize('value',['https://example.com','UPPERCASE','invalid_name','-prefix',' space '])
def test_optional_dense_index_rejects_nonblank_bad_names(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None,database_url='postgresql://localhost/illustrative',pinecone_index_name=value)


@pytest.mark.parametrize('name',['openai_api_key','pinecone_api_key'])
@pytest.mark.parametrize('value',['',' ','\t\n'])
def test_blank_dense_provider_keys_are_missing(name,value):
    settings=Settings(_env_file=None,database_url='postgresql://localhost/illustrative',**{name:value})
    assert getattr(settings,name) is None


def test_embedding_dimensions_canonical_environment_string_is_supported(monkeypatch):
    monkeypatch.setenv('EMBEDDING_DIMENSIONS','1536')
    settings=Settings(_env_file=None,database_url='postgresql://localhost/illustrative',langsmith_enabled=False)
    assert settings.embedding_dimensions==1536 and type(settings.embedding_dimensions) is int


@pytest.mark.parametrize('value',['01536','1536 ','1537','true',True,False,1536.0])
def test_embedding_dimensions_rejects_noncanonical_or_boolean_values(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None,database_url='postgresql://localhost/illustrative',embedding_dimensions=value)


def test_example_like_temporary_dotenv_reaches_unconfigured_dense_setup(tmp_path,monkeypatch):
    for key in ('OPENAI_API_KEY','PINECONE_API_KEY','PINECONE_INDEX_NAME','EMBEDDING_DIMENSIONS','EMBEDDING_MODEL'):
        monkeypatch.delenv(key,raising=False)
    env=tmp_path/'illustrative.env'
    env.write_text('DATABASE_URL=postgresql://localhost/illustrative\nLANGSMITH_ENABLED=false\nOPENAI_API_KEY=\nPINECONE_API_KEY=\nPINECONE_INDEX_NAME=\nEMBEDDING_MODEL=text-embedding-3-small\nEMBEDDING_DIMENSIONS=1536\n')
    settings=Settings(_env_file=env)
    assert settings.embedding_dimensions==1536 and settings.embedding_model=='text-embedding-3-small'
    assert settings.pinecone_index_name is None and settings.openai_api_key is None and settings.pinecone_api_key is None
