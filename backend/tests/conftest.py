import shutil
import uuid

import pytest

from app.config import PROJECT_ROOT, load_database_settings
from app.database.connection import open_connection
from app.database.queries import execute

OFFICIAL = PROJECT_ROOT / "data" / "official"


@pytest.fixture
def data_copy(tmp_path):
    """A throwaway copy of the official files that a test may modify."""
    target = tmp_path / "data"
    shutil.copytree(OFFICIAL, target)
    return target


@pytest.fixture
def test_db():
    """Create a uniquely named database and drop only that one afterwards."""
    try:
        base = load_database_settings()
        with open_connection(base, use_database=False):
            pass
    except Exception as error:  # noqa: BLE001 (any failure means: skip)
        pytest.skip(f"MySQL not available: {type(error).__name__}")
    name = f"twiggy_genie_test_{uuid.uuid4().hex[:10]}"
    settings = base.model_copy(update={"database": name})
    yield settings
    with open_connection(base, use_database=False) as connection:
        execute(connection, f"DROP DATABASE IF EXISTS `{name}`")  # created by this fixture


@pytest.fixture(scope="module")
def catalog_db():
    """One temporary database per test module, migrated and loaded with the OFFICIAL data.

    Catalogue tests only read, so sharing it keeps the suite fast. Dropped afterwards.
    """
    from app.scripts.dataset import load_dataset
    from app.scripts.import_dataset import import_dataset
    from app.scripts.migrate import migrate

    try:
        base = load_database_settings()
        with open_connection(base, use_database=False):
            pass
    except Exception as error:  # noqa: BLE001 (any failure means: skip)
        pytest.skip(f"MySQL not available: {type(error).__name__}")
    name = f"twiggy_genie_test_{uuid.uuid4().hex[:10]}"
    settings = base.model_copy(update={"database": name})
    migrate(settings)
    result = import_dataset(load_dataset(OFFICIAL, "json"), settings)
    assert result["status"] == "imported", result
    yield settings
    with open_connection(base, use_database=False) as connection:
        execute(connection, f"DROP DATABASE IF EXISTS `{name}`")  # created by this fixture
