import asyncio

from fastapi import Response

from analytics_api.cache import ResponseCache


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


class Source:
    """Counts how often an answer is really built."""

    def __init__(self, status: int = 200) -> None:
        self.built, self.status = 0, status
        self.go = asyncio.Event()
        self.go.set()

    async def __call__(self) -> Response:
        self.built += 1
        body = str(self.built)
        await self.go.wait()
        return Response(body, status_code=self.status)


async def test_answer_is_reused_until_the_data_changes_or_it_is_too_old():
    clock, source = Clock(), Source()
    cache = ResponseCache(60, clock=clock)
    assert (await cache.get("a", source)).body == b"1"
    clock.now = 59
    assert (await cache.get("a", source)).body == b"1"
    cache.clear()
    assert (await cache.get("a", source)).body == b"2"
    clock.now = 119
    assert (await cache.get("a", source)).body == b"3"


async def test_simultaneous_requests_build_the_answer_once():
    source = Source()
    source.go.clear()
    cache = ResponseCache(60)
    requests = [asyncio.create_task(cache.get("a", source)) for _ in range(20)]
    await asyncio.sleep(0)
    source.go.set()
    assert {r.body for r in await asyncio.gather(*requests)} == {b"1"}
    assert source.built == 1 and not cache._pending


async def test_answer_built_from_old_data_is_not_kept():
    source = Source()
    source.go.clear()
    cache = ResponseCache(60)
    request = asyncio.create_task(cache.get("a", source))
    await asyncio.sleep(0)
    cache.clear()  # new data arrives while the answer is being built
    source.go.set()
    await request
    assert (await cache.get("a", source)).body == b"2"


async def test_errors_are_not_kept_and_size_is_limited():
    failing, source = Source(status=500), Source()
    cache = ResponseCache(60, max_entries=2)
    await cache.get("e", failing)
    await cache.get("e", failing)
    assert failing.built == 2
    for key in ("a", "b", "a", "c"):  # b is the one not used for the longest time
        await cache.get(key, source)
    assert list(cache._entries) == ["a", "c"]


async def test_zero_turns_the_cache_off():
    source = Source()
    cache = ResponseCache(60)
    await cache.get("a", source)
    cache.set_max_age(0)
    await cache.get("a", source)
    await cache.get("a", source)
    assert source.built == 3 and not cache._entries
