import copy
from pathlib import Path

import pytest
import yaml

from inlay.config import Settings
from inlay.tenants import parse_tenant

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "tests" / "tenants" / "beispiel-werkstatt.yaml"


@pytest.fixture
def raw_tenant() -> dict:
    return copy.deepcopy(yaml.safe_load(EXAMPLE.read_text("utf-8")))


@pytest.fixture
def tenant(raw_tenant):
    return parse_tenant(raw_tenant)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        public_host="inlay.example.de",
        stream_token="geheim-stream",
        admin_token="geheim-admin",
        tenants_dir=ROOT / "tests" / "tenants",
        data_dir=tmp_path,
        telnyx_api_key="KEY",
        anthropic_api_key="",
        soniox_api_key="s",
        elevenlabs_api_key="e",
        elevenlabs_voice_id="v",
    )
