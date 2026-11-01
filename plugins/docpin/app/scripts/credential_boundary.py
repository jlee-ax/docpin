from __future__ import annotations

import base64
import binascii
import os
import re
from typing import Final

_BEARER_RE: Final = re.compile(
    r"\b(?P<header>Authorization\s*:\s*)?Bearer\s+(?P<value>[A-Za-z0-9._~+/=-]{1,512})",
    re.IGNORECASE,
)
_BASIC_RE: Final = re.compile(r"(?i)\bBasic\s+([A-Za-z0-9+/]{4,}={0,2})(?=$|[^A-Za-z0-9+/=])")
_ASSIGNMENT_RE: Final = re.compile(
    r"(?:^|[^A-Za-z0-9_])"
    r"(?P<key_quote>[\"']?)"
    r"(?P<key>x[ \t_-]*api[ \t_-]*key|app[ \t_-]*token|docpin[ \t_-]*app[ \t_-]*token|"
    r"openai[ \t_-]*api[ \t_-]*key|api[ \t_-]*key|access[ \t_-]*token|"
    r"refresh[ \t_-]*token|auth[ \t_-]*token|id[ \t_-]*token|api[ \t_-]*token|"
    r"authorization|token|secret|[A-Za-z][A-Za-z0-9_-]{0,80})"
    r"(?P=key_quote)(?P<before>\s*)(?P<separator>[:=])(?P<after>\s*)"
    r"(?P<value_quote>[\"'`]?)"
    r"(?P<value>[^\s\"'`;,)\]}]{1,512})(?P=value_quote)",
    re.IGNORECASE,
)
_EXPLICIT_KEYS: Final = frozenset(
    {
        "x_api_key",
        "app_token",
        "docpin_app_token",
        "openai_api_key",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "auth_token",
        "id_token",
        "api_token",
        "authorization",
        "token",
        "secret",
    }
)
_KNOWN_SECRET_ENV: Final = (
    "APP_TOKEN",
    "DOCPIN_APP_TOKEN",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
)

_STRICT_AUTH_MARKER_RE: Final = re.compile(r"(?i)\b(?:Authorization|Bearer)\b")
_STRICT_SECRET_KEY_RE: Final = re.compile(
    r"(?:^|_)(?:password|passwd|passphrase|secret|private_key|credentials?)(?:$|_)"
)


def _placeholder(value: str) -> bool:
    token = value.strip()
    return bool(
        re.fullmatch(r"\$\{?[A-Z][A-Z0-9_]*\}?", token)
        or re.fullmatch(
            r"(?:client|example|placeholder|redacted|string|word|value|variable|identifier|parameter|field|name)"
            r"(?:[_-]?(?:name|value|\d+))?",
            token,
            re.IGNORECASE,
        )
        or re.fullmatch(r"client[_-]?setting", token, re.IGNORECASE)
        or re.fullmatch(r"(?:your|example)[_-]?(?:api[_-]?key|token|secret)", token, re.IGNORECASE)
    )


def _credential_shaped(value: str) -> bool:
    token = re.sub(r"[.,;:!?]+$", "", value)
    if not token or len(token) > 512 or _placeholder(token):
        return False
    if re.fullmatch(r"(?:sk-|gh[oprsu]_|xox[baprs]-|eyJ)[A-Za-z0-9._~+/=-]+", token):
        return True
    if re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
        return True
    if len(token) >= 6 and re.search(r"[A-Za-z]", token) and re.search(r"[0-9~+/=]", token):
        return True
    if re.fullmatch(r"\d{6,}|[A-Z]{6,}", token):
        return True
    return len(token) >= 24 and bool(re.search(r"[a-z]", token) and re.search(r"[A-Z]", token))


def _basic_is_credential(match: re.Match[str]) -> bool:
    token = match.group(1)
    try:
        decoded = base64.b64decode(token + "=" * (-len(token) % 4), validate=True)
    except (binascii.Error, ValueError):
        return False
    return b":" in decoded


