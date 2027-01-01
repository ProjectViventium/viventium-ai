"""OpenAI's speech to text, asked with the ChatGPT sign-in of the Mac's own Codex (core/plan_hearing.py ENGINES).

Whole sentences, cut by this Mac's voice filter, as her ears work with an OpenAI key. The address is the one Codex
asks for its dictation, and it takes one part named `file`, nothing else (openai/codex c958862a
codex-rs/backend-client/src/client.rs:537-571, Apache-2.0), with the workspace the grant names as a header
(openonion/connectonion b3d24c14 connectonion/audio_asr.py:137-200, Apache-2.0). It is asked under this app's own
name, never another program's.

OpenAI's public address (api.openai.com/v1/audio/transcriptions) is for an API account with a key of its own
(speech/factory.py), so it is not asked here.
"""
from __future__ import annotations

import aiohttp
from livekit.agents import APIConnectionError, APIStatusError
from livekit.agents import stt as lk

from core import codex_grant
from core.plan_hearing import Engine

ADDRESS = "https://chatgpt.com/backend-api/transcribe"


def address() -> str:
    return codex_grant.stand_in("CHATGPT_TRANSCRIBE_URL") or ADDRESS


async def _why(answer: aiohttp.ClientResponse) -> dict:
    """What kind of refusal it is, in their own names (`code`, `type`): never their sentence, which may name the account.
    A page put in front of the address instead of an answer (their bot check) is named as a page."""
    try:
        said = await answer.json(content_type=None)
        error = said.get("error") if isinstance(said.get("error"), dict) else said
        return {key: str(error[key])[:80] for key in ("code", "type") if isinstance(error.get(key), str)}
    except (ValueError, AttributeError, aiohttp.ClientError):
        return {"page": answer.headers.get("cf-mitigated") or answer.content_type}


async def recording(grant: str, sound: bytes, language: str, words: list[str]) -> lk.SpeechEvent:
    """The words of one recording (a WAV file). A refusal is LiveKit's error with its status."""
    form = aiohttp.FormData()
    form.add_field("file", sound, filename="audio.wav", content_type="audio/wav")
    workspace = codex_grant.account(grant)
    headers = {**codex_grant.headers(grant), **({"ChatGPT-Account-Id": workspace} if workspace else {})}
    async with aiohttp.ClientSession() as session, session.post(address(), data=form, headers=headers,
                                                                allow_redirects=False) as answer:
        if answer.status != 200:
            why = await _why(answer)
            if "page" in why:  # (never answered, never got round: somebody else hears, and the account is not blamed)
                raise APIConnectionError("ChatGPT put a page in front of its hearing")
            from core import facts
            error = APIStatusError("ChatGPT did not take this recording", status_code=answer.status, body=why)
            facts.http_error(error)
            raise error
        try:
            text = (await answer.json(content_type=None))["text"]
        except (ValueError, KeyError, TypeError):
            text = None
        if not isinstance(text, str):
            raise APIConnectionError("ChatGPT answered without words")
        return lk.SpeechEvent(type=lk.SpeechEventType.FINAL_TRANSCRIPT,
                              alternatives=[lk.SpeechData(language=language, text=text.strip())])


ENGINE = Engine(recording=recording)  # (no line of its own: LiveKit cuts a conversation into recordings)
