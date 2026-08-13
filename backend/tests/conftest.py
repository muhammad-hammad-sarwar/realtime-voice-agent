import asyncio
import pytest

@pytest.fixture
def run():
    def _run(awaitable):
        return asyncio.run(awaitable)
    return _run
