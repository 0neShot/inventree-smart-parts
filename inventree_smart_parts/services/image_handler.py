"""
Image Handler
==============
Robust download, validation and attachment of product images
from distributor APIs to InvenTree parts.

Features:
- Multi-source fallback (tries each distributor's image URL)
- Only images that InvenTree can use are accepted, the format is detected
- File-size limits (skip oversized or tiny files)
- Retry with exponential backoff
"""

import io
import os
import logging
import tempfile
import time
from typing import Optional, List, Dict, Tuple
from dataclasses import dataclass
from urllib.parse import urlparse

import requests
from PIL import Image
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger("inventree_smart_parts.services.image_handler")

# ═══════════════════════════════════════════════════════════════════
#  Config
# ═══════════════════════════════════════════════════════════════════

MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10 MB
MIN_IMAGE_SIZE = 512  # 512 bytes (skip tiny/corrupt)
DOWNLOAD_TIMEOUT = 15  # seconds
MAX_SEARCH_TIME = 30  # seconds, then no other distributor is tried
MAX_RETRIES = 2

# The formats that InvenTree can make thumbnails of, by their name in Pillow
EXTENSIONS = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "GIF": ".gif",
    "BMP": ".bmp",
}


# ═══════════════════════════════════════════════════════════════════
#  Result
# ═══════════════════════════════════════════════════════════════════


@dataclass
class ImageResult:
    success: bool = False
    source_url: str = ""
    file_ext: str = ""
    file_size: int = 0
    message: str = ""


# ═══════════════════════════════════════════════════════════════════
#  Session
# ═══════════════════════════════════════════════════════════════════

# Domains that use Akamai/bot-detection that blocks browser-like UAs
# – for these, we use minimal headers instead.
_MINIMAL_UA_HOSTS = {"www.mouser.com", "mouser.com", "eu.mouser.com", "www.mouser.de"}


def _is_minimal_ua_host(host: str) -> bool:
    """Return True if host is known to block full browser UAs (e.g. Mouser/Akamai)."""
    h = host.lower()
    return "mouser." in h or h in _MINIMAL_UA_HOSTS


def _make_session(minimal: bool = False) -> requests.Session:
    """Create a requests session with retry strategy.

    Args:
        minimal: If True, use a minimal User-Agent (no Referer).
                 Required for Akamai-protected hosts like Mouser.
    """
    session = requests.Session()
    retry = Retry(
        total=MAX_RETRIES,
        read=0,  # a server that did not answer in time would only do so again
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)

    if minimal:
        # Akamai (Mouser) blocks full browser fingerprints but allows simple UAs
        session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "image/jpeg, image/png, image/webp, image/*",
            }
        )
    else:
        # Full browser headers for DigiKey, LCSC, etc.
        session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )
    return session


# ═══════════════════════════════════════════════════════════════════
#  Core: Download & Validate
# ═══════════════════════════════════════════════════════════════════


