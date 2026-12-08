from __future__ import annotations

from dataclasses import dataclass, field
from typing import List
from urllib.parse import urlparse


@dataclass(frozen=True)
class SiteApplyAdapter:
    """Declarative CSS selector strategy for a job board's application form."""

    site_name: str
    open_form_selectors: List[str] = field(default_factory=list)
    cover_letter_selectors: List[str] = field(default_factory=list)
    file_input_selectors: List[str] = field(default_factory=list)
    name_selectors: List[str] = field(default_factory=list)
    email_selectors: List[str] = field(default_factory=list)
    phone_selectors: List[str] = field(default_factory=list)
    submit_selectors: List[str] = field(default_factory=list)
    captcha_selectors: List[str] = field(
        default_factory=lambda: [
            "iframe[src*='recaptcha']",
            "iframe[src*='hcaptcha']",
            "iframe[src*='challenges.cloudflare.com']",
            ".g-recaptcha",
            ".h-captcha",
            "#cf-turnstile",
        ]
    )
    login_wall_selectors: List[str] = field(
        default_factory=lambda: [
            "form[action*='login'] input[type='password']",
            "input[name='password']:visible",
        ]
    )


DJINNI_ADAPTER = SiteApplyAdapter(
    site_name="djinni",
    open_form_selectors=[
        "button:has-text('Відгукнутися')",
        "a:has-text('Відгукнутися')",
        "button:has-text('Apply')",
        "a:has-text('Apply for this job')",
    ],
    cover_letter_selectors=[
        "textarea[name='message']",
        "textarea#message",
        "textarea[placeholder*='Повідомлення']",
        "textarea",
    ],
    file_input_selectors=[
        "input[type='file'][name*='cv']",
        "input[type='file'][name*='resume']",
        "input[type='file']",
    ],
    submit_selectors=[
        "button[type='submit']:has-text('Надіслати')",
        "button[type='submit']:has-text('Відгукнутися')",
        "button[type='submit']:has-text('Send')",
        "button[type='submit']",
    ],
)

DOU_ADAPTER = SiteApplyAdapter(
    site_name="dou",
    open_form_selectors=[
        "a#reply-btn-id",
        "button:has-text('Відгукнутися')",
        "a:has-text('Відгукнутися на вакансію')",
    ],
    cover_letter_selectors=[
        "textarea[name='descr']",
        "textarea[name='cover_letter']",
        "textarea",
    ],
    file_input_selectors=[
        "input[type='file'][name='cv']",
        "input[type='file']",
    ],
    name_selectors=[
        "input[name='name']",
        "input[name='full_name']",
    ],
    email_selectors=[
        "input[type='email']",
        "input[name='email']",
    ],
    phone_selectors=[
        "input[type='tel']",
        "input[name='phone']",
    ],
    submit_selectors=[
        "input[type='submit']",
        "button[type='submit']:has-text('Надіслати')",
        "button[type='submit']",
    ],
)

WORK_UA_ADAPTER = SiteApplyAdapter(
    site_name="work.ua",
    open_form_selectors=[
        "a:has-text('Відгукнутися')",
        "button:has-text('Відгукнутися')",
        "#apply-button",
    ],
    cover_letter_selectors=[
        "textarea[name='comment']",
        "textarea[name='cover_letter']",
        "textarea[name='text']",
        "textarea",
    ],
    file_input_selectors=[
        "input[type='file'][name*='file']",
        "input[type='file'][name*='resume']",
        "input[type='file']",
    ],
    name_selectors=[
        "input[name='name']",
        "input[name='fio']",
    ],
    email_selectors=[
        "input[type='email']",
        "input[name='email']",
    ],
    phone_selectors=[
        "input[type='tel']",
        "input[name='phone']",
    ],
    submit_selectors=[
        "button[type='submit']:has-text('Надіслати')",
        "button[type='submit']:has-text('Відгукнутися')",
        "button[type='submit']",
    ],
)

GENERIC_ADAPTER = SiteApplyAdapter(
    site_name="generic",
    open_form_selectors=[
        "button:has-text('Apply')",
        "a:has-text('Apply')",
        "button:has-text('Відгукнутися')",
        "a:has-text('Відгукнутися')",
    ],
    cover_letter_selectors=[
        "textarea[name*='cover']",
        "textarea[name*='message']",
        "textarea[name*='letter']",
        "textarea",
    ],
    file_input_selectors=[
        "input[type='file']",
    ],
    name_selectors=[
        "input[name*='name']",
        "input[autocomplete='name']",
    ],
    email_selectors=[
        "input[type='email']",
        "input[name*='email']",
    ],
    phone_selectors=[
        "input[type='tel']",
        "input[name*='phone']",
    ],
    submit_selectors=[
        "button[type='submit']",
        "input[type='submit']",
    ],
)


def get_adapter_for_job(source: str, url: str) -> SiteApplyAdapter:
    """Resolve the best SiteApplyAdapter by source name or URL hostname."""
    src = (source or "").strip().lower()
    host = (urlparse(url).hostname or "").lower()

    if "djinni" in src or "djinni.co" in host:
        return DJINNI_ADAPTER
    if "dou" in src or "dou.ua" in host:
        return DOU_ADAPTER
    if "work" in src or "work.ua" in host:
        return WORK_UA_ADAPTER
    return GENERIC_ADAPTER
