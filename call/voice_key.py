"""Her voice's own word on the key it speaks through: the Accounts page once asked the person to
replace a Grok key that worked. Its "refused" was an older chat turn's, and only a chat turn ever wrote or cleared
it (core/accounts up and down, brain/queen.py), while by then only her voice used that key and spoke through it.

Now her voice speaking through a key clears that key's old fault (found before this conversation began), once a
conversation and off its loop (a reply's own metrics: the voice plugin names its provider); a refusal a turn of her
mind's found during this conversation is kept (core/accounts.heard). A voice whose provider refuses its key (401, 403)
is kept as the voice's own fault (by "voice"), so the page still asks for that key, and a later reply that speaks
clears it again. Nothing of speech/ changes: this reads what the voice plugins already report."""
import time
from collections.abc import Callable

from core import accounts

# The voice plugin's own provider name, for each online voice and the key it speaks through (speech/factory.KEY_OF:
# "xai" is xai.TTS, whose provider is "xAI"; "openai" is core/realtime_voice.py's "OpenAI"; her voice on a subscription
# is that plan's own name, a sign-in, not a key).
VOICE_KEYS = {"xAI": "XAI_API_KEY", "OpenAI": "OPENAI_API_KEY", "OpenRouter": "OPENROUTER_API_KEY"}
CREDIT = {"OPENROUTER_API_KEY"}  # (paid ahead there: 402 is its credit used up, kept and said as a limit)


class VoiceKey:
    def __init__(self, submit: Callable[[Callable[[], None]], object], since: float | None = None) -> None:
        self._submit = submit  # (off the call's loop: core/offloop.OrderedIO.submit)
        self._since = time.time() if since is None else since  # (when this conversation began)
        self._cleared: set[str] = set()

    def spoke(self, metrics) -> None:
        """A reply's voice metrics (LiveKit's tts_metrics): its provider spoke through its key, so that key works."""
        metadata = getattr(metrics, "metadata", None)
        key = VOICE_KEYS.get(getattr(metadata, "model_provider", None) or "")
        if not key or key in self._cleared or getattr(metrics, "cancelled", False):
            return
        if not (getattr(metrics, "audio_duration", 0) or 0) > 0:
            return
        self._cleared.add(key)
        self._submit(lambda: accounts.heard(key, self._since))

    def refused(self, key: str, event) -> None:
        """A voice's own error (LiveKit's TTSError): its provider refused the key, or asked for one."""
        status = getattr(getattr(event, "error", None), "status_code", -1)
        failure = accounts.failure_of(status, subscription=key in CREDIT)
        if accounts.kind(failure) not in accounts.NEEDS_CHANGE and not (status == 402 and key in CREDIT):
            return
        self._cleared.discard(key)  # (a reply that speaks later clears it again)
        self._submit(lambda: accounts.down(key, failure, by="voice"))

    def watch(self, voice) -> None:
        """Each online voice of hers (the first and its backup, in LiveKit's FallbackAdapter) that speaks through a key."""
        for one in getattr(voice, "_tts_instances", None) or ([voice] if voice is not None else []):
            if key := VOICE_KEYS.get(getattr(one, "provider", "") or ""):
                one.on("error", lambda event, key=key: self.refused(key, event))
