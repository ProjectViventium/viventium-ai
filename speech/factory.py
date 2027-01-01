"""Ears and mouth. The active profile (profiles/*.env) picks the providers.

Cloud providers talk over an HTTP session that LiveKit gives only inside a call; outside one (Telegram
voice notes) the caller passes its own."""
import asyncio
import functools
import os
import tempfile
import wave
from pathlib import Path

import aiohttp
import openai as openai_sdk
from livekit.agents import APIConnectionError, APIStatusError, APITimeoutError, tokenize, utils
from livekit.agents import tts as lk_tts
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS
from livekit.plugins import assemblyai, openai, xai

from core import key_models
from core.plans import KEYS, PLANS

KEY_OF = {"xai": "XAI_API_KEY", "openai": "OPENAI_API_KEY"}  # (an online voice and the key it needs)


def vocabulary() -> list[str]:
    """His own words for her ears to know (STT_VOCABULARY: names, places, comma-separated), given to the chosen engine
    its own way: Whisper as its prompt, AssemblyAI as its key terms. None unless he gives them; never a replacement of
    what was heard after the fact ("optional user-authorized vocabulary uses the selected engine's native
    support")."""
    return [word.strip() for word in os.environ.get("STT_VOCABULARY", "").split(",") if word.strip()]


def stt(http_session=None):
    provider = os.environ.get("STT", "whisper_local")
    words = vocabulary()
    if provider in ("whisper_local", "mac_local"):
        return local_hearing(words if provider == "whisper_local" else [])
    if provider == "assemblyai":  # streaming only; ASSEMBLYAI_API_KEY
        return assemblyai.STT(http_session=http_session, language_detection=True,
                              **({"model": os.environ["STT_MODEL"]} if os.environ.get("STT_MODEL") else {}),
                              **({"keyterms_prompt": words} if words else {}))
    # a connected plan's own sign-in, or a key where nobody picked a hearing, with this Mac's own behind it (STT_URL)
    if provider in PLANS or provider in KEYS and os.environ.get("STT_AUTO") == "1" and os.environ.get("STT_URL"):
        from core.plan_hearing import hearing
        return hearing(provider, words)
    if provider == "xai":
        from core.grok_hearing import Direct
        return Direct(http_session=http_session, language=os.environ.get("STT_LANGUAGE", ""))
    if provider == "openai":
        return _KeySTT(model=key_models.now("gpt-transcribe"), language=os.environ.get("STT_LANGUAGE", ""))
    raise ValueError(f"Unknown STT provider: {provider}")


def local_hearing(words):
    # whisper-server defaults to English if the field is absent, even when it is the backup.
    return _LocalSTT(base_url=os.environ["STT_URL"], api_key="local", model="whisper-1",
                     language=os.environ.get("STT_LANGUAGE") or "auto",
                     **({"prompt": "Names and words that may come up: " + ", ".join(words) + "."} if words else {}))


class _LocalSTT(openai.STT):
    """A local server may echo the automatic setting instead of reporting a language."""

    async def _recognize_impl(self, buffer, **asked):
        from livekit.agents import LanguageCode
        event = await super()._recognize_impl(buffer, **asked)
        if event.alternatives and (line := event.alternatives[0]).text:
            if not line.language or line.language == "auto":
                from core.speaking import language_of
                line.language = LanguageCode(language_of(line.text))
                if line.language:
                    self.last_language = line.language
        return event


class _KeySTT(openai.STT):
    """OpenAI's hearing with a key: its model, that one's follower, or the one before it (core/key_models.py)."""

    async def _recognize_impl(self, buffer, **asked):
        async def by(model, limit):
            self.update_options(model=model)
            try:
                async with asyncio.timeout(limit):
                    return await super(_KeySTT, self)._recognize_impl(buffer, **asked)
            except TimeoutError:
                raise APITimeoutError() from None
        return await key_models.heard("gpt-transcribe", by, utils.audio.calculate_audio_duration(buffer))


