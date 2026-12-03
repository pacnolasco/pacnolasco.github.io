#!/usr/bin/env python3
"""Static-site generator for the Pacnolasco Android app portfolio on GitHub Pages.

Reads each app's store_assets/listing_*.json, icon, feature graphic, screenshots,
and Android applicationId from the gplay workspace and generates:
  - apps/index.html (searchable, filterable portfolio directory)
  - apps/<slug>/index.html (SEO landing page per app with JSON-LD & Open Graph)
  - apps/css/apps.css & apps/js/apps.js
  - apps/apps.json (machine-readable catalog)
  - sitemap.xml, robots.txt, and feed.xml (RSS 2.0) at repo root
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from email.utils import format_datetime
import html
import json
import os
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import quote_plus

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

BASE_URL = "https://pacnolasco.github.io"
DEVELOPER_URL = "https://play.google.com/store/apps/developer?id=Pacnolasco"
AUTHOR_NAME = "Pedro Castela Nolasco"

CATEGORY_MAP = {
    # Finance & Shopping
    "cotava": ("Finance & Business", "BusinessApplication"),
    "loan_calculator": ("Finance & Shopping", "FinanceApplication"),
    "deal_guard": ("Finance & Shopping", "ShoppingApplication"),
    "lease_lens": ("Finance & Shopping", "FinanceApplication"),
    "split_snap": ("Finance & Shopping", "FinanceApplication"),
    "sub_audit": ("Finance & Shopping", "FinanceApplication"),
    "shift_pulse": ("Finance & Business", "BusinessApplication"),
    "unit_worth": ("Finance & Shopping", "ShoppingApplication"),
    "warranty_vault": ("Finance & Shopping", "ProductivityApplication"),
    # Travel & Time
    "jet_lag": ("Travel & Time", "TravelApplication"),
    "pack_pilot": ("Travel & Time", "TravelApplication"),
    "park_pin": ("Travel & Time", "TravelApplication"),
    "zone_sync": ("Travel & Time", "UtilitiesApplication"),
    # Auto & Home
    "charge_cost": ("Auto & Home", "UtilitiesApplication"),
    "tire_psi": ("Auto & Home", "UtilitiesApplication"),
    "road_smoothness_measurer": ("Auto & Home", "UtilitiesApplication"),
    "wall_grid": ("Auto & Home", "UtilitiesApplication"),
    "property_wishlist": ("Auto & Home", "LifestyleApplication"),
    # Lifestyle & Wellness
    "coffee_order_app": ("Lifestyle & Health", "LifestyleApplication"),
    "med_dose": ("Lifestyle & Health", "HealthApplication"),
    "pace_craft": ("Lifestyle & Health", "HealthApplication"),
    "recipe_scaler": ("Lifestyle & Health", "LifestyleApplication"),
    "wedding_tables_organizer": ("Lifestyle & Health", "LifestyleApplication"),
    "compliment_generator": ("Lifestyle & Health", "LifestyleApplication"),
    # Utilities & Learning
    "book_quote_saver": ("Productivity & Tools", "ProductivityApplication"),
    "color_picker_app": ("Productivity & Tools", "DesignApplication"),
    "handshake_trainer": ("Productivity & Tools", "EducationalApplication"),
    "morse_code_flashlight_app": ("Productivity & Tools", "UtilitiesApplication"),
    "msg_card": ("Productivity & Tools", "UtilitiesApplication"),
    "right_left_helper": ("Productivity & Tools", "EducationalApplication"),
}


def image_dimensions(path: Path, default: tuple[int, int]) -> tuple[int, int]:
    """Return pixel (width, height) for an image path."""
    if Image is not None and path.exists():
        try:
            with Image.open(path) as img:
                return img.size
        except OSError:
            pass
    return default


def extract_package_id(app_dir: Path) -> str | None:
    """Extract Android applicationId from Gradle build files."""
    for rel in ("android/app/build.gradle.kts", "android/app/build.gradle"):
        gradle_path = app_dir / rel
        if gradle_path.exists():
            content = gradle_path.read_text(encoding="utf-8", errors="ignore")
            match = re.search(r'applicationId\s*=?\s*["\']([^"\']+)["\']', content)
            if match:
                return match.group(1).strip()
    return None


def find_first_existing(base: Path, candidates: tuple[str, ...]) -> Path | None:
    """Return the first existing file among candidate relative paths."""
    for name in candidates:
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None


def parse_full_description(text: str) -> tuple[list[str], list[str]]:
    """Split full description into overview paragraphs and bullet highlights."""
    paragraphs: list[str] = []
    bullets: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(("•", "-", "*")):
            cleaned = line.lstrip("•-* ").strip()
            if cleaned:
                bullets.append(cleaned)
        else:
            paragraphs.append(line)
    return paragraphs, bullets


def play_store_url(package_id: str | None, slug: str, medium: str = "website") -> str:
    """Build a UTM-tagged Google Play link for the app or developer page."""
    if not package_id:
        return DEVELOPER_URL
    referrer = quote_plus(
        f"utm_source=pacnolasco_github_io&utm_medium={medium}&utm_campaign={slug}"
    )
    return f"https://play.google.com/store/apps/details?id={package_id}&referrer={referrer}"


def load_apps(apps_root: Path) -> list[dict]:
    """Scan apps_root for apps with store_assets/listing_*.json."""
    apps: list[dict] = []
    for entry in sorted(apps_root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        store_assets = entry / "store_assets"
        if not store_assets.is_dir():
            continue

        listing_files = sorted(store_assets.glob("listing_*.json"))
        if not listing_files:
            continue

        primary_listing = store_assets / "listing_en-US.json"
        if not primary_listing.exists():
            primary_listing = listing_files[0]

        try:
            data = json.loads(primary_listing.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Skipping {entry.name}: invalid listing JSON ({exc})", file=sys.stderr)
            continue

        title = str(data.get("title", "")).strip()
        short_desc = str(
            data.get("shortDescription") or data.get("short_description") or ""
        ).strip()
        full_desc = str(
            data.get("fullDescription") or data.get("full_description") or ""
        ).strip()
        if not title:
            continue

        slug = entry.name.replace("_", "-")
        package_id = extract_package_id(entry)
        icon_src = find_first_existing(
            store_assets, ("icon.png", "app_icon_512.png", "icon_512.png")
        )
        feature_src = find_first_existing(
            store_assets,
            ("feature_graphic.png", "feature_graphic_1024x500.png"),
        )
        screenshot_srcs: list[Path] = []
        for ss_folder in ("phone_screenshots", "screenshots"):
            screenshots_dir = store_assets / ss_folder
            if screenshots_dir.is_dir():
                found_shots = sorted(
                    [
                        p
                        for p in screenshots_dir.iterdir()
                        if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
                    ],
                    key=lambda p: p.name.lower(),
                )
                if found_shots:
                    screenshot_srcs = found_shots
                    break

        locales = [
            f.stem.replace("listing_", "", 1)
            for f in listing_files
        ]
        category, schema_category = CATEGORY_MAP.get(
            entry.name, ("Productivity & Tools", "UtilitiesApplication")
        )
        paragraphs, bullets = parse_full_description(full_desc)

        apps.append(
            {
                "dir_name": entry.name,
                "slug": slug,
                "title": title,
                "short_description": short_desc,
                "full_description": full_desc,
                "paragraphs": paragraphs,
                "bullets": bullets,
                "package_id": package_id,
                "category": category,
                "schema_category": schema_category,
                "locales": locales,
                "icon_src": icon_src,
                "feature_src": feature_src,
                "screenshot_srcs": screenshot_srcs,
            }
        )
    return apps


def copy_app_assets(app: dict, repo_root: Path) -> dict:
    """Copy app icons, feature graphics, and screenshots into apps/assets/<slug>/."""
    asset_dir = repo_root / "apps" / "assets" / app["slug"]
    asset_dir.mkdir(parents=True, exist_ok=True)

    icon_info = None
    if app["icon_src"] is not None:
        dest = asset_dir / f"icon{app['icon_src'].suffix.lower()}"
        shutil.copy2(app["icon_src"], dest)
        w, h = image_dimensions(dest, (512, 512))
        icon_info = {
            "rel_from_hub": f"assets/{app['slug']}/{dest.name}",
            "rel_from_detail": f"../assets/{app['slug']}/{dest.name}",
            "abs_url": f"{BASE_URL}/apps/assets/{app['slug']}/{dest.name}",
            "width": w,
            "height": h,
        }

    feature_info = None
    if app["feature_src"] is not None:
        dest = asset_dir / f"feature{app['feature_src'].suffix.lower()}"
        shutil.copy2(app["feature_src"], dest)
        w, h = image_dimensions(dest, (1024, 500))
        feature_info = {
            "rel_from_hub": f"assets/{app['slug']}/{dest.name}",
            "rel_from_detail": f"../assets/{app['slug']}/{dest.name}",
            "abs_url": f"{BASE_URL}/apps/assets/{app['slug']}/{dest.name}",
            "width": w,
            "height": h,
        }

    screenshots_info = []
    if app["screenshot_srcs"]:
        ss_dest_dir = asset_dir / "screenshots"
        if ss_dest_dir.is_dir():
            shutil.rmtree(ss_dest_dir)
        ss_dest_dir.mkdir(parents=True, exist_ok=True)
        for src in app["screenshot_srcs"]:
            dest = ss_dest_dir / src.name
            shutil.copy2(src, dest)
            w, h = image_dimensions(dest, (1080, 1920))
            screenshots_info.append(
                {
                    "name": src.name,
                    "rel_from_detail": f"../assets/{app['slug']}/screenshots/{src.name}",
                    "abs_url": f"{BASE_URL}/apps/assets/{app['slug']}/screenshots/{src.name}",
                    "width": w,
                    "height": h,
                }
            )

    return {
        **app,
        "icon": icon_info,
        "feature": feature_info,
        "screenshots": screenshots_info,
        "page_url": f"{BASE_URL}/apps/{app['slug']}/",
        "play_url": play_store_url(app["package_id"], app["slug"]),
    }


def write_apps_css(repo_root: Path) -> None:
    """Write responsive, Baseline-compliant stylesheet for /apps/ pages."""
    css = """/* Android Apps Portfolio Stylesheet */
