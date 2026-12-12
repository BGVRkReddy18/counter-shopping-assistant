import os
import tempfile
from pathlib import Path

import pytest

# Point the app at a throwaway database before anything imports settings.
_tmp = Path(tempfile.mkdtemp(prefix="counter-test-"))
os.environ["DB_PATH"] = str(_tmp / "store.sqlite")
os.environ["CHECKPOINT_PATH"] = str(_tmp / "checkpoints.sqlite")
os.environ["USE_EMBEDDINGS"] = "false"  # BM25-only keeps tests fast and offline


@pytest.fixture(autouse=True)
def fresh_store():
    from app.retrieval import product_index
    from scripts.seed import main as seed

    seed()
    product_index.cache_clear()
    yield
