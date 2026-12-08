import re
from typing import Dict, Any, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


class DailyAudiobooksScraper:
    """Scrape audiobook metadata and chapter MP3 links from dailyaudiobooks.com."""

    def _clean_title_string(self, raw_title: str) -> Dict[str, Optional[str]]:
        """Split an 'Author – Title Audiobook' heading into author and title."""
        parts = re.split(r"\s+[-–—]\s+", raw_title.strip(), maxsplit=1)
        author, title = parts if len(parts) == 2 else (None, parts[0])
        title = re.sub(
            r"\s+(?:\(audiobook\)|audio\s?book(?:\s+(?:free|online))?)$",
            "",
            title,
            flags=re.I,
        ).strip()
        return {"title": title, "author": author}

    def fetch_book_data(self, book_url: str) -> Dict[str, Any]:
        """Fetch a book page and return its metadata and ordered chapters."""
        expected_domain = "dailyaudiobooks.com"
        hostname = (urlparse(book_url).hostname or "").removeprefix("www.")
        if hostname != expected_domain:
            print(
                f"Error: URL {book_url} does not match target domain {expected_domain}"
            )
            return {}

        print(f"Fetching data from: {book_url}")
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
                "Referer": book_url,
            }
            response = requests.get(book_url, headers=headers, timeout=10)
            response.raise_for_status()
        except requests.exceptions.RequestException as e:
            print(f"Error fetching URL: {e}")
            return {}

        soup = BeautifulSoup(response.text, "html.parser")
        heading = soup.select_one("h1.entry-title")
        title_info = self._clean_title_string(
            heading.get_text(strip=True) if heading else "Unknown Title"
        )

        cover = soup.select_one(".entry .wp-caption img[src]") or soup.select_one(
            ".entry img[src]"
        )
        cover_url = urljoin(response.url, cover["src"]) if cover else None

        audio_urls = dict.fromkeys(
            urljoin(response.url, re.sub(r"\?_=\d+$", "", source["src"]))
            for source in soup.select('.entry audio source[type="audio/mpeg"][src]')
            if source["src"]
        )
        chapters = [
            {"title": f"Chapter {index:03d}", "url": url}
            for index, url in enumerate(audio_urls, start=1)
        ]

        return {
            "site": expected_domain,
            "book_url": book_url,
            "title": title_info["title"],
            "author": title_info["author"],
            "narrator": None,
            "year": None,
            "cover_url": cover_url,
            "chapters": chapters,
        }


if __name__ == "__main__":
    TEST_URL = "https://dailyaudiobooks.com/secrets-of-the-millionaire-mind-audiobook/"
    scraper = DailyAudiobooksScraper()
    book_data = scraper.fetch_book_data(TEST_URL)
    assert book_data.get("chapters"), f"No chapters found for {TEST_URL}"
    print(book_data)
    print(f"Total Chapters Found: {len(book_data['chapters'])}")
