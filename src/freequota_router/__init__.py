"""freequota-router: one OpenAI-compatible endpoint, many free-tier providers."""

from .router import Provider, QuotaRouter, RouterError, default_providers

__all__ = ["Provider", "QuotaRouter", "RouterError", "default_providers"]
__version__ = "0.1.0"
