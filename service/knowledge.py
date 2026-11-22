"""A small encyclopedia lookup, without a search provider.

Wikipedia has a clean API and no key. For the questions a six and an eight year
old ask ("was ist ein Vulkan", "wer war der erste Mensch im All") it answers
better than a web search page would, and there is no scraping involved.

If a real web search is added later (Brave, SerpAPI), this module keeps working
as the fast path for known topics.
"""

from urllib.parse import quote

import httpx

SEARCH_URL = "https://de.wikipedia.org/w/api.php"
SUMMARY_URL = "https://de.wikipedia.org/api/rest_v1/page/summary/"
MAX_CHARS = 700
# Wikimedia rejects library user agents with 403; a descriptive one is required.
HEADERS = {"User-Agent": "DeskCompanion/0.2 (home assistant; felix@localhost)"}


async def look_up(topic: str) -> str:
    """Searches German Wikipedia and returns a short summary.

    Args:
        topic (str): What to look for, in the child's words.

    Returns:
        str: Title and the first lines, or a message that nothing was found.
    """
    topic = topic.strip()
    if not topic:
        return "Dazu habe ich nichts gefunden."

    async with httpx.AsyncClient(timeout=10.0) as client:
        search = await client.get(SEARCH_URL, headers=HEADERS, params={
            "action": "query",
            "list": "search",
            "srsearch": topic,
            "srlimit": 1,
            "format": "json",
            "language": "de",
        })
        if search.status_code != 200:
            return "Ich komme gerade nicht an ein Lexikon heran."
        hits = (search.json().get("query") or {}).get("search") or []
        if not hits:
            return "Dazu habe ich nichts gefunden."

        title = hits[0]["title"]
        summary = await client.get(SUMMARY_URL + quote(title, safe=""),
                                  headers=HEADERS)
        if summary.status_code != 200:
            return "Ich komme gerade nicht an ein Lexikon heran."
        data = summary.json()

    extract = (data.get("extract") or "").strip()
    if not extract:
        return f"Zu {title} habe ich nichts Lesbares gefunden."

    # The model gets the opening lines; it is asked to say them in its own
    # words for the child, not to read them out.
    return f"{title}: {extract[:MAX_CHARS]}"