class _Streamed(openai.tts.ChunkedStream):
    """One sentence from the local voice server as it renders (stream: true, raw PCM chunks), instead of
    after the whole sentence: her first words start sooner (main Viventium streams)."""

    async def _run(self, output_emitter) -> None:
        import httpx2 as httpx
        from livekit.agents import APIConnectionError, APIStatusError
        try:
            async with self._tts._client.audio.speech.with_streaming_response.create(
                    input=self.input_text, model=self._opts.model, voice=self._opts.voice, response_format="pcm",
                    speed=self._opts.speed, extra_body={"stream": True, "streaming_interval": STREAM_SECONDS},
                    timeout=httpx.Timeout(30, connect=self._conn_options.timeout)) as stream:
                output_emitter.initialize(request_id=stream.request_id or "", sample_rate=self._tts.sample_rate,
                                          num_channels=1, mime_type="audio/pcm")
                async for chunk in stream.iter_bytes():
                    output_emitter.push(chunk)
                output_emitter.flush()
        except openai_sdk.APIStatusError as e:
            raise APIStatusError(e.message, status_code=e.status_code, request_id=e.request_id, body=e.body) from None
        except Exception as e:
            raise APIConnectionError() from e


class _StreamedTTS(openai.TTS):
    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        text = _local_text(self, text)
        return _Streamed(tts=self, input_text=text, conn_options=conn_options)


def _local_text(engine, text):
    from speech.sounds import native_text
    name = engine._opts.model.rstrip("/").split("/")[-1] + "-" + engine._opts.voice
    return native_text(text, name)


class _LocalTTS(openai.TTS):
    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return super().synthesize(_local_text(self, text), conn_options=conn_options)


class _AlloyTTS(openai.TTS):
    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        from speech.delivery import Header, instructions
        if "[[" in text:
            from speech.mac_commands import clean
            text = clean(text, allow=False)
        stream = super().synthesize(text, conn_options=conn_options)
        # LiveKit gives each ChunkedStream its own options snapshot, including for retries.
        direction = instructions.get()
        stream._opts.instructions = (direction.direction if isinstance(direction, Header) else direction) or None
        return stream


STREAM_SECONDS = float(os.environ.get("TTS_STREAM_SECONDS", "1.0"))  # audio per streamed chunk


class _LightSpeech(lk_tts.TTS):
    def __init__(self, provider, voice, http_session):
        super().__init__(capabilities=lk_tts.TTSCapabilities(streaming=False), sample_rate=24000, num_channels=1)
        self._provider = self._speaks = provider
        self._english = None
        self.waits = True  # (for the files of the voice every Mac has, core/speaking.py: as the first voice of a talk, once)
        self.voice = voice
        self.http_session = http_session

    @property
    def provider(self) -> str:  # (the one that speaks: another language than English is the macOS voice's, below)
        return self._speaks

    def prewarm(self) -> None:
        if self._provider == "phonon":
            from core import speaking
            speaking.warm()

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        if self._provider in ("mac_say", "phonon"):  # (no sound tags and no delivery commands: plain words)
            from speech.sounds import native_text
            text = native_text(text, "phonon" if self._provider == "phonon" else "mac-speech")
            if self._provider == "phonon":
                from core import speaking
                self._english = speaking.english(text, self._english)
                self._speaks = self._provider if self._english else "mac_say"
        elif "[[" in text:
            from speech.mac_commands import clean
            text = clean(text, allow=False)
        return _LightSpeechChunk(self._speaks, tts=self, input_text=text, conn_options=conn_options)


