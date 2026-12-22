import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from freequota_router import Provider, QuotaRouter, RouterError  # noqa: E402


def provider(name):
    return Provider(
        name=name,
        base_url=f"https://{name}.example/v1",
        model=f"{name}-model",
        api_key="test-key",
        cooldown_seconds=30,
    )


def ok_body(text="hello"):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def test_first_provider_wins():
    calls = []

    def transport(url, payload, headers, timeout):
        calls.append(url)
        return 200, {}, ok_body()

    router = QuotaRouter([provider("a"), provider("b")], transport=transport)
    result = router.chat([{"role": "user", "content": "hi"}])
    assert result["_router"]["provider"] == "a"
    assert len(calls) == 1


def test_rate_limit_falls_back_and_cools_down():
    seen = []

    def transport(url, payload, headers, timeout):
        seen.append(url)
        if "a.example" in url:
            return 429, {"Retry-After": "120"}, {"error": {"message": "slow down"}}
        return 200, {}, ok_body("from b")

    router = QuotaRouter([provider("a"), provider("b")], transport=transport)
    first = router.chat([{"role": "user", "content": "hi"}])
    assert first["_router"]["provider"] == "b"
    assert first["choices"][0]["message"]["content"] == "from b"

    seen.clear()
    second = router.chat([{"role": "user", "content": "hi again"}])
    assert second["_router"]["provider"] == "b"
    assert all("a.example" not in url for url in seen)  # a is cooling down
    status = {row["name"]: row for row in router.status()}
    assert status["a"]["cooldown_remaining_seconds"] > 60  # Retry-After honoured


def test_missing_key_is_skipped():
    no_key = Provider(
        name="nokey",
        base_url="https://nokey.example/v1",
        model="m",
        api_key_env="FREEQUOTA_TEST_MISSING_KEY",
    )

    def transport(url, payload, headers, timeout):
        assert "nokey" not in url
        return 200, {}, ok_body()

    router = QuotaRouter([no_key, provider("b")], transport=transport)
    result = router.chat([{"role": "user", "content": "hi"}])
    assert result["_router"]["provider"] == "b"
    assert result["_router"]["attempts"][0]["skipped"] == "no api key"


def test_non_retryable_error_surfaces_immediately():
    def transport(url, payload, headers, timeout):
        return 401, {}, {"error": {"message": "bad key"}}

    router = QuotaRouter([provider("a"), provider("b")], transport=transport)
    try:
        router.chat([{"role": "user", "content": "hi"}])
        raise AssertionError("expected RouterError")
    except RouterError as exc:
        assert "401" in str(exc)
        assert len(exc.attempts) == 1  # b was not burned


def test_all_exhausted_raises_with_attempts():
    def transport(url, payload, headers, timeout):
        return 503, {}, {"error": {"message": "down"}}

    router = QuotaRouter([provider("a"), provider("b")], transport=transport)
    try:
        router.chat([{"role": "user", "content": "hi"}])
        raise AssertionError("expected RouterError")
    except RouterError as exc:
        assert len(exc.attempts) == 2
