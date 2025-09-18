"""Scrape pricing and material details from Nike product pages."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass, asdict
from typing import Iterable, List, Optional

import requests
from bs4 import BeautifulSoup


USER_AGENT = "Mozilla/5.0 (compatible; NewsGPTBot/1.0)"
REQUEST_TIMEOUT = 20

MATERIAL_KEYWORDS = {
    "cotton",
    "poly",
    "nylon",
    "spandex",
    "elastane",
    "wool",
    "rayon",
    "lyocell",
    "modal",
    "silk",
    "leather",
    "viscose",
    "cashmere",
    "linen",
    "acrylic",
    "hemp",
    "down",
    "fill",
    "fleece",
    "mesh",
}


@dataclass
class NikeProduct:
    """Container for Nike product metadata."""

    name: str
    style_color: Optional[str]
    color: Optional[str]
    price: Optional[str]
    currency: Optional[str]
    materials: Optional[str]
    product_details: Optional[str]
    benefits: Optional[str]
    url: str

    def as_dict(self) -> dict:
        return asdict(self)


class NikeProductScraper:
    """Fetch Nike product metadata from a product detail page."""

    def __init__(self, session: Optional[requests.Session] = None) -> None:
        self._session = session or requests.Session()
        self._session.headers.setdefault("User-Agent", USER_AGENT)

    def fetch_product(self, url: str) -> NikeProduct:
        html = self._get(url)
        soup = BeautifulSoup(html, "html.parser")
        data = self._extract_app_data(soup)
        product = self._resolve_selected_product(data)

        info = product.get("productInfo") or {}
        name = (
            info.get("fullTitle")
            or info.get("title")
            or product.get("title")
            or product.get("name")
            or ""
        )

        price_info = product.get("prices") or {}
        price_value = self._extract_price(price_info)
        currency = price_info.get("currency") or price_info.get("currencyCode")

        style_color = product.get("styleColor") or product.get("styleCode")
        color = product.get("colorDescription")

        product_details_lines = self._collect_section_lines(info.get("productDetails"))
        benefits_lines = self._collect_section_lines(info.get("featuresAndBenefits"))

        materials = self._derive_materials(product_details_lines, info)

        return NikeProduct(
            name=name,
            style_color=style_color,
            color=color,
            price=price_value,
            currency=currency,
            materials=self._join_lines(materials),
            product_details=self._join_lines(product_details_lines),
            benefits=self._join_lines(benefits_lines),
            url=url,
        )

    def _extract_app_data(self, soup: BeautifulSoup) -> dict:
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            raise ValueError("Unable to locate Nike product data payload")
        try:
            return json.loads(script.string)
        except json.JSONDecodeError as exc:
            raise ValueError("Failed to parse Nike product data payload") from exc

    def _resolve_selected_product(self, data: dict) -> dict:
        page_props = ((data or {}).get("props") or {}).get("pageProps") or {}
        product = page_props.get("selectedProduct")
        if not product:
            raise ValueError("Nike product data payload missing selectedProduct")
        return product

    def _collect_section_lines(self, sections: Optional[List[dict]]) -> List[str]:
        lines: List[str] = []
        if not sections:
            return lines
        for section in sections:
            for line in section.get("body") or []:
                text = (line or "").strip()
                if text:
                    lines.append(text)
        return lines

    def _derive_materials(self, product_detail_lines: List[str], info: dict) -> List[str]:
        materials = self._filter_material_lines(product_detail_lines)
        if materials:
            return materials

        more_descriptions = info.get("moreDescriptions") or []
        for section in more_descriptions:
            materials.extend(self._filter_material_lines(section.get("body") or []))
        if materials:
            return materials

        enhanced = info.get("enhancedBenefits") or []
        for section in enhanced:
            materials.extend(self._filter_material_lines(section.get("body") or []))
        return materials

    def _filter_material_lines(self, lines: Iterable[str]) -> List[str]:
        filtered: List[str] = []
        for line in lines:
            text = (line or "").strip()
            if not text:
                continue
            lowercase = text.lower()
            if "%" in text or any(keyword in lowercase for keyword in MATERIAL_KEYWORDS):
                filtered.append(text)
        return filtered

    def _extract_price(self, price_info: dict) -> Optional[str]:
        candidates = [
            price_info.get("currentPrice"),
            price_info.get("fullPrice"),
            price_info.get("salePrice"),
        ]
        for value in candidates:
            if value is not None:
                return str(value)

        offers = price_info.get("offers") or []
        for offer in offers:
            price = offer.get("price")
            if price is not None:
                return str(price)
        return None

    def _join_lines(self, lines: Iterable[str]) -> Optional[str]:
        values = [line for line in lines if line]
        if not values:
            return None
        return "; ".join(values)

    def _get(self, url: str) -> str:
        response = self._session.get(url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.text


def _write_csv(products: Iterable[NikeProduct], output: Optional[str]) -> None:
    rows = [product.as_dict() for product in products]
    fieldnames = list(rows[0].keys()) if rows else [
        "name",
        "style_color",
        "color",
        "price",
        "currency",
        "materials",
        "product_details",
        "benefits",
        "url",
    ]

    if output:
        fh = open(output, "w", encoding="utf-8", newline="")
        close = True
    else:
        fh = sys.stdout
        close = False

    try:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    finally:
        if close:
            fh.close()


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "urls",
        nargs="+",
        help="One or more Nike product URLs to scrape",
    )
    parser.add_argument(
        "--output",
        "-o",
        help="Optional CSV file path. Defaults to stdout when omitted.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    scraper = NikeProductScraper()
    products: List[NikeProduct] = []

    for url in args.urls:
        try:
            products.append(scraper.fetch_product(url))
        except (requests.HTTPError, ValueError) as exc:
            print(f"Failed to scrape {url}: {exc}", file=sys.stderr)

    if not products:
        print("No products were scraped successfully.", file=sys.stderr)
        return 1

    _write_csv(products, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