.apps-header {
  background: linear-gradient(135deg, #f8fafc 0%, #eff6ff 55%, #eef2ff 100%);
  border-bottom: 1px solid var(--border-color);
  padding-block: 7rem 3.5rem;
}

.apps-breadcrumb {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  font-size: 0.9rem;
  color: var(--text-muted);
  margin-block-end: 1rem;
}

.apps-breadcrumb a {
  color: var(--primary-color);
  text-decoration: none;
  font-weight: 500;
}

.apps-breadcrumb a:hover,
.apps-breadcrumb a:focus-visible {
  text-decoration: underline;
}

.apps-hero-title {
  font-size: clamp(2rem, 4vw, 3rem);
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--text-primary);
  margin-block-end: 0.75rem;
}

.apps-hero-subtitle {
  max-inline-size: 68ch;
  color: var(--text-secondary);
  font-size: 1.1rem;
  margin-block-end: 1.5rem;
}

.apps-hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.875rem;
  align-items: center;
}

.apps-main {
  padding-block: 3rem 5rem;
  background-color: var(--bg-primary);
}

.apps-toolbar {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
  margin-block-end: 2.25rem;
}

.apps-search-box {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: center;
}

.apps-search-input {
  flex: 1 1 260px;
  min-inline-size: 0;
  padding: 0.75rem 1rem;
  border: 1px solid var(--border-color);
  border-radius: var(--border-radius);
  font: inherit;
  color: var(--text-primary);
  background: var(--bg-primary);
}

