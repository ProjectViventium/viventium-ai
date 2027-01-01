"""GifSnap reads follow call/ui/lib/gif-search.ts. Only a chosen animation goes into the inbox."""
import asyncio
import io
import itertools
import json
import math
import os
import re
from contextlib import aclosing

import httpx
from livekit.agents import RunContext, function_tool
from livekit.agents.llm import ToolError, ToolResult, Toolset
from PIL import Image, ImageDraw, ImageFont

from core import attachments
from settings import store

SEARCH = "https://gifsnap.com/api/v1/gifs/search"
MEDIA = r"https://media\.gifsnap\.com/"
UNAVAILABLE = "GIF search is unavailable."
# One line more for the quick check (brain/modes/hands_gate.md) where a GIF can be searched for in the reply itself
# (Queen._check_system). Without it a wished GIF is "making a picture": a Worker drew one, minutes later.
CHECK_WORD = (
    "A GIF for this conversation, found online, is answer too: Viventium AI finds one and sends it itself, right away. Making or "
    "changing a GIF, one from their files or mail, or one for someone else is act, and so is any other work asked in the same breath.")


def enabled():
    return store.remembered().get("gif_replies") is True


async def read(client, url, limit, query=None):
    if not enabled() or os.getenv("NEXT_PUBLIC_GIFSNAP") == "off":
        raise ToolError(UNAVAILABLE)
    params = dict(q=query, page=1, limit=12) if query else None
    mime = "application/json" if query else "image/" + url.rsplit(".", 1)[1].replace("jpg", "jpeg")
    request = httpx.Request("GET", url, params=params, headers={"Accept-Encoding": "identity"})
    async with asyncio.timeout(15), aclosing(await client.send(request, stream=True, follow_redirects=False)) as r:
        if (r.status_code != 200 or r.headers.get("content-type", "").split(";")[0].strip().lower() != mime
                or int(r.headers.get("content-length", 0)) > limit or r.headers.get("content-encoding", "identity") != "identity"):
            raise ToolError(UNAVAILABLE)
        body = bytearray()
        async for chunk in r.aiter_bytes():
            if len(body) + len(chunk) > limit:
                raise ToolError(UNAVAILABLE)
            body.extend(chunk)
        return json.loads(body)["data"] if query else bytes(body)


def hits(page, seen):
    for row in (r for r in page if isinstance(r, dict)):
        ident, source, clip, title, gif, still = (v if isinstance(v := row.get(k), str) else ""
            for k in ("id", "source", "content_id", "title", "url", "preview_url"))
        keys = {gif, "id:" + ident} | ({"clip:" + clip} if clip.strip() else set())
        if (seen & keys or source.startswith("ugc:") or not re.fullmatch(r"(?!ugc_)[\w-]{1,72}", ident, re.ASCII)
                or not re.fullmatch(MEDIA + r"gifs/(?!ugc_)[\w-]+\.(gif|webp)", gif, re.ASCII)
                or not re.fullmatch(MEDIA + r"thumbnails/(?!ugc_)[\w-]+\.(webp|png|jpe?g|gif)", still, re.ASCII)):
            continue
        seen.update(keys)
        credit = source + " " if re.fullmatch(r"[\w.-]{1,32}", source, re.ASCII) else ""
        yield " ".join(title.split())[:100] or "GIF", still, gif, f"GifSnap {credit}{ident}.{gif.rsplit('.', 1)[1]}"


def picture(data, url):
    image = Image.open(io.BytesIO(data), formats=[url.rsplit(".", 1)[1].upper().replace("JPG", "JPEG")])
    if image.width * image.height > 8_000_000 or getattr(image, "is_animated", False) != ("/gifs/" in url):
        raise ValueError
    return image


def sheet(rows, posters):
    cols = math.ceil(math.sqrt(len(rows)))
    canvas = Image.new("RGB", (cols * 208, math.ceil(len(rows) / cols) * 172), "white")
    font = ImageFont.load_default(size=16)
    for index, (number, data) in enumerate(zip(list(rows), posters)):
        title, url, *_ = rows[number]
        try:
            with picture(data, url) as image:
                image.thumbnail((204, 144))
                tile = Image.new("RGB", (208, 172), "white")
                tile.paste(image, ((208 - image.width) // 2, (144 - image.height) // 2))
                ImageDraw.Draw(tile).text((4, 146), f"{number}. {title}", "black", font=font)
                canvas.paste(tile, (index % cols * 208, index // cols * 172))
        except Exception:
            del rows[number]
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=85)
    return attachments._image_content("image/jpeg", out.getvalue())


class Replies(Toolset):
    def __init__(self, builtin, names, show):
        self.original, self.numbers = [builtin], itertools.count(1)

        @function_tool()
        async def send_gif(context: RunContext, reaction: names | int) -> ToolResult:
            """Send a GIF by number or choose a saved reaction by name."""
            if isinstance(reaction, str):
                return await builtin(context, reaction)
            try:
                _, _, gif, name = context.speech_handle._gif_choices.pop(reaction)
                async with httpx.AsyncClient(trust_env=False) as client:
                    data = await read(client, gif, 12_000_000)
                await asyncio.to_thread(picture, data, gif)
                if not enabled():
                    raise ValueError
                ref = await asyncio.to_thread(attachments.keep, data, name)
                if not enabled():
                    raise ValueError
            except Exception:
                raise ToolError("That GIF is not available.") from None
            await show(ref)
            return ToolResult("GIF sent.", reply_required=False)

        super().__init__(id="gif_replies", tools=[send_gif])

    @property
    def tools(self):
        # Claude also reads the full session list before Queen filters a request.
        return super().tools if enabled() else self.original

    @function_tool()
    async def search_gifs(self, context: RunContext, queries: list[str]) -> str:
        """Search GifSnap for up to three general phrases, nothing private, and preview the numbered GIFs together."""
        speech = context.speech_handle
        preview, posters = None, []
        async with httpx.AsyncClient(trust_env=False) as client:
            pages = await asyncio.gather(*(read(client, SEARCH, 128_000, q.strip()) for q in queries[:3] if q.strip()),
                                         return_exceptions=True)
            seen = set()
            rows = {next(self.numbers): row for page in pages if isinstance(page, list)
                    for row in itertools.islice(hits(page, seen), 12)}
            if rows and await asyncio.to_thread(attachments.sees):
                # (a slow still stays blank: the reply does not wait for it)
                posters = await asyncio.gather(*(asyncio.wait_for(read(client, row[1], 2_000_000), 4)
                                                 for row in rows.values()), return_exceptions=True)
                preview = await asyncio.to_thread(sheet, rows, posters)
        if not rows or not enabled():
            # (results of which none may be shown are nothing found: only no answer is an outage)
            answered = enabled() and all(isinstance(p, list) for p in pages) and not any(isinstance(p, Exception) for p in posters)
            raise ToolError("No GIFs found." if answered else UNAVAILABLE)
        speech.__dict__.setdefault("_gif_choices", {}).update(rows)
        if preview:
            speech.__dict__.setdefault("_gif_sheets", []).append(preview)
        titles = "\n".join(f"{n}. {row[0]}" for n, row in rows.items())
        return titles if all(isinstance(p, list) for p in pages) else titles + "\nSome searches failed."
