from pathlib import Path

import pytest

from mrp_app.importing.mapping import MappingProfile

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def profile() -> MappingProfile:
    return MappingProfile.load(ROOT / "mapping_profiles" / "default.json")


@pytest.fixture
def sample_dir() -> Path:
    return ROOT / "sample_data"