.apps-search-input:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: 2px;
}

.apps-count {
  color: var(--text-muted);
  font-size: 0.95rem;
  font-weight: 500;
}

.apps-filters {
  display: flex;
  flex-wrap: wrap;
  flex-wrap: balance;
  gap: 0.5rem;
}

.apps-filter-btn {
  padding: 0.5rem 1rem;
  border-radius: 999px;
  border: 1px solid var(--border-color);
  background: var(--bg-primary);
  color: var(--text-secondary);
  font: inherit;
  font-size: 0.9rem;
  font-weight: 500;
  cursor: pointer;
  transition: var(--transition-fast);
}

.apps-filter-btn:hover {
  border-color: var(--primary-color);
  color: var(--primary-color);
}

.apps-filter-btn[aria-pressed="true"] {
  background: var(--primary-color);
  border-color: var(--primary-color);
  color: #ffffff;
}

.apps-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(290px, 1fr));
  grid-auto-rows: auto;
  gap: 1.5rem;
}

.app-card {
  position: relative;
  display: grid;
  grid-template-rows: auto auto 1fr auto;
  gap: 0.875rem;
  padding: 1.35rem;
  border-radius: var(--border-radius-lg);
  border: 1px solid var(--border-color);
  background: var(--bg-primary);
  box-shadow: var(--shadow-sm);
  transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
  container-type: inline-size;
  min-inline-size: 0;
}

.app-card:has(a.card-link:hover),
.app-card:has(a.card-link:focus-visible) {
  transform: translateY(-3px);
  box-shadow: var(--shadow-lg);
  border-color: #bfdbfe;
}

.app-card:has(a.card-link:focus-visible) {
  outline: 2px solid var(--primary-color);
  outline-offset: 2px;
}

.app-card a.card-link {
  color: inherit;
  text-decoration: none;
}

.app-card a.card-link:focus-visible {
  outline: none;
}

.app-card a.card-link::after {
  content: "";
  position: absolute;
  inset: 0;
}

.app-card a:not(.card-link),
.app-card button {
  position: relative;
  z-index: 1;
}

.app-card-top {
  display: flex;
  gap: 0.875rem;
  align-items: center;
  min-inline-size: 0;
}

.app-icon {
  inline-size: 60px;
  block-size: 60px;
  border-radius: 14px;
  object-fit: cover;
  border: 1px solid var(--border-light);
  flex-shrink: 0;
  display: block;
}

.app-icon-placeholder {
  inline-size: 60px;
  block-size: 60px;
  border-radius: 14px;
  background: linear-gradient(135deg, var(--primary-color), var(--secondary-color));
  color: #ffffff;
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 1.35rem;
  flex-shrink: 0;
}

.app-category-pill {
  display: inline-block;
  font-size: 0.75rem;
  font-weight: 600;
  color: var(--primary-color);
  background: #eff6ff;
  padding: 0.2rem 0.6rem;
  border-radius: 999px;
  margin-block-end: 0.35rem;
}

.app-card h2 {
  font-size: 1.15rem;
  margin: 0;
  line-height: 1.25;
  word-break: break-word;
}

.app-card-desc {
  color: var(--text-secondary);
  font-size: 0.95rem;
  margin: 0;
}

.app-card-footer {
  display: flex;
  flex-wrap: wrap;
  gap: 0.65rem;
  align-items: center;
  justify-content: space-between;
  padding-block-start: 0.5rem;
  border-top: 1px solid var(--border-light);
}

.app-card-meta {
  font-size: 0.8rem;
  color: var(--text-muted);
}

