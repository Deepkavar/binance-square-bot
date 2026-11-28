"""Official Binance Square OpenAPI client (publishing + presigned S3 media upload)."""

import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

BASE_URL_V1 = "https://www.binance.com/bapi/composite/v1/public/pgc/openApi"
BASE_URL_V2 = "https://www.binance.com/bapi/composite/v2/public/pgc/openApi"
POLL_INTERVAL_SECONDS = 3
MAX_POLL_RETRIES = 12

FORBIDDEN_DERIVATIVE_TERMS = [
    r"\bfutures?\b",
    r"\bperpetual\b",
    r"\bperps?\b",
    r"\bleverage\b",
    r"\b\d+x\b",
    r"\bmargin\s+trade\b",
    r"\boptions?\s+(call|put|chain|contract)\b",
    r"\bcall\s+option\b",
    r"\bput\s+option\b",
]

ERROR_CODE_HELP = {
    "220003": "Square OpenAPI key not found or invalid.",
    "220004": "Square OpenAPI key expired — generate a fresh key in Binance Square Creator Center.",
    "220009": "Daily OpenAPI post limit (100 posts/day) exceeded.",
    "220014": "Daily OpenAPI upload limit (400 uploads/day) exceeded.",
    "20002": "Sensitive words detected by Binance Square moderation.",
    "20022": "Sensitive words detected by Binance Square moderation.",
    "20013": "Content length exceeded Binance Square limits.",
    "20020": "Post body must not be empty.",
    "220011": "Post body must not be empty.",
    "220094": "Too many hashtags — keep at most 3 hashtags per Binance Square post.",
    "220095": "Too many $COIN cashtags — keep at most 3 $COIN tags per Binance Square post.",
    "30008": "Account or device posting restriction on Binance Square.",
    "2000001": "Account posting restriction on Binance Square.",
    "2000002": "Device posting restriction on Binance Square.",
}


class BinanceSquareError(Exception):
    """Raised when Binance Square OpenAPI rejects an upload or post."""

    def __init__(self, message: str, code: Optional[str] = None):
        super().__init__(message)
        self.code = code


def enforce_hashtag_limit(text: str, max_hashtags: int = 3) -> str:
    """Prevent Binance [220094] by converting #1 rank numbers and capping hashtags at <= 3."""
    normalized = re.sub(r"(?<!\w)#(\d+)\b", r"No.\1", text)
    seen = 0

    def _cap_tag(match: re.Match) -> str:
        nonlocal seen
        seen += 1
        return match.group(0) if seen <= max_hashtags else match.group(1)

    return re.sub(r"(?<!\w)#([A-Za-z][A-Za-z0-9_]*)", _cap_tag, normalized)


def enforce_cashtag_limit(text: str, primary_symbol: str = "", max_cashtags: int = 3) -> str:
    """Prevent Binance [220095] by limiting alphabetic $COIN cashtags while preserving $price numbers."""
    allowed = []
    if primary_symbol:
        allowed.append(primary_symbol.strip().upper().lstrip("$"))

    def _cap_cashtag(match: re.Match) -> str:
        sym = match.group(1)
        up = sym.upper()
        if up in allowed:
            return match.group(0)
        if len(allowed) < max_cashtags:
            allowed.append(up)
            return match.group(0)
        return sym

    return re.sub(r"(?<![A-Za-z0-9$])\$([A-Za-z][A-Za-z0-9]{0,14})\b", _cap_cashtag, text)


def validate_post_compliance(body_text: str, coin_symbol: str = "", spot_only: bool = True) -> str:
    """Validate text against Spot-only rule, $COIN tag presence, hashtag & cashtag limits, and length."""
    text = (body_text or "").strip()
    if not text:
        raise ValueError("Post body text cannot be empty.")

    if spot_only:
        for pattern in FORBIDDEN_DERIVATIVE_TERMS:
            if re.search(pattern, text, flags=re.IGNORECASE):
                raise ValueError(f"Post violates Spot-Only rule (matched pattern: {pattern}).")

    if coin_symbol:
        clean_sym = coin_symbol.strip().upper().lstrip("$")
        if f"${clean_sym}" not in text.upper():
            text = f"${clean_sym}\n\n{text}"

    text = enforce_cashtag_limit(text, coin_symbol, max_cashtags=3)
    text = enforce_hashtag_limit(text, max_hashtags=3)

    # Ensure length fits well within Binance Square short post bounds
    if len(text) > 1950:
        text = text[:1940].rstrip() + "..."
    return text


def _get_proxies() -> Optional[Dict[str, str]]:
    proxy = (os.environ.get("BINANCE_PROXY_URL") or os.environ.get("HTTPS_PROXY") or "").strip()
    if not proxy:
        return None
    return {"http": proxy, "https": proxy}


