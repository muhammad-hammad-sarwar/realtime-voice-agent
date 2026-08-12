from __future__ import annotations
from collections.abc import AsyncIterator
from groq import AsyncGroq

SYSTEM_PROMPT = "You are a helpful voice assistant. Use clear, natural, punctuation-friendly prose for text-to-speech."

class GroqProvider:
    def __init__(self, client: AsyncGroq, model: str = "llama-3.3-70b-versatile") -> None:
        self.client, self.model = client, model

    async def stream(self, utterance: str) -> AsyncIterator[str]:
        response = await self.client.chat.completions.create(
            model=self.model, messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": utterance}],
            temperature=.5, max_completion_tokens=200, stream=True,
        )
        try:
            async for chunk in response:
                content = chunk.choices[0].delta.content if chunk.choices else None
                if content:
                    yield content
        finally:
            aclose = getattr(response, "aclose", None)
            if aclose:
                await aclose()