.app-play-link {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.45rem 0.85rem;
  border-radius: var(--border-radius-sm);
  background: #111827;
  color: #ffffff;
  font-size: 0.85rem;
  font-weight: 600;
  text-decoration: none;
}

.app-play-link:hover {
  background: var(--primary-color);
}

.apps-empty {
  padding: 2.5rem;
  text-align: center;
  border: 1px dashed var(--border-color);
  border-radius: var(--border-radius-lg);
  color: var(--text-muted);
}

/* Detail Page */
.app-detail-hero {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 2rem;
  align-items: center;
}

@media (min-width: 860px) {
  .app-detail-hero {
    grid-template-columns: 1.15fr 0.85fr;
  }
}

.app-detail-identity {
  display: flex;
  gap: 1.1rem;
  align-items: center;
  margin-block-end: 1rem;
}

.app-detail-icon {
  inline-size: 84px;
  block-size: 84px;
  border-radius: 18px;
  object-fit: cover;
  box-shadow: var(--shadow-md);
  display: block;
}

.app-detail-feature {
  inline-size: 100%;
  block-size: auto;
  aspect-ratio: 1024 / 500;
  object-fit: cover;
  border-radius: var(--border-radius-lg);
  box-shadow: var(--shadow-lg);
  display: block;
}

.app-detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 2.5rem;
}

@media (min-width: 860px) {
  .app-detail-grid {
    grid-template-columns: 1.35fr 0.65fr;
    align-items: start;
  }
}

.app-copy-card,
.app-meta-card {
  padding: 1.75rem;
  border-radius: var(--border-radius-lg);
  border: 1px solid var(--border-color);
  background: var(--bg-primary);
}

.app-copy-card h2,
.app-meta-card h2,
.app-screenshots h2,
.app-related h2 {
  font-size: 1.4rem;
  margin-block-end: 1rem;
}

.app-copy-card p {
  margin-block-end: 1rem;
  color: var(--text-secondary);
}

.app-feature-list {
  padding-inline-start: 1.25rem;
  display: grid;
  gap: 0.65rem;
  color: var(--text-secondary);
}

.app-meta-list {
  display: grid;
  gap: 0.85rem;
}

.app-meta-list dt {
  font-size: 0.8rem;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-muted);
}

.app-meta-list dd {
  font-weight: 600;
  color: var(--text-primary);
  word-break: break-word;
}

.app-screenshots,
.app-related {
  margin-block-start: 3rem;
}

.screenshot-strip {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 1rem;
}

.screenshot-img {
  inline-size: 100%;
  block-size: auto;
  border-radius: var(--border-radius);
  border: 1px solid var(--border-color);
  box-shadow: var(--shadow-sm);
  display: block;
}

