import pytest


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    """Every test gets its own empty data folder, so none can ever write to the user's real one."""
    monkeypatch.setenv("MONEYFLOW_HOME", str(tmp_path))
    from moneyflow import db
    db.close()
    yield
    db.close()
