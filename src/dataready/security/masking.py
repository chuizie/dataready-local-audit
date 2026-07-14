"""Central masking and synthetic-sensitive-value detection policy."""

from __future__ import annotations

import hashlib
import re
from typing import Final

from dataready.models import EvidenceMode

PHONE_PATTERN: Final = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
EMAIL_PATTERN: Final = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")
ID_CARD_PATTERN: Final = re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)")
BANK_CARD_PATTERN: Final = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
SENSITIVE_NAME_TERMS: Final = {
    "身份证": "id_card",
    "id_card": "id_card",
    "身份证号": "id_card",
    "手机号": "phone",
    "手机": "phone",
    "phone": "phone",
    "mobile": "phone",
    "邮箱": "email",
    "email": "email",
    "住址": "address",
    "地址": "address",
    "address": "address",
    "银行卡": "bank_card",
    "bank_card": "bank_card",
    "姓名": "name",
    "name": "name",
    "人脸": "biometric",
    "face": "biometric",
}


def safe_value_hash(value: object, *, context: str = "dataready") -> str:
    """Hash a value with a fixed domain separator; never log the input."""

    payload = f"{context}\x1f{value}".encode("utf-8", errors="replace")
    return hashlib.sha256(payload).hexdigest()


def detect_sensitive_kind(column_name: str, samples: list[str] | None = None) -> str | None:
    """Return a candidate sensitive kind from names or high-confidence patterns."""

    normalized = column_name.strip().casefold()
    for term, kind in SENSITIVE_NAME_TERMS.items():
        if term.casefold() in normalized:
            return kind
    for sample in samples or []:
        text = sample.strip()
        if PHONE_PATTERN.fullmatch(text):
            return "phone"
        if EMAIL_PATTERN.fullmatch(text):
            return "email"
        if ID_CARD_PATTERN.fullmatch(text):
            return "id_card"
        if BANK_CARD_PATTERN.fullmatch(text):
            return "bank_card"
    return None


def _mask_phone(text: str) -> str:
    return f"{text[:3]}****{text[-4:]}" if len(text) >= 7 else "[PHONE MASKED]"


def _mask_email(text: str) -> str:
    local, separator, domain = text.partition("@")
    if not separator:
        return "[EMAIL MASKED]"
    return f"{local[:1]}***@{domain}"


def _mask_id(text: str) -> str:
    return f"{text[:3]}***********{text[-4:]}" if len(text) >= 8 else "[ID MASKED]"


def mask_value(
    value: object,
    *,
    mode: EvidenceMode = EvidenceMode.MASKED,
    sensitive_kind: str | None = None,
) -> str | None:
    """Render one evidence value according to the configured evidence mode."""

    if mode is EvidenceMode.NONE:
        return None
    text = str(value)
    if mode is EvidenceMode.RAW_LOCAL:
        return text[:2000]
    if sensitive_kind == "phone" or PHONE_PATTERN.fullmatch(text.strip()):
        return _mask_phone(text.strip())
    if sensitive_kind == "email" or EMAIL_PATTERN.fullmatch(text.strip()):
        return _mask_email(text.strip())
    if sensitive_kind in {"id_card", "bank_card", "identifier"}:
        return _mask_id(text.strip())
    if len(text) > 80:
        digest = safe_value_hash(text, context="long-text")[:12]
        return f"[TEXT length={len(text)} sha256={digest}...]"
    if len(text) <= 2:
        return "*" * len(text)
    if len(text) <= 6:
        return f"{text[:1]}***{text[-1:]}"
    return f"{text[:2]}***{text[-2:]}"