class _LightSpeechChunk(lk_tts.ChunkedStream):
    def __init__(self, provider, **given):  # (each sentence keeps its own)
        self._provider = provider
        super().__init__(**given)

    async def _run(self, output_emitter):
        request = utils.shortuuid()
        output_emitter.initialize(request_id=request, sample_rate=24000, num_channels=1, mime_type="audio/pcm")
        if self._provider == "mac_say":
            output_emitter.push(await asyncio.to_thread(_say, self.input_text))
            return
        if self._provider == "phonon":
            from core import speaking
            try:
                async for sound in speaking.say(self.input_text, voice=self._tts.voice, timeout=self._conn_options.timeout, wait=self._tts.waits):
                    output_emitter.push(sound)
            except speaking.Unavailable as stopped:
                self._tts.waits = False
                raise APIConnectionError("The voice on this Mac is unavailable", retryable=stopped.again) from None
            return
        from core import grok_sign_in
        from core.speaking import language_of
        from speech.live import read
        from settings.runtime import own_is_off
        try:
            voice = await asyncio.to_thread(read, ("KEYS_OFF",))
            if own_is_off(grok_sign_in.NEEDS) or grok_sign_in.NEEDS in (voice or {}).get("KEYS_OFF", "").split():
                raise grok_sign_in.NotSignedIn()
            token = await asyncio.to_thread(grok_sign_in.token)
            if own_is_off(grok_sign_in.NEEDS):
                raise grok_sign_in.NotSignedIn()
            session = self._tts.http_session or utils.http_context.http_session()
            language = language_of(self.input_text)
            async with session.post(
                grok_sign_in.api_url() + "/tts",
                headers={"Authorization": f"Bearer {token}", "User-Agent": grok_sign_in.UA},
                json={"text": self.input_text, "voice_id": self._tts.voice or "eve",
                      "language": "auto" if language and language != "en" else "en",
                      "output_format": {"codec": "pcm", "sample_rate": 24000}},
                allow_redirects=False, timeout=aiohttp.ClientTimeout(total=self._conn_options.timeout),
            ) as response:
                if response.status != 200:
                    raise APIStatusError("Grok speech is unavailable", status_code=response.status, request_id=request)
                async for chunk in response.content.iter_chunked(8192):
                    output_emitter.push(chunk)
        except (grok_sign_in.NotSignedIn, grok_sign_in.Unavailable, aiohttp.ClientError, TimeoutError):
            raise APIConnectionError("Grok speech is unavailable") from None


@functools.cache
def _mac_voices():
    """Installed voices only. Prefer the standard voice over character voices for each language."""
    import subprocess
    voices = {}
    for row in subprocess.check_output(["/usr/bin/say", "-v", "?"], text=True, timeout=3).splitlines():
        name, _, locale = row.partition("#")[0].strip().rpartition(" ")
        name = name.strip()
        if name and "_" in locale and "(" not in name:
            voices.setdefault(locale.partition("_")[0], name)
    return voices


def _say(text):
    import subprocess
    from core.speaking import language_of
    from speech.mac_commands import clean
    text = clean(text, allow=os.environ.get("TTS") == "mac_say")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "speech.wav"
        try:
            language = language_of(clean(text, allow=False))
            voice = _mac_voices().get(language) if language and language != "en" else None
            subprocess.run(["/usr/bin/say", *(["-v", voice] if voice else []), "-o", str(path), "--data-format=LEI16@24000", "-f", "-"],
                           input=text, text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12, check=True)
            with wave.open(str(path), "rb") as audio:
                if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 24000):
                    return audio.readframes(audio.getnframes())
        except (OSError, ValueError, wave.Error, subprocess.SubprocessError):
            pass
    raise APIConnectionError("The macOS voice is unavailable")