[hidden] {
  display: none !important;
}
"""
    dest = repo_root / "apps" / "css" / "apps.css"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(css, encoding="utf-8")


def write_apps_js(repo_root: Path) -> None:
    """Write client-side search & category filter JS (using addEventListener)."""
    js = """document.addEventListener('DOMContentLoaded', () => {
  const searchInput = document.getElementById('appSearchInput');
  const filterButtons = Array.from(document.querySelectorAll('.apps-filter-btn'));
  const cards = Array.from(document.querySelectorAll('.app-card'));
  const countEl = document.getElementById('appsVisibleCount');
  const emptyEl = document.getElementById('appsEmptyState');

  if (!cards.length) return;

  let activeCategory = 'all';

  const applyFilters = () => {
    const query = (searchInput?.value || '').trim().toLowerCase();
    let visible = 0;

    cards.forEach((card) => {
      const category = card.dataset.category || '';
      const haystack = (card.dataset.search || '').toLowerCase();
      const matchesCategory = activeCategory === 'all' || category === activeCategory;
      const matchesQuery = !query || haystack.includes(query);
      const show = matchesCategory && matchesQuery;
      card.hidden = !show;
      if (show) visible += 1;
    });

    if (countEl) {
      countEl.textContent = `${visible} of ${cards.length} Android apps`;
    }
    if (emptyEl) {
      emptyEl.hidden = visible > 0;
    }
  };

  filterButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      activeCategory = btn.dataset.category || 'all';
      filterButtons.forEach((b) => {
        b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
      });
      applyFilters();
    });
  });

  if (searchInput) {
    searchInput.addEventListener('input', applyFilters);
  }

  applyFilters();
});
"""
    dest = repo_root / "apps" / "js" / "apps.js"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(js, encoding="utf-8")


def render_nav(root_prefix: str) -> str:
    """Render shared site navigation consistent with root index.html."""
    return f"""    <nav class="navbar">
        <div class="nav-container">
            <div class="nav-logo">
                <a href="{root_prefix}index.html#home">Pedro Castela Nolasco</a>
            </div>
            <ul class="nav-menu">
                <li class="nav-item"><a href="{root_prefix}index.html#home" class="nav-link">Home</a></li>
                <li class="nav-item"><a href="{root_prefix}index.html#projects" class="nav-link">Projects</a></li>
                <li class="nav-item"><a href="{root_prefix}apps/" class="nav-link active">Android Apps</a></li>
                <li class="nav-item"><a href="{root_prefix}index.html#contact" class="nav-link">Contact</a></li>
            </ul>
            <div class="hamburger">
                <span class="bar"></span>
                <span class="bar"></span>
                <span class="bar"></span>
            </div>
        </div>
    </nav>"""


def render_hub_page(apps: list[dict], repo_root: Path) -> None:
    """Generate /apps/index.html."""
    categories = sorted({app["category"] for app in apps})
    filter_buttons_html = "\n                ".join(
        [
            '<button type="button" class="apps-filter-btn" data-category="all" aria-pressed="true">All Apps</button>'
        ]
        + [
            f'<button type="button" class="apps-filter-btn" data-category="{html.escape(cat)}" aria-pressed="false">{html.escape(cat)}</button>'
            for cat in categories
        ]
    )

    cards_html = []
    for app in apps:
        search_blob = f"{app['title']} {app['short_description']} {app['category']} {app['package_id'] or ''}"
        if app["icon"]:
            icon_tag = (
                f'<img src="{html.escape(app["icon"]["rel_from_hub"])}" '
                f'alt="{html.escape(app["title"])} app icon" '
                f'class="app-icon" width="{app["icon"]["width"]}" height="{app["icon"]["height"]}" loading="lazy">'
            )
        else:
            initial = html.escape(app["title"][:1].upper())
            icon_tag = f'<div class="app-icon-placeholder" aria-hidden="true">{initial}</div>'

        cards_html.append(
            f"""            <article class="app-card" data-category="{html.escape(app["category"])}" data-search="{html.escape(search_blob)}">
                <header class="app-card-top">
                    {icon_tag}
                    <div>
                        <span class="app-category-pill">{html.escape(app["category"])}</span>
                        <h2><a class="card-link" href="{html.escape(app["slug"])}/">{html.escape(app["title"])}</a></h2>
                    </div>
                </header>
                <p class="app-card-desc">{html.escape(app["short_description"])}</p>
                <footer class="app-card-footer">
                    <span class="app-card-meta">100% Offline-First</span>
                    <a class="app-play-link" href="{html.escape(app["play_url"])}" target="_blank" rel="noopener noreferrer">
                        <i class="fab fa-google-play" aria-hidden="true"></i>
                        Google Play
                    </a>
                </footer>
            </article>"""
        )

    item_list_ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": f"Android Apps Portfolio | {AUTHOR_NAME}",
        "url": f"{BASE_URL}/apps/",
        "description": f"Catalog of {len(apps)} privacy-first, offline-ready Android utility and productivity apps by {AUTHOR_NAME}.",
        "mainEntity": {
            "@type": "ItemList",
            "numberOfItems": len(apps),
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": idx,
                    "url": app["page_url"],
                    "name": app["title"],
                }
                for idx, app in enumerate(apps, start=1)
            ],
        },
    }

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Android Apps Portfolio ({len(apps)} Offline-First Utilities) | {AUTHOR_NAME}</title>
    <meta name="description" content="Explore {len(apps)} lightweight, offline-first Android apps by {AUTHOR_NAME} across Finance, Travel, Auto & Home, Health, and Everyday Productivity.">
    <link rel="canonical" href="{BASE_URL}/apps/">

    <meta property="og:title" content="Android Apps Portfolio ({len(apps)} Apps) | {AUTHOR_NAME}">
    <meta property="og:description" content="Lightweight, privacy-first Android utilities built with Flutter—calculators, trackers, planners, and field tools.">
    <meta property="og:type" content="website">
    <meta property="og:url" content="{BASE_URL}/apps/">

    <link rel="icon" type="image/svg+xml" href="../assets/images/favicon.svg">
    <link rel="alternate" type="application/rss+xml" title="Pacnolasco Android Apps Feed" href="../feed.xml">
    <link rel="stylesheet" href="../assets/css/style.css">
    <link rel="stylesheet" href="../assets/css/responsive.css">
    <link rel="stylesheet" href="css/apps.css">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <script type="application/ld+json">{json.dumps(item_list_ld, ensure_ascii=False)}</script>
</head>
<body>
{render_nav("../")}

    <header class="apps-header">
        <div class="container">
            <nav class="apps-breadcrumb" aria-label="Breadcrumb">
                <a href="../index.html">Home</a>
                <span aria-hidden="true">/</span>
                <span aria-current="page">Android Apps</span>
            </nav>
            <h1 class="apps-hero-title">Android Apps Portfolio</h1>
            <p class="apps-hero-subtitle">
                {len(apps)} focused, offline-first Android apps built with Flutter—designed to solve everyday problems without bloated subscriptions or mandatory cloud accounts.
            </p>
            <div class="apps-hero-actions">
                <a href="{DEVELOPER_URL}" target="_blank" rel="noopener noreferrer" class="btn btn-primary">
                    <i class="fab fa-google-play" aria-hidden="true"></i> View Google Play Developer Page
                </a>
                <a href="../feed.xml" class="btn btn-secondary">RSS Feed</a>
            </div>
        </div>
    </header>

    <main class="apps-main">
        <div class="container">
            <section class="apps-toolbar" aria-label="Filter apps">
                <search>
                    <div class="apps-search-box">
                        <label for="appSearchInput" class="visually-hidden" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);">Search apps</label>
                        <input id="appSearchInput" class="apps-search-input" type="search" placeholder="Search by app name, use case, or keyword (e.g. EV, loan, jet lag, receipt)...">
                        <span id="appsVisibleCount" class="apps-count">{len(apps)} of {len(apps)} Android apps</span>
                    </div>
                </search>
                <div class="apps-filters" role="group" aria-label="App categories">
                    {filter_buttons_html}
                </div>
            </section>

            <section class="apps-grid" aria-label="App directory">
{chr(10).join(cards_html)}
            </section>

            <div id="appsEmptyState" class="apps-empty" hidden>
                No apps match your current filter. Try clearing the search box or choosing "All Apps".
            </div>
        </div>
    </main>

    <footer class="footer">
        <div class="container">
            <div class="footer-content">
                <p>&copy; {datetime.now().year} {AUTHOR_NAME}. All rights reserved.</p>
                <p><a href="../index.html" style="color:inherit;">Back to Main Portfolio</a></p>
            </div>
        </div>
    </footer>

    <script src="../assets/js/main.js"></script>
    <script src="js/apps.js"></script>
</body>
</html>
"""
    (repo_root / "apps" / "index.html").write_text(page, encoding="utf-8")


