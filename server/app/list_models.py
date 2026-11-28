"""
Show every model this Groq API key can use.

    python -m app.list_models

Pick one and put it in .env as GROQ_MODEL to change what answers you.
"""
import asyncio

from app.config import assert_config, config
from app.services.groq_service import LLMError, list_models


async def main() -> None:
    assert_config()

    models = await list_models()
    # Widest context window first - that is what matters for a chatbot.
    models.sort(key=lambda m: -(m.get("context_window") or 0))

    print(f"\n{len(models)} model(s) available to this key:\n")
    print(f"  {'MODEL':<45} {'CONTEXT':>9}  {'MAX OUT':>8}")
    print(f"  {'-' * 45} {'-' * 9}  {'-' * 8}")
    for m in models:
        ctx = m.get("context_window") or 0
        out = m.get("max_completion_tokens") or 0
        marker = "  <- current" if m["id"] == config.groq.model else ""
        print(f"  {m['id']:<45} {ctx:>9,}  {out:>8,}{marker}")

    print(f"\nCurrently answering with : {config.groq.model}")
    print(f"Currently summarising with: {config.groq.summary_model}")
    print("\nChange either by setting GROQ_MODEL / SUMMARY_MODEL in .env\n")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (LLMError, RuntimeError) as err:
        raise SystemExit(f"\n{err}")