def _find_ext(data: bytes) -> str:
    """Return the extension for the image, or "" if InvenTree cannot use it."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()  # fails if the content is broken
            return EXTENSIONS.get(image.format, "")
    except Exception:
        return ""


def download_image(url: str) -> Tuple[Optional[bytes], str, str]:
    """
    Download an image from a URL with validation.

    Automatically selects the right header strategy per host:
    - Akamai-protected (Mouser): minimal UA, no Referer
    - Others (DigiKey, LCSC): full browser UA + Referer, then also the minimal UA

    Returns:
        (image_bytes, file_extension, error_message)
        image_bytes is None on failure.
    """
    if not url or not url.startswith(("http://", "https://")):
        return None, "", f"Invalid URL: {url}"

    try:
        if not _is_minimal_ua_host(urlparse(url).netloc):
            data = _load(url, minimal=False)
            ext = _find_ext(data)
            if ext:
                return data, ext, ""
            logger.debug(f"No image from {url}, retrying with minimal UA")
        data = _load(url, minimal=True)
        ext = _find_ext(data)
        if ext:
            return data, ext, ""
        # Likely a page for bots, or a format such as SVG
        return None, "", "Not a usable image"
    except requests.exceptions.Timeout:
        return None, "", f"Timeout downloading image from {url}"
    except requests.exceptions.HTTPError as e:
        status = e.response.status_code if e.response is not None else "?"
        return None, "", f"HTTP {status} downloading image from {url}"
    except requests.exceptions.ConnectionError:
        return None, "", f"Connection failed for {url}"
    except Exception as e:
        return None, "", f"Image download error: {e}"


def _load(url: str, minimal: bool) -> bytes:
    """Return what the server answers, or raise ValueError if it is too large."""
    session = _make_session(minimal=minimal)
    if not minimal:
        # Set Referer for non-Akamai hosts (helps with hotlink protection)
        parsed = urlparse(url)
        session.headers["Referer"] = f"{parsed.scheme}://{parsed.netloc}/"

    with session.get(url, timeout=DOWNLOAD_TIMEOUT, stream=True) as resp:
        resp.raise_for_status()
        data = b""
        for chunk in resp.iter_content(chunk_size=65536):
            data += chunk
            if len(data) > MAX_IMAGE_SIZE:
                raise ValueError(f"Image larger than {MAX_IMAGE_SIZE} bytes")
    if len(data) < MIN_IMAGE_SIZE:
        raise ValueError(f"Image too small: {len(data)} bytes")
    return data


# ═══════════════════════════════════════════════════════════════════
#  Multi-Source Fallback
# ═══════════════════════════════════════════════════════════════════


def download_best_image(
    image_urls: List[Dict],
) -> Tuple[Optional[bytes], str, str, str]:
    """
    Try each image URL in order until one succeeds.

    Returns:
        (image_bytes, file_extension, source_name, error_summary)
    """
    errors = []
    started = time.monotonic()

    for entry in image_urls:
        if time.monotonic() - started > MAX_SEARCH_TIME:
            errors.append("Stopped, because it took too long")
            break
        url = entry["url"]
        source = entry["source"]
        logger.info(f"Trying image from {source}: {url[:80]}...")

        data, ext, err = download_image(url)
        if data:
            logger.info(f"Image downloaded from {source}: {len(data)} bytes ({ext})")
            return data, ext, source, ""
        else:
            logger.debug(f"Image failed from {source}: {err}")
            errors.append(f"{source}: {err}")

    summary = "; ".join(errors) if errors else "No image URLs available"
    return None, "", "", summary


# ═══════════════════════════════════════════════════════════════════
#  InvenTree Integration
# ═══════════════════════════════════════════════════════════════════


def attach_image_to_part(
    part, image_data: bytes, ext: str, source: str = ""
) -> ImageResult:
    """
    Attach downloaded image data to an InvenTree Part.

    Args:
        part: InvenTree Part model instance
        image_data: Raw image bytes
        ext: File extension (e.g. '.jpg')
        source: Source name for logging
    """
    try:
        from django.core.files import File

        # Write to temp file
        with tempfile.NamedTemporaryFile(
            suffix=ext, delete=False, prefix="smartparts_img_"
        ) as tmp:
            tmp.write(image_data)
            tmp_path = tmp.name

        try:
            filename = f"part_{part.pk}{ext}"
            with open(tmp_path, "rb") as f:
                part.image.save(filename, File(f), save=True)

            logger.info(
                f"Attached image to Part {part.pk} "
                f"({len(image_data)} bytes, {ext}, from {source})"
            )
            return ImageResult(
                success=True,
                source_url=source,
                file_ext=ext,
                file_size=len(image_data),
                message=f"Image attached ({len(image_data)} bytes from {source})",
            )
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    except Exception as e:
        logger.error(f"Failed to attach image to Part {part.pk}: {e}", exc_info=True)
        return ImageResult(
            success=False,
            message=f"Attach failed: {e}",
        )


def attach_datasheet_to_part(part, datasheet_url: str, user=None) -> bool:
    """Attach a datasheet link to an InvenTree Part as an Attachment.

    InvenTree's Attachment model uses model_type as a CharField
    containing the lowercase model class name (e.g. 'part').
    """
    if not datasheet_url:
        return False

    try:
        from common.models import Attachment

        # model_type is a CharField with the lowercase class name
        model_type_str = part.__class__.__name__.lower()  # → 'part'

        obj, created = Attachment.objects.get_or_create(
            model_type=model_type_str,
            model_id=part.pk,
            link=datasheet_url,
            defaults={
                "comment": "Datasheet (auto-imported by SmartParts)",
                "upload_user": user,
            },
        )
        if created:
            logger.info(f"Attached datasheet to Part {part.pk}: {datasheet_url[:80]}")
        else:
            logger.debug(f"Datasheet already attached to Part {part.pk}")
        return True

    except Exception as e:
        logger.warning(f"Failed to attach datasheet to Part {part.pk}: {e}")
        return False


# ═══════════════════════════════════════════════════════════════════
#  High-Level API (used by part_creator)
# ═══════════════════════════════════════════════════════════════════


def download_part_image(part_data) -> Tuple[Optional[bytes], str, str]:
    """
    Download the best available image, for attach_image_to_part. Can take long, so
    this must not run while other imports wait.

    The distributors are tried in the order of the settings, see merge_part_data.

    Args:
        part_data: PartData instance (has image_url and raw_data)

    Returns:
        (image_bytes, file_extension, source_name), image_bytes is None on failure
    """
    urls = []
    seen = set()

    for entry in part_data.raw_data.get("source_image_urls", []):
        img = entry.get("url", "")
        if img and img not in seen:
            urls.append({"url": img, "source": entry.get("source", "unknown")})
            seen.add(img)

    # A part from a single distributor was not merged
    if part_data.image_url and part_data.image_url not in seen:
        urls.append(
            {"url": part_data.image_url, "source": part_data.source or "merged"}
        )
        seen.add(part_data.image_url)

    data, ext, source, err = download_best_image(urls)
    if not data:
        logger.info(f"Image not available for {part_data.mpn}: {err}")
    return data, ext, source
