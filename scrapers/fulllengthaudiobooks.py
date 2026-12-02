import requests
from bs4 import BeautifulSoup
from typing import Dict, Any, List, Optional
import re
from urllib.parse import urlparse

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


class FulllengthAudiobooksScraper:
    """
    Scrape audiobook metadata and chapter MP3 links from a fulllengthaudiobooks.net
    or fulllengthaudiobooks.com page. Both sites share the same WordPress theme,
    and long books may be split across several paginated pages (/2/, /3/, ...).
    """

    def _clean_title_string(self, raw_title: str) -> Dict[str, Optional[str]]:
        """
        Cleans the raw title string (e.g., 'Author - Title Audiobook Free')
        and attempts to separate the author and main title.
        """
        cleaned = raw_title.strip()

        # Remove common suffixes and redundant text
        cleaned = re.sub(
            r"\s*(Audiobook\s*Free|Audio Book Online|Audiobook|Free)$",
            "",
            cleaned,
            flags=re.I,
        ).strip()

        # Try to split by common separators like '--' or '-'
        parts = re.split(
            r"\s*[-\u2013]\s*", cleaned, maxsplit=1
        )  # \u2013 is the en dash (&#8211;)

        if len(parts) == 2:
            author = parts[0].strip()
            title = parts[1].strip()
        else:
            # Fallback if separation fails
            author = None
            title = cleaned

        return {"title": title, "author": author}

    def _get_soup(self, url: str) -> Optional[BeautifulSoup]:
        try:
            response = requests.get(url, headers=HEADERS, timeout=15)
            response.raise_for_status()
        except requests.exceptions.RequestException as e:
            print(f"Error fetching URL: {e}")
            return None
        return BeautifulSoup(response.text, "html.parser")

    def _extract_audio_urls(self, soup: BeautifulSoup) -> List[str]:
        """Returns the MP3 URLs from <source type="audio/mpeg"> tags in the post body."""
        urls = []
        for source in soup.select('.entry source[type="audio/mpeg"]'):
            src = source.get("src")
            if src:
                # Remove query parameters like '?_=1'
                urls.append(src.split("?")[0])
        return urls

    def _get_extra_page_urls(self, soup: BeautifulSoup, book_url: str) -> List[str]:
        """Returns the URLs of pages 2..N from the post's 'Pages: 1 2 3' links."""
        base = book_url.split("?")[0].rstrip("/")
        urls = []
        for link in soup.select(".post-nav-links a.post-page-numbers"):
            href = link.get("href")
            if href and href.rstrip("/") != base and href not in urls:
                urls.append(href)
        return urls

    def fetch_book_data(self, book_url: str) -> Dict[str, Any]:
        """
        Fetches the book page and extracts all relevant data including chapter URLs.

        Args:
            book_url: The URL of the audiobook page to scrape.

        Returns:
            A dictionary containing the extracted book metadata and chapters.
        """
        # Fetch the HTML content
        print(f"Fetching data from: {book_url}")
        soup = self._get_soup(book_url)
        if soup is None:
            return {}

        # 1. Extract Title and Author
        raw_h1 = soup.find("h1", class_="entry-title post-title")
        raw_title_text = raw_h1.text if raw_h1 else "Unknown Title"

        title_info = self._clean_title_string(raw_title_text)

        # 2. Extract Cover URL
        # Target the main image inside the content area.
        cover_tag = soup.select_one(".wp-caption img")
        cover_url = cover_tag.get("src") if cover_tag else None

        # 3. Extract Chapter Audio Links
        # Long books are split across multiple pages; collect audio from each one.
        audio_urls = self._extract_audio_urls(soup)
        for page_url in self._get_extra_page_urls(soup, book_url):
            print(f"Fetching additional page: {page_url}")
            page_soup = self._get_soup(page_url)
            if page_soup is not None:
                audio_urls.extend(self._extract_audio_urls(page_soup))

        # De-duplicate while preserving order
        audio_urls = list(dict.fromkeys(audio_urls))

        chapters = [
            {"title": f"Chapter {index + 1:03d}", "url": url}
            for index, url in enumerate(audio_urls)
        ]

        return {
            "site": urlparse(book_url).netloc.removeprefix("www."),
            "book_url": book_url,
            "title": title_info["title"],
            "author": title_info["author"],
            "narrator": None,  # Narrator is not easily scrapable from this HTML
            "year": None,  # Year is not easily scrapable from this HTML
            "cover_url": cover_url,
            "chapters": chapters,
        }


if __name__ == "__main__":
    TEST_URL = "https://fulllengthaudiobooks.com/stephen-king-duma-key-audiobook-free/"

    scraper = FulllengthAudiobooksScraper()
    book_data = scraper.fetch_book_data(TEST_URL)

    if book_data:
        import json

        print("\n--- Extracted Book Data ---")
        print(json.dumps(book_data, indent=4))
        print(f"\nTotal Chapters Found: {len(book_data.get('chapters', []))}")
        if book_data.get("chapters"):
            print(f"Example Chapter 1 URL: {book_data['chapters'][0]['url']}")
