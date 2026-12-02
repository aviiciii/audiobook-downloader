import requests
from bs4 import BeautifulSoup
from typing import Dict, Any, List, Optional
import json
import re
from urllib.parse import quote, urlparse


class HDAudiobooksScraper:
    """
    Scrape audiobook metadata and chapter MP3 links specifically from
    hdaudiobooks.com or hdaudiobooks.net.
    """

    def _clean_title_string(self, raw_title: str) -> Dict[str, Optional[str]]:
        """
        Cleans the raw title string (e.g., 'Title Audiobook \u2013 Author' or
        'Title - Author (AUDIOBOOK)') and attempts to separate the author and main title.
        """
        cleaned = raw_title.strip()

        # Remove common suffixes like ' (AUDIOBOOK)' and the HTML entity for single quote
        cleaned = re.sub(
            r"\s*(\(AUDIOBOOK\)|&#8217;s)$", "", cleaned, flags=re.I
        ).strip()

        # Split on a spaced hyphen or an en dash (\u2013, which the site uses),
        # so hyphenated words in the title are left alone.
        parts = re.split(r"\s+-\s+|\s*\u2013\s*", cleaned, maxsplit=1)

        if len(parts) == 2:
            # Drop the trailing 'Audiobook' from 'Title Audiobook \u2013 Author'
            title = re.sub(r"\s+Audiobook$", "", parts[0].strip(), flags=re.I)
            author = parts[1].strip()
        else:
            # Fallback if separation fails
            author = None
            title = cleaned

        return {"title": title, "author": author}

    def _extract_playlist_urls(self, soup: BeautifulSoup) -> List[str]:
        """
        Returns MP3 URLs from the site's playlist player, which stores the tracks
        as JSON in a data-playlist attribute, e.g.
        <div class="pap-player-container" data-playlist='[{"src": "...01.mp3"}, ...]'>
        """
        urls = []
        for player in soup.select("[data-playlist]"):
            try:
                tracks = json.loads(player["data-playlist"])
            except (json.JSONDecodeError, TypeError):
                continue
            for track in tracks:
                src = track.get("src") if isinstance(track, dict) else None
                if src:
                    # Track URLs contain raw spaces (e.g. '.../Red Rising/01.mp3')
                    urls.append(quote(src, safe=":/?&=%"))
        return urls

    def fetch_book_data(self, book_url: str) -> Dict[str, Any]:
        """
        Fetches the book page and extracts all relevant data including chapter URLs.

        Args:
            book_url: The URL of the audiobook page to scrape.

        Returns:
            A dictionary containing the extracted book metadata and chapters.
        """
        # --- Pre-fetch Setup ---
        # Ensure the URL is for the target domain
        supported_domains = {"hdaudiobooks.com", "hdaudiobooks.net"}
        hostname = (urlparse(book_url).hostname or "").removeprefix("www.")
        if hostname not in supported_domains:
            print(
                f"Error: URL {book_url} does not match a supported HD Audiobooks domain"
            )
            return {}

        print(f"Fetching data from: {book_url}")
        try:
            # Using headers to mimic a real browser request
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
                "Referer": book_url,
            }
            response = requests.get(book_url, headers=headers, timeout=10)
            response.raise_for_status()
            html = response.text
        except requests.exceptions.RequestException as e:
            print(f"Error fetching URL: {e}")
            return {}

        soup = BeautifulSoup(html, "html.parser")

        # 1. Extract Title and Author
        raw_h1 = soup.find("h1", itemprop="headline") or soup.find("h1")
        raw_title_text = raw_h1.text if raw_h1 else "Unknown Title"

        title_info = self._clean_title_string(raw_title_text)

        # 2. Extract Cover URL
        # The image is usually within a <figure> or found by the og:image meta tag
        cover_tag = soup.select_one('img[itemprop="image"]') or soup.find(
            "meta", property="og:image"
        )

        if cover_tag:
            cover_url = (
                cover_tag.get("src")
                if cover_tag.name == "img"
                else cover_tag.get("content")
            )
        else:
            cover_url = None

        # 3. Extract Chapter Audio Links
        audio_urls = self._extract_playlist_urls(soup)
        if not audio_urls:
            # Older pages: <source> tags with type="audio/mpeg" in the article body
            audio_sources = soup.select(
                '.entry source[type="audio/mpeg"]'
            ) or soup.select('.entry-box source[type="audio/mpeg"]')
            for source in audio_sources:
                if source.get("src"):
                    # Remove query parameters like '?_=1'
                    audio_urls.append(source["src"].split("?")[0])

        # De-duplicate while preserving order
        audio_urls = list(dict.fromkeys(audio_urls))

        chapters = [
            {"title": f"Chapter {index + 1:03d}", "url": url}
            for index, url in enumerate(audio_urls)
        ]

        return {
            "site": "hdaudiobooks.com",
            "book_url": book_url,
            "title": title_info["title"],
            "author": title_info["author"],
            "narrator": None,
            "year": None,
            "cover_url": cover_url,
            "chapters": chapters,
        }


if __name__ == "__main__":
    # Test URL for hdaudiobooks.com
    TEST_URL = "https://hdaudiobooks.com/audiobook-red-rising-pierce-brown/"

    scraper = HDAudiobooksScraper()

    book_data = scraper.fetch_book_data(TEST_URL)

    if book_data:
        import json

        print("\n" + "=" * 50)
        print(f"Testing URL: {TEST_URL}")
        print("=" * 50)
        print("--- Extracted Book Data ---")
        print(json.dumps(book_data, indent=4))
        print(f"\nTotal Chapters Found: {len(book_data.get('chapters', []))}")
        if book_data.get("chapters"):
            print(f"Example Chapter 1 URL: {book_data['chapters'][0]['url']}")
