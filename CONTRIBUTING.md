# Contributing

Issues and pull requests are welcome.

- Keep the zero-dependency rule: standard library only.
- Add a test for behaviour changes (`tests/test_router.py`).
- Provider presets must use the provider's official OpenAI-compatible
  endpoint and a model that is actually on its free tier at the time of
  the PR. Link the provider page that proves it.
- Never commit API keys. Keys come from environment variables only.
