# freequota-router

One OpenAI-compatible endpoint that falls back across **free-tier AI
providers** when quota runs out.

If you build with free tiers — Gemini API, Groq, OpenRouter `:free`,
NVIDIA NIM, Cloudflare Workers AI — you know the pattern: the first
provider hits its daily cap at the worst moment and your script dies.
freequota-router puts them behind a single local endpoint, tries them in
order, and cools a provider down when it answers `429` (honouring
`Retry-After`), so your app keeps working on the next free lane.

- Zero dependencies. Python 3.10+ standard library only.
- OpenAI-compatible: point any client at `http://127.0.0.1:8787/v1`.
- Keys stay in environment variables, never in the config file.
- Local models work too: add Ollama/LM Studio as the last fallback.

## Quick start

```bash
git clone https://github.com/gassatu5-cyber/freequota-router
cd freequota-router
pip install -e .

export GEMINI_API_KEY=...      # any subset works
export GROQ_API_KEY=...
export OPENROUTER_API_KEY=...

freequota-router status        # which providers are configured
freequota-router ask "say hi"  # one prompt through the router
freequota-router serve         # http://127.0.0.1:8787/v1
```

Then use it from any OpenAI client:

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8787/v1", api_key="local")
reply = client.chat.completions.create(
    model="freequota/auto",
    messages=[{"role": "user", "content": "Explain recursion in one line."}],
)
print(reply.choices[0].message.content)
```

Or as a library:

```python
from freequota_router import QuotaRouter, default_providers

router = QuotaRouter(default_providers())
result = router.chat([{"role": "user", "content": "hi"}])
print(result["_router"]["provider"])  # who actually served it
```

## How routing works

1. Providers are tried in the order you list them.
2. A provider with no API key configured is skipped.
3. On `429`/`5xx`/timeout the provider enters cooldown (default 60s, or
   the provider's `Retry-After`) and the next provider is tried.
4. On a non-retryable error (`400`/`401`/`403`) the error is surfaced
   immediately instead of burning every remaining provider.
5. `GET /health` shows each provider's cooldown state.

## Configuration

Defaults cover Gemini, Groq, OpenRouter, NVIDIA, and Cloudflare
(Cloudflare needs `FREEQUOTA_CLOUDFLARE_BASE_URL` set to your account's
AI Gateway/Workers AI OpenAI-compatible URL). Free model catalogues
rotate, so override models with `FREEQUOTA_<PROVIDER>_MODEL` env vars or
bring your own JSON config — see [`examples/config.json`](examples/config.json):

```bash
freequota-router --config examples/config.json serve
```

## Honest limits

- This does not create quota. It only spends the free tiers you already
  have, in a smarter order. Respect each provider's terms: one account
  per person, no key sharing, no multi-account evasion.
- Some free tiers may use your prompts to improve their models. Do not
  send secrets or private source code through a provider whose data terms
  you have not read.
- Streaming is not supported yet. Contributions welcome.

## Development

```bash
python -m pytest tests/ -q   # or: python -m unittest discover -s tests
```

## Licence

MIT. See [LICENSE](LICENSE).
