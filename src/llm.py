from openai import AsyncOpenAI
from pydantic import BaseModel


async def ask(model: str, instructions: str, data: str, schema: type[BaseModel]) -> BaseModel:
    """One call whose answer must match `schema`. Raises if the model gives no valid answer."""
    # A client per call: each pipeline run has its own event loop, and a client cannot be shared by two
    async with AsyncOpenAI(max_retries=2, timeout=60) as client:
        response = await client.responses.parse(
            model=model,
            instructions=instructions,
            input=data,
            text_format=schema,
            reasoning={"effort": "none"},
            store=False,
        )
    if response.output_parsed is None:
        raise ValueError(f"no usable answer ({response.status})")
    return response.output_parsed