def render_app_detail_page(app: dict, all_apps: list[dict], repo_root: Path) -> None:
    """Generate /apps/<slug>/index.html with SoftwareApplication JSON-LD & Open Graph."""
    related = [
        other
        for other in all_apps
        if other["slug"] != app["slug"] and other["category"] == app["category"]
    ][:3]
    if len(related) < 3:
        extras = [o for o in all_apps if o["slug"] != app["slug"] and o not in related]
        related.extend(extras[: 3 - len(related)])

    og_image = (
        app["feature"]["abs_url"]
        if app["feature"]
        else (app["icon"]["abs_url"] if app["icon"] else f"{BASE_URL}/assets/images/profile/trabalho.jpeg")
    )

    ld_json = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": app["title"],
        "description": app["short_description"],
        "applicationCategory": app["schema_category"],
        "operatingSystem": "ANDROID",
        "url": app["page_url"],
        "downloadUrl": app["play_url"],
        "image": og_image,
        "author": {"@type": "Person", "name": AUTHOR_NAME, "url": BASE_URL},
    }
    if app["bullets"]:
        ld_json["featureList"] = app["bullets"][:8]

    icon_html = ""
    if app["icon"]:
        icon_html = (
            f'<img src="{html.escape(app["icon"]["rel_from_detail"])}" '
            f'alt="{html.escape(app["title"])} app icon" class="app-detail-icon" '
            f'width="{app["icon"]["width"]}" height="{app["icon"]["height"]}" '
            f'{"fetchpriority=\"high\"" if not app["feature"] else ""}>'
        )

    hero_media_html = ""
    if app["feature"]:
        hero_media_html = (
            f'<div><img src="{html.escape(app["feature"]["rel_from_detail"])}" '
            f'alt="{html.escape(app["title"])} feature graphic" class="app-detail-feature" '
            f'width="{app["feature"]["width"]}" height="{app["feature"]["height"]}" fetchpriority="high"></div>'
        )

    paragraphs_html = "\n                    ".join(
        f"<p>{html.escape(p)}</p>" for p in app["paragraphs"]
    )
    bullets_html = ""
    if app["bullets"]:
        items = "\n                        ".join(
            f"<li>{html.escape(b)}</li>" for b in app["bullets"]
        )
        bullets_html = f"""<h3>Key Features</h3>
                    <ul class="app-feature-list">
                        {items}
                    </ul>"""

    screenshots_html = ""
    if app["screenshots"]:
        imgs = "\n                    ".join(
            f'<img src="{html.escape(ss["rel_from_detail"])}" '
            f'alt="{html.escape(app["title"])} screenshot {idx}" '
            f'class="screenshot-img" width="{ss["width"]}" height="{ss["height"]}" loading="lazy">'
            for idx, ss in enumerate(app["screenshots"], start=1)
        )
        screenshots_html = f"""
            <section class="app-screenshots" aria-label="Screenshots">
                <h2>Screenshots</h2>
                <div class="screenshot-strip">
                    {imgs}
                </div>
            </section>"""

    related_cards = []
    for rel in related:
        if rel["icon"]:
            rel_icon = (
                f'<img src="../{html.escape(rel["icon"]["rel_from_hub"])}" '
                f'alt="{html.escape(rel["title"])} icon" class="app-icon" '
                f'width="{rel["icon"]["width"]}" height="{rel["icon"]["height"]}" loading="lazy">'
            )
        else:
            rel_icon = f'<div class="app-icon-placeholder" aria-hidden="true">{html.escape(rel["title"][:1].upper())}</div>'
        related_cards.append(
            f"""                    <article class="app-card">
                        <header class="app-card-top">
                            {rel_icon}
                            <div>
                                <span class="app-category-pill">{html.escape(rel["category"])}</span>
                                <h3><a class="card-link" href="../{html.escape(rel["slug"])}/">{html.escape(rel["title"])}</a></h3>
                            </div>
                        </header>
                        <p class="app-card-desc">{html.escape(rel["short_description"])}</p>
                    </article>"""
        )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{html.escape(app["title"])} — Offline Android App | {AUTHOR_NAME}</title>
    <meta name="description" content="{html.escape(app["short_description"])}">
    <link rel="canonical" href="{html.escape(app["page_url"])}">

    <meta property="og:title" content="{html.escape(app["title"])}">
    <meta property="og:description" content="{html.escape(app["short_description"])}">
    <meta property="og:type" content="website">
    <meta property="og:url" content="{html.escape(app["page_url"])}">
    <meta property="og:image" content="{html.escape(og_image)}">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{html.escape(app["title"])}">
    <meta name="twitter:description" content="{html.escape(app["short_description"])}">
    <meta name="twitter:image" content="{html.escape(og_image)}">

    <link rel="icon" type="image/svg+xml" href="../../assets/images/favicon.svg">
    <link rel="stylesheet" href="../../assets/css/style.css">
    <link rel="stylesheet" href="../../assets/css/responsive.css">
    <link rel="stylesheet" href="../css/apps.css">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <script type="application/ld+json">{json.dumps(ld_json, ensure_ascii=False)}</script>
