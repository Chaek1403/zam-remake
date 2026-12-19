"""Common provider contract. Implementations normalize responses to Chat Completions."""
from typing import Protocol


class Provider(Protocol):
    async def models(self) -> list[str]: ...
    async def complete(self, body: dict, task: str = "chat") -> dict: ...