def _post_open_api(endpoint: str, api_key: str, payload: Dict[str, Any], base_url: str = BASE_URL_V2) -> Dict[str, Any]:
    if not api_key or not api_key.strip():
        raise BinanceSquareError("Missing Binance Square OpenAPI key.")

    url = f"{base_url}{endpoint}"
    headers = {
        "X-Square-OpenAPI-Key": api_key.strip(),
        "Content-Type": "application/json",
        "clienttype": "binanceSkill",
    }
    resp = requests.post(url, headers=headers, json=payload, proxies=_get_proxies(), timeout=25)

    if resp.status_code == 451:
        raise BinanceSquareError(
            "Binance Square returned HTTP 451 (restricted cloud/US IP). "
            "Add a non-US BINANCE_PROXY_URL secret in GitHub Actions or use a non-US self-hosted runner."
        )

    if endpoint == "/content/add" and resp.status_code == 504:
        return {"id": None, "shareLink": None, "publishStatus": "success_without_post_id"}

    try:
        data = resp.json()
    except Exception as exc:
        raise BinanceSquareError(
            f"Binance Square returned non-JSON HTTP {resp.status_code}: {resp.text[:250]}"
        ) from exc

    code = str(data.get("code", ""))
    if code != "000000":
        hint = ERROR_CODE_HELP.get(code, "")
        msg = data.get("message") or "Unknown API error"
        full_msg = f"Binance API [{code}]: {msg}" + (f" ({hint})" if hint else "")
        raise BinanceSquareError(full_msg, code=code)

    return data.get("data") or {}


def upload_image(api_key: str, image_path: Path) -> str:
    """Upload a chart PNG via Binance Square's 3-step presigned S3 workflow."""
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Chart image not found: {path}")

    content_type, _ = mimetypes.guess_type(str(path))
    content_type = content_type or "image/png"

    presign = _post_open_api(
        "/image/presignedUrl",
        api_key,
        {"imageName": path.name},
        base_url=BASE_URL_V2,
    )
    presigned_url = presign.get("presignedUrl")
    file_ticket = presign.get("fileTicket")
    if not presigned_url or not file_ticket:
        raise BinanceSquareError("Presigned URL response missing presignedUrl or fileTicket.")

    img_bytes = path.read_bytes()
    s3_resp = requests.put(
        presigned_url,
        headers={"Content-Type": content_type},
        data=img_bytes,
        proxies=_get_proxies(),
        timeout=30,
    )
    if not s3_resp.ok:
        raise BinanceSquareError(f"S3 image upload failed: HTTP {s3_resp.status_code} {s3_resp.reason}")

    for _ in range(MAX_POLL_RETRIES):
        status_data = _post_open_api(
            "/image/imageStatus",
            api_key,
            {"fileTicket": file_ticket},
            base_url=BASE_URL_V2,
        )
        status = status_data.get("status")
        if status == 1:
            img_url = status_data.get("imageUrl")
            if not img_url:
                raise BinanceSquareError("Image status ready=1 but imageUrl missing.")
            return img_url
        if status == 2:
            raise BinanceSquareError(
                f"Binance image processing failed: {status_data.get('failedReason', 'unknown')}"
            )
        time.sleep(POLL_INTERVAL_SECONDS)

    raise BinanceSquareError("Image processing status polling timed out.")


def publish_post(
    api_key: str,
    body_text: str,
    coin_symbol: str = "",
    image_paths: Optional[List[Path]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Publish a short post (with optional 15m chart image) to Binance Square."""
    clean_text = validate_post_compliance(body_text, coin_symbol=coin_symbol, spot_only=True)

    if dry_run:
        return {
            "status": "dry_run",
            "id": None,
            "shareLink": None,
            "uploaded_image_url": None,
            "body_text": clean_text,
        }

    uploaded_urls: List[str] = []
    if image_paths:
        for img_path in image_paths[:4]:
            uploaded_urls.append(upload_image(api_key, Path(img_path)))

    payload: Dict[str, Any] = {
        "contentType": 1,
        "bodyTextOnly": clean_text,
    }
    if uploaded_urls:
        payload["imageList"] = uploaded_urls

    result = _post_open_api("/content/add", api_key, payload, base_url=BASE_URL_V1)
    post_id = result.get("id")
    share_link = result.get("shareLink") or (
        f"https://www.binance.com/square/post/{post_id}" if post_id else None
    )
    status = "success_without_post_id" if result.get("publishStatus") == "success_without_post_id" else "published"

    return {
        "status": status,
        "id": str(post_id) if post_id else None,
        "shareLink": share_link,
        "uploaded_image_url": uploaded_urls[0] if uploaded_urls else None,
        "body_text": clean_text,
    }
