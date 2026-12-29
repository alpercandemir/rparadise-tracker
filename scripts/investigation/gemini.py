"""Stateless GenerateContent. Import and construct the SDK only after admission."""

import json
import os
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from pathlib import Path

from recovery.advisory import HISTORY, LOCAL, POOL, TOOLS, UNKNOWN

SUBMIT = "submit_assessment"
LABELS = (POOL, HISTORY, LOCAL, UNKNOWN)
INSTRUCTIONS = """Investigate a playback gap. Choose exactly one allowed function per turn.
Use only this case's evidence. First discriminate collector failure from history or missing
instrumentation. A healthy scrape, stale polls across three mixes and failures need overlapping
persistence and connection timeouts for pool_pressure. history_impaired needs fresh polls,
throttling and incomplete coverage. localized_conflict needs an identity conflict and two
healthy peers. Missing values are unknown. A scrape gap cannot prove an outage. Reconsider
on contradiction. Submit insufficient_evidence when uncertain. Cite only the two required tools' evidence IDs for a diagnosis.
For insufficient_evidence cite relevant observations only."""
DECLARATIONS = [dict(name=name, description=description) for name, description in TOOLS.items()] + [
    dict(
        name=SUBMIT,
        description="Finish with one diagnosis and its evidence handles.",
        parameters={
            "type": "object",
            "required": ["cause", "citations"],
            "properties": {
                "cause": {"type": "string", "enum": list(LABELS)},
                "citations": {"type": "array", "items": {"type": "string"}},
            },
        },
    )
]


class Denied(Exception):
    pass


class Transient(Exception):
    pass


def credentials():
    file = os.getenv("GEMINI_API_KEY_FILE")
    key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL", "")
    if (file is None) == (key is None) or not re.fullmatch(r"gemini-[a-z0-9.-]{1,60}", model):
        raise ValueError("configuration")
    if file is not None:
        path = Path(file)
        if not path.is_file() or path.stat().st_size > 4096:
            raise ValueError("configuration")
        key = path.read_text().strip()
    if not key or len(key) > 4096 or not key.isprintable() or " " in key:
        raise ValueError("configuration")
    return key, model


def retry_delay(error):
    headers = getattr(getattr(error, "response", None), "headers", {})
    value = headers.get("retry-after", "1")
    try:
        return max(1, int(value))
    except ValueError:
        try:
            return max(1, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError):
            return 60


def cost(model, usage):
    """Integer nano-USD only for fully accounted, uncached text usage."""
    if model != os.getenv("INVESTIGATION_PRICE_MODEL"):
        return
    try:
        prompt = usage.prompt_token_count
        output = usage.candidates_token_count + (usage.thoughts_token_count or 0)
        if (
            usage.cached_content_token_count
            or prompt + output != usage.total_token_count
            or min(prompt, output) < 0
        ):
            return
        rates = [
            Decimal(os.environ["INVESTIGATION_" + side + "_USD_PER_MILLION"])
            for side in ("INPUT", "OUTPUT")
        ]
        if all(r.is_finite() and 0 < r <= 10000 for r in rates):
            return round((prompt * rates[0] + output * rates[1]) * 1000)
    except (InvalidOperation, KeyError, TypeError, ValueError, OverflowError):
        return


class Gemini:
    name = "gemini"

    def __init__(self, reserve, usage, transport=None):
        key, self.model = credentials()
        import httpx
        from google import genai
        from google.genai import types

        self.types, self.usage = types, usage
        self.history = []
        self.attempt = None
        self.pending = None
        endpoint = "https://generativelanguage.googleapis.com"
        target = f"{endpoint}/v1beta/models/{self.model}:generateContent"

        def before(request):
            # Fail closed on SDK probes, changed endpoints, oversized inputs or hidden retries.
            if (
                self.attempt is not None
                or request.method != "POST"
                or str(request.url) != target
                or len(request.content) > 32768
                or request.headers.get("x-goog-api-key") != key
            ):
                raise ValueError("unexpected transport")
            self.attempt = reserve(self.model)

        self.http = httpx.Client(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            event_hooks={"request": [before]},
            timeout=8,
        )
        self.client = genai.Client(
            api_key=key,
            vertexai=False,
            http_options=types.HttpOptions(
                api_version="v1beta",
                base_url=endpoint,
                httpx_client=self.http,
                timeout=8000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def close(self):
        self.client.close()
        self.http.close()

    def step(self, summary, evidence, allowed):
        import httpx
        from google.genai import errors

        types = self.types
        if not self.history:
            self.history.append(
                types.Content(
                    role="user",
                    parts=[types.Part(text=json.dumps(dict(summary=summary, resumed=evidence)))],
                )
            )
        elif self.pending:
            call = self.pending
            self.history.append(
                types.Content(
                    role="user",
                    parts=[
                        types.Part(
                            function_response=types.FunctionResponse(
                                name=call.name, id=call.id, response=evidence[-1]
                            )
                        )
                    ],
                )
            )
            self.pending = None
        config = types.GenerateContentConfig(
            system_instruction=INSTRUCTIONS,
            max_output_tokens=1024,
            candidate_count=1,
            tools=[types.Tool(function_declarations=DECLARATIONS)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode="ANY", allowed_function_names=allowed
                )
            ),
        )
        self.attempt = None
        try:
            response = self.client.models.generate_content(
                model=self.model, contents=self.history, config=config
            )
        except errors.APIError as error:
            if error.code in (401, 403):
                raise Denied from None
            if error.code in (408, 429, 500, 502, 503, 504):
                raise Transient(retry_delay(error)) from None
            raise ValueError("provider") from None
        except httpx.TransportError:
            raise Transient(1) from None
        if response.usage_metadata:
            self.usage(
                self.attempt,
                response.usage_metadata.total_token_count,
                cost(self.model, response.usage_metadata),
            )
        if response.prompt_feedback and response.prompt_feedback.block_reason:
            raise ValueError("blocked")
        (candidate,) = response.candidates or []
        if candidate.finish_reason != types.FinishReason.STOP or candidate.content.role != "model":
            raise ValueError("incomplete")
        parts = candidate.content.parts
        calls = [p.function_call for p in parts if p.function_call]
        (call,) = calls
        if any(
            set(p.model_dump(exclude_none=True)) - {"function_call", "thought_signature", "thought"}
            or not p.function_call
            and not p.thought_signature
            for p in parts
        ):
            raise ValueError("unexpected part")
        if call.name not in allowed or type(call.args) is not dict:
            raise ValueError("invalid action")
        # Retain the SDK's original signed parts in memory only for this case.
        self.history.append(candidate.content)
        self.pending = call
        return call.name, call.args
