# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/security/secret_scanner.py - Curated high-confidence secret scanner and redactor.

"""Client-side secret scanner and redactor for persistent memory and logs.

Uses curated high-confidence prefix rules (near-zero false positives) so API keys,
tokens, and private keys are never persisted into `MEMORY.md` or `SessionMemory`.
Matched secret values are never returned or logged.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

_ANT_KEY_PFX = "-".join(("sk", "ant", "api"))

_SPECIAL_CASE: dict[str, str] = {
    "aws": "AWS",
    "gcp": "GCP",
    "api": "API",
    "pat": "PAT",
    "ad": "AD",
    "tf": "TF",
    "oauth": "OAuth",
    "npm": "NPM",
    "pypi": "PyPI",
    "jwt": "JWT",
    "github": "GitHub",
    "gitlab": "GitLab",
    "openai": "OpenAI",
    "nvidia": "NVIDIA",
    "digitalocean": "DigitalOcean",
    "huggingface": "HuggingFace",
    "hashicorp": "HashiCorp",
    "sendgrid": "SendGrid",
}

_SECRET_RULE_SPECS: tuple[tuple[str, str, int], ...] = (
    # Cloud providers
    ("aws-access-token", r"\b((?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16})\b", 0),
    ("gcp-api-key", r"""\b(AIza[\w-]{35})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("azure-ad-client-secret", r"""(?:^|[\\'"`\s>=:(,)])([a-zA-Z0-9_~.]{3}\dQ~[a-zA-Z0-9_~.-]{31,34})(?:$|[\\'"`\s<),])""", 0),
    ("digitalocean-pat", r"""\b(dop_v1_[a-f0-9]{64})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("digitalocean-access-token", r"""\b(doo_v1_[a-f0-9]{64})(?:[`'"\s;]|\\[nr]|$)""", 0),
    # AI APIs
    ("anthropic-api-key", rf"""\b({_ANT_KEY_PFX}03-[a-zA-Z0-9_\-]{{93}}AA)(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("anthropic-admin-api-key", r"""\b(sk-ant-admin01-[a-zA-Z0-9_\-]{93}AA)(?:[`'"\s;]|\\[nr]|$)""", 0),
    (
        "openai-api-key",
        r"""\b(sk-(?:proj|svcacct|admin)-(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})T3BlbkFJ(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})\b|sk-[a-zA-Z0-9]{20}T3BlbkFJ[a-zA-Z0-9]{20})(?:[`'"\s;]|\\[nr]|$)""",
        0,
    ),
    ("nvidia-api-key", r"""\b(nvapi-[a-zA-Z0-9_\-]{40,})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("huggingface-access-token", r"""\b(hf_[a-zA-Z]{34})(?:[`'"\s;]|\\[nr]|$)""", 0),
    # Version control
    ("github-pat", r"(ghp_[0-9a-zA-Z]{36})", 0),
    ("github-fine-grained-pat", r"(github_pat_\w{82})", 0),
    ("github-app-token", r"((?:ghu|ghs)_[0-9a-zA-Z]{36})", 0),
    ("github-oauth", r"(gho_[0-9a-zA-Z]{36})", 0),
    ("github-refresh-token", r"(ghr_[0-9a-zA-Z]{36})", 0),
    ("gitlab-pat", r"(glpat-[\w-]{20})", 0),
    ("gitlab-deploy-token", r"(gldt-[0-9a-zA-Z_\-]{20})", 0),
    # Communication
    ("slack-bot-token", r"(xoxb-[0-9]{10,13}-[0-9]{10,13}[a-zA-Z0-9-]*)", 0),
    ("slack-user-token", r"(xox[pe](?:-[0-9]{10,13}){3}-[a-zA-Z0-9-]{28,34})", 0),
    ("slack-app-token", r"(xapp-\d-[A-Z0-9]+-\d+-[a-z0-9]+)", re.IGNORECASE),
    ("twilio-api-key", r"\b(SK[0-9a-fA-F]{32})\b", 0),
    ("sendgrid-api-token", r"""\b(SG\.[a-zA-Z0-9=_\-.]{66})(?:[`'"\s;]|\\[nr]|$)""", 0),
    # Dev tooling
    ("npm-access-token", r"""\b(npm_[a-zA-Z0-9]{36})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("pypi-upload-token", r"(pypi-AgEIcHlwaS5vcmc[\w-]{50,1000})", 0),
    ("databricks-api-token", r"""\b(dapi[a-f0-9]{32}(?:-\d)?)(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("hashicorp-tf-api-token", r"([a-zA-Z0-9]{14}\.atlasv1\.[a-zA-Z0-9\-_=]{60,70})", 0),
    ("pulumi-api-token", r"""\b(pul-[a-f0-9]{40})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("postman-api-token", r"""\b(PMAK-[a-fA-F0-9]{24}-[a-fA-F0-9]{34})(?:[`'"\s;]|\\[nr]|$)""", 0),
    # Observability
    ("grafana-api-key", r"""\b(eyJrIjoi[A-Za-z0-9+/]{70,400}={0,3})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("grafana-cloud-api-token", r"""\b(glc_[A-Za-z0-9+/]{32,400}={0,3})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("grafana-service-account-token", r"""\b(glsa_[A-Za-z0-9]{32}_[A-Fa-f0-9]{8})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("sentry-user-token", r"""\b(sntryu_[a-f0-9]{64})(?:[`'"\s;]|\\[nr]|$)""", 0),
    # Payment / commerce
    ("stripe-access-token", r"""\b((?:sk|rk)_(?:test|live|prod)_[a-zA-Z0-9]{10,99})(?:[`'"\s;]|\\[nr]|$)""", 0),
    ("shopify-access-token", r"(shpat_[a-fA-F0-9]{32})", 0),
    ("shopify-shared-secret", r"(shpss_[a-fA-F0-9]{32})", 0),
    # Crypto
    (
        "private-key",
        r"(-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----[\s\S-]{64,}?-----END[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----)",
        re.IGNORECASE,
    ),
)

_COMPILED_RULES: list[tuple[str, re.Pattern[str]]] | None = None


@dataclass(frozen=True, slots=True)
class SecretMatch:
    rule_id: str
    label: str


def _get_rules() -> list[tuple[str, re.Pattern[str]]]:
    global _COMPILED_RULES
    if _COMPILED_RULES is None:
        _COMPILED_RULES = [(rid, re.compile(src, flags)) for rid, src, flags in _SECRET_RULE_SPECS]
    return _COMPILED_RULES


def get_secret_label(rule_id: str) -> str:
    """Convert a kebab-case rule ID to a human-readable label (e.g. `github-pat` -> `GitHub PAT`)."""
    return " ".join(_SPECIAL_CASE.get(part, part.capitalize()) for part in rule_id.split("-"))


def scan_for_secrets(content: str) -> list[SecretMatch]:
    """Scan `content` for high-confidence credentials. Never returns matched secret values."""
    if not content:
        return []
    matches: list[SecretMatch] = []
    seen: set[str] = set()
    for rid, pattern in _get_rules():
        if rid in seen:
            continue
        if pattern.search(content):
            seen.add(rid)
            matches.append(SecretMatch(rule_id=rid, label=get_secret_label(rid)))
    return matches


def redact_secrets(content: str) -> str:
    """Replace any matched secret tokens in-place with `[REDACTED]`, preserving surrounding delimiters."""
    if not content:
        return content
    out = content
    for _rid, pattern in _get_rules():
        def _sub(m: re.Match[str]) -> str:
            if m.lastindex and m.group(1):
                return m.group(0).replace(m.group(1), "[REDACTED]", 1)
            return "[REDACTED]"

        out = pattern.sub(_sub, out)
    return out