</head>
<body>
{render_nav("../../")}

    <header class="apps-header">
        <div class="container">
            <nav class="apps-breadcrumb" aria-label="Breadcrumb">
                <a href="../../index.html">Home</a>
                <span aria-hidden="true">/</span>
                <a href="../">Android Apps</a>
                <span aria-hidden="true">/</span>
                <span aria-current="page">{html.escape(app["title"])}</span>
            </nav>
            <div class="app-detail-hero">
                <div>
                    <div class="app-detail-identity">
                        {icon_html}
                        <div>
                            <span class="app-category-pill">{html.escape(app["category"])}</span>
                            <h1 class="apps-hero-title" style="margin-block-end:0;">{html.escape(app["title"])}</h1>
                        </div>
                    </div>
                    <p class="apps-hero-subtitle">{html.escape(app["short_description"])}</p>
                    <div class="apps-hero-actions">
                        <a href="{html.escape(app["play_url"])}" target="_blank" rel="noopener noreferrer" class="btn btn-primary">
                            <i class="fab fa-google-play" aria-hidden="true"></i> Get on Google Play
                        </a>
                        <a href="../" class="btn btn-secondary">Browse All Apps</a>
                    </div>
                </div>
                {hero_media_html}
            </div>
        </div>
    </header>

    <main class="apps-main">
        <div class="container">
            <div class="app-detail-grid">
                <article class="app-copy-card">
                    <h2>About {html.escape(app["title"])}</h2>
                    {paragraphs_html}
                    {bullets_html}
                </article>
                <aside class="app-meta-card" aria-label="App details">
                    <h2>App Details</h2>
                    <dl class="app-meta-list">
                        <div>
                            <dt>Category</dt>
                            <dd>{html.escape(app["category"])}</dd>
                        </div>
                        <div>
                            <dt>Android Package</dt>
                            <dd><code>{html.escape(app["package_id"] or "Published on Google Play")}</code></dd>
                        </div>
                        <div>
                            <dt>Store Locales</dt>
                            <dd>{html.escape(", ".join(app["locales"]))}</dd>
                        </div>
                        <div>
                            <dt>Developer</dt>
                            <dd>{AUTHOR_NAME}</dd>
                        </div>
                    </dl>
                </aside>
            </div>
            {screenshots_html}
            <section class="app-related" aria-label="More Android apps">
                <h2>More Offline-First Apps</h2>
                <div class="apps-grid">
{chr(10).join(related_cards)}
                </div>
            </section>
        </div>
    </main>

    <footer class="footer">
        <div class="container">
            <div class="footer-content">
                <p>&copy; {datetime.now().year} {AUTHOR_NAME}. All rights reserved.</p>
                <p><a href="../" style="color:inherit;">All Android Apps</a></p>
            </div>
        </div>
    </footer>

    <script src="../../assets/js/main.js"></script>
</body>
</html>
"""
    out_dir = repo_root / "apps" / app["slug"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(page, encoding="utf-8")


def write_seo_feeds(apps: list[dict], repo_root: Path) -> None:
    """Write sitemap.xml, robots.txt, feed.xml (RSS 2.0), and apps/apps.json."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    now_rfc = format_datetime(datetime.now(timezone.utc))

    urls = [
        (f"{BASE_URL}/", "1.0"),
        (f"{BASE_URL}/apps/", "0.9"),
    ] + [(app["page_url"], "0.8") for app in apps]

    sitemap_entries = "\n".join(
        f"  <url>\n    <loc>{html.escape(url)}</loc>\n    <lastmod>{today}</lastmod>\n    <priority>{prio}</priority>\n  </url>"
        for url, prio in urls
    )
    sitemap_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{sitemap_entries}