def tts(http_session=None):
    """Her voice. With TTS_FALLBACK set, a second voice takes over when the first cannot be reached (LiveKit's
    FallbackAdapter: it keeps trying the first in the background and returns to it). A declared choice in the
    profile. During local voice preparation, use its declared backup or the existing macOS voice."""
    from speech.selection import apply
    apply()
    first, backup = os.environ.get("TTS", "mlx_local"), os.environ.get("TTS_FALLBACK", "")
    if first in ("xai", "xai_plan") and os.environ.get("SMALL_MAC_TIER") in ("8", "16") and backup == "mlx_local":
        backup = "mac_say"  # these profiles do not budget for the local voice model
    from core.downloads import voice_status
    if first in ("xai", "xai_plan") and backup == "mac_say" and os.environ.get("SMALL_MAC_TIER") not in ("8", "16") \
            and voice_status() == "ready":
        backup = "mlx_local"
    if voice_status() in ("preparing", "downloading", "failed"):
        # No connection timeout before the backup while the local files are unavailable.
        if first == "mlx_local":
            return _chain(_backups(backup if backup and backup != "mlx_local" else "mac_say", http_session))
        backup = "mac_say" if backup == "mlx_local" else backup
    if first == "small_auto":
        first = "xai" if os.environ.get("XAI_API_KEY") else "openai" if os.environ.get("OPENAI_API_KEY") else "phonon"
        backup = "mac_say"
    if not backup or backup == first:
        return _voice(first, http_session, os.environ.get("TTS_VOICE"))
    if not os.environ.get("TTS_THROUGH") and (key := KEY_OF.get(first)) and not os.environ.get(key):  # (its key off or missing: not built at all, its backup
        return _chain(_backups(backup, http_session))  # speaks, as her mind's: brain/queen.py)
    return _chain([_voice(first, http_session, os.environ.get("TTS_VOICE")), *_backups(backup, http_session, first)])


def _chain(voices: list):
    for voice in voices[1:]:
        voice.waits = False
    return lk_tts.FallbackAdapter(voices, max_retry_per_tts=1) if len(voices) > 1 else voices[0]


def _backups(name, http_session, first=None) -> list:
    """The voices behind the first one. The macOS voice stands behind the one every Mac has (core/speaking.py), never
    before it: it is heard only where that one's files could not be fetched, or when it fails."""
    names = ["phonon", name] if name == "mac_say" else [name]
    return [_voice(one, http_session, os.environ.get("TTS_FALLBACK_VOICE")) for one in names if one != first]


def _voice(provider: str, http_session, name: str | None):
    if provider == "phonon":
        from core import phonon_voices
        name = phonon_voices.picked(name)
        phonon_voices.prepare(name)
    if provider in ("xai_plan", "mac_say", "phonon"):
        return _LightSpeech(provider, name, http_session)
    if provider in PLANS:  # another connected plan's voice (core/realtime_voice.py says which it speaks for)
        from core.realtime_voice import Voice
        return Voice(provider, name, http_session)
    if provider == "openai":  # OpenAI's voice with a key, and the one before it behind it (core/key_models.py)
        from core.realtime_voice import MODELS, Voice
        return Voice(provider, name, http_session, before=lambda: _AlloyTTS(
            model=key_models.BEFORE[MODELS[provider]], voice=name or "alloy", response_format="wav"))
    if provider == "mlx_local":  # mlx-audio's OpenAI-compatible server (speech/tts): Ming, Chatterbox, …
        voice = _StreamedTTS if os.environ.get("TTS_STREAM") == "1" else _LocalTTS
        return voice(base_url=os.environ.get("TTS_URL", "http://127.0.0.1:8940/v1"), api_key="local",
                     model=os.environ.get("TTS_MODEL", "mlx-community/chatterbox-turbo-8bit"),
                     voice=name or "default", response_format="wav")
    if provider == "xai" and os.environ.get("TTS_THROUGH") == "openrouter":  # (the same voice, by their credit there)
        from core.openrouter_voice import Voice
        return Voice(name, http_session)
    if provider == "xai":  # XAI_API_KEY. Its default word tokenizer drops the spaces between words, so they can
        # run together; main Viventium keeps them (retain_format), as here. TTS_OPTIMIZE_LATENCY: xAI's own streaming
        # latency level (LiveKit's optimize_streaming_latency), left to xAI unless a measured run sets it.
        level = os.environ.get("TTS_OPTIMIZE_LATENCY", "")
        return xai.TTS(voice=name or "eve", http_session=http_session,
                       tokenizer=tokenize.basic.WordTokenizer(ignore_punctuation=False, retain_format=True),
                       **({"optimize_streaming_latency": int(level)} if level.strip().isdigit() else {}))
    raise ValueError(f"Unknown TTS provider: {provider}")