def _bearer_is_credential(text: str, match: re.Match[str]) -> bool:
    line_end = text.find("\n", match.end())
    suffix = text[match.end():line_end if line_end >= 0 else len(text)].lstrip()
    raw_token = match.group("value")
    token = re.sub(r"[.,;:!?]+$", "", raw_token)
    if match.group("header"):
        return True
    if _credential_shaped(token):
        return True
    if re.match(r"(?:Authorization\s*:|Bearer\s+|Basic\s+)", suffix, re.IGNORECASE):
        return True
    return not bool(re.match(r"[^\W\d_][\w-]*(?:\s+|[.,;!?)]*$)", suffix, re.UNICODE))


def _assignment_key(match: re.Match[str]) -> str:
    original_key = match.group("key")
    key = re.sub(r"[ \t-]+", "_", original_key.lower())
    if key not in _EXPLICIT_KEYS and _STRICT_SECRET_KEY_RE.search(key) is None:
        camel_key = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", original_key)
        key = re.sub(r"[ \t-]+", "_", camel_key.lower())
    return key


def _assignment_key_is_sensitive(match: re.Match[str]) -> bool:
    key = _assignment_key(match)
    return key in _EXPLICIT_KEYS or _STRICT_SECRET_KEY_RE.search(key) is not None


def _assignment_is_credential(text: str, match: re.Match[str]) -> bool:
    key = _assignment_key(match)
    value = re.sub(r"[.,;:!?]+$", "", match.group("value"))
    if key == "authorization" and value.lower() == "bearer":
        return False
    placeholder = _placeholder(value)
    if key in {"token", "secret"}:
        if placeholder:
            return False
        if (
            match.group("separator") == "="
            or _credential_shaped(value)
            or re.search(r"[_-]|(?<=[a-z])(?=[A-Z])", value)
        ):
            return True
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        prefix = text[line_start:match.start()].strip()
        suffix = text[match.end():line_end if line_end >= 0 else len(text)]
        suffix = re.sub(r"\[[^\]\n]{1,160}\]", "", suffix).strip(" \t.,;:!?")
        return not prefix and not suffix
    strict_secret_key = _STRICT_SECRET_KEY_RE.search(key) is not None
    if key not in _EXPLICIT_KEYS and not strict_secret_key:
        return False
    if strict_secret_key:
        return not placeholder
    return not (
        placeholder
        and match.group("before")
        and match.group("after")
    )


def _known_secrets() -> tuple[str, ...]:
    return tuple(
        value
        for name in _KNOWN_SECRET_ENV
        if len(value := os.environ.get(name, "")) >= 4 and not _placeholder(value)
    )


def contains_auth_credential(text: str) -> bool:
    if any(secret in text for secret in _known_secrets()):
        return True
    if any(_basic_is_credential(match) for match in _BASIC_RE.finditer(text)):
        return True
    if any(_bearer_is_credential(text, match) for match in _BEARER_RE.finditer(text)):
        return True
    return any(_assignment_is_credential(text, match) for match in _ASSIGNMENT_RE.finditer(text))


def redact_auth_credentials(text: str, replacement: str) -> str:
    value = text
    for secret in _known_secrets():
        value = value.replace(secret, replacement)
    value = _BASIC_RE.sub(lambda match: replacement if _basic_is_credential(match) else match.group(0), value)
    value = _BEARER_RE.sub(
        lambda match: replacement if _bearer_is_credential(match.string, match) else match.group(0),
        value,
    )

    def replace_assignment(match: re.Match[str]) -> str:
        if not _assignment_is_credential(match.string, match):
            return match.group(0)
        prefix_length = match.start("key") - match.start()
        return f"{match.group(0)[:prefix_length]}{replacement}"

    return _ASSIGNMENT_RE.sub(replace_assignment, value)


def redact_auth_metadata(text: str, replacement: str) -> str:
    value = redact_auth_credentials(text, replacement)
    value = _BASIC_RE.sub(lambda match: replacement if _basic_is_credential(match) else match.group(0), value)
    value = _BEARER_RE.sub(replacement, value)
    value = _ASSIGNMENT_RE.sub(
        lambda match: replacement if _assignment_key_is_sensitive(match) else match.group(0),
        value,
    )
    return _STRICT_AUTH_MARKER_RE.sub(replacement, value)