</urlset>
"""
    (repo_root / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")

    robots_txt = f"User-agent: *\nAllow: /\n\nSitemap: {BASE_URL}/sitemap.xml\n"
    (repo_root / "robots.txt").write_text(robots_txt, encoding="utf-8")

    rss_items = "\n".join(
        f"""    <item>
      <title>{html.escape(app["title"])}</title>
      <link>{html.escape(app["page_url"])}</link>
      <guid>{html.escape(app["page_url"])}</guid>
      <pubDate>{now_rfc}</pubDate>
      <description>{html.escape(app["short_description"])}</description>
      <category>{html.escape(app["category"])}</category>
    </item>"""
        for app in apps
    )
    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>{AUTHOR_NAME} — Android Apps Portfolio</title>
    <link>{BASE_URL}/apps/</link>
    <description>Offline-first Android utility, finance, travel, and productivity apps on Google Play.</description>
    <lastBuildDate>{now_rfc}</lastBuildDate>
{rss_items}
  </channel>
</rss>
"""
    (repo_root / "feed.xml").write_text(rss_xml, encoding="utf-8")

    catalog = [
        {
            "slug": app["slug"],
            "title": app["title"],
            "shortDescription": app["short_description"],
            "category": app["category"],
            "packageId": app["package_id"],
            "locales": app["locales"],
            "pageUrl": app["page_url"],
            "playUrl": app["play_url"],
            "hasFeatureGraphic": app["feature"] is not None,
            "screenshotCount": len(app["screenshots"]),
        }
        for app in apps
    ]
    (repo_root / "apps" / "apps.json").write_text(
        json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def update_root_index(apps: list[dict], repo_root: Path) -> None:
    """Update root index.html nav and Google Play portfolio card cleanly."""
    index_path = repo_root / "index.html"
    if not index_path.exists():
        return
    content = index_path.read_text(encoding="utf-8")

    # Add Android Apps link to navbar if not already present
    if 'href="apps/"' not in content:
        content = content.replace(
            '<li class="nav-item">\n                    <a href="#projects" class="nav-link">Projects</a>\n                </li>',
            '<li class="nav-item">\n                    <a href="#projects" class="nav-link">Projects</a>\n                </li>\n                <li class="nav-item">\n                    <a href="apps/" class="nav-link">Android Apps</a>\n                </li>',
            1,
        )

    # Update Google Play card copy and add direct link to /apps/
    featured_names = ", ".join(app["title"] for app in apps[:6])
    old_card_pattern = re.compile(
        r'(<div class="project-card" data-category="apps">\s*<div class="project-content">).*?(</div>\s*</div>\s*)(?=\s*<!-- Industry 4\.0 Research -->)',
        re.DOTALL,
    )
    new_card_inner = f"""
                        <h3>Google Play Store Developer Portfolio ({len(apps)} Apps)</h3>
                        <p>A portfolio of {len(apps)} offline-first Android applications published on Google Play, built with Flutter and Dart across finance, travel, automotive, health, and everyday productivity—including {html.escape(featured_names)}, and more.</p>
                        <div class="project-tech">
                            <span>Flutter</span>
                            <span>Dart</span>
                            <span>Android</span>
                            <span>Google Play Console</span>
                        </div>
                        <div class="project-links">
                            <a href="apps/" class="btn btn-small btn-developer-profile">Browse All {len(apps)} Apps</a>
                            <a href="{DEVELOPER_URL}" target="_blank" rel="noopener noreferrer" class="btn btn-small btn-outline">Google Play Profile</a>
                        </div>
                    """
    if old_card_pattern.search(content):
        content = old_card_pattern.sub(rf"\1{new_card_inner}\2", content, count=1)

    index_path.write_text(content, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate GitHub Pages portfolio for gplay apps.")
    parser.add_argument(
        "--apps-root",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "gplay",
        help="Path to the directory containing Android app folders.",
    )
    parser.add_argument(
        "--site-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Path to the pacnolasco.github.io repository root.",
    )
    args = parser.parse_args()

    apps_root = args.apps_root.resolve()
    site_root = args.site_root.resolve()

    if not apps_root.is_dir():
        print(f"Apps root not found: {apps_root}", file=sys.stderr)
        return 1

    raw_apps = load_apps(apps_root)
    if not raw_apps:
        print("No apps with store_assets/listing_*.json found.", file=sys.stderr)
        return 1

    # Clean old generated apps directory while recreating fresh assets
    apps_out = site_root / "apps"
    if apps_out.exists():
        shutil.rmtree(apps_out)
    apps_out.mkdir(parents=True, exist_ok=True)

    prepared_apps = [copy_app_assets(app, site_root) for app in raw_apps]
    write_apps_css(site_root)
    write_apps_js(site_root)
    render_hub_page(prepared_apps, site_root)
    for app in prepared_apps:
        render_app_detail_page(app, prepared_apps, site_root)
    write_seo_feeds(prepared_apps, site_root)
    update_root_index(prepared_apps, site_root)

    privacy_src = apps_root / "privacy-policy.html"
    if privacy_src.is_file():
        shutil.copy2(privacy_src, site_root / "privacy-policy.html")

    print(
        f"Generated {len(prepared_apps)} app pages at {apps_out}, "
        f"plus sitemap.xml, robots.txt, feed.xml, and privacy-policy.html."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
