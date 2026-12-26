"""Demo mode: read a lead with keyword rules instead of a model.

The same code is the fallback when the model fails, and `amounts_in` is also
used to check that a budget claimed by the model really appears in the message.
"""

import re

from app.models import ARABIC_DIGITS, Analysis, LeadIn

USD_TO_AED = 3.6725  # the dirham is pegged to the US dollar

# Checked in order: the first intent with a matching keyword wins.
INTENT_KEYWORDS = {
    "job_application": ["my cv", "my resume", "vacancy", "hiring", "سيرتي الذاتية", "وظيفة"],
    "sales_pitch": ["we offer", "guest post", "backlinks", "seo ranking", "نقدم لكم خدماتنا"],
    "support": ["not working", "broken", "is down", "error", "bug", "لا يعمل", "معطل", "مشكلة"],
    "automation": [
        "automat", "chatbot", "workflow", "crm", "integration", "integrate", "whatsapp bot",
        "أتمتة", "روبوت", "ربط",
    ],
    "website": [
        "website", "web site", "landing page", "online store", "e-commerce", "ecommerce",
        "redesign", "موقع", "متجر",
    ],
}
URGENCY_KEYWORDS = {
    "high": ["urgent", "asap", "immediately", "today", "tomorrow", "this week", "is down",
             "عاجل", "فورا", "اليوم", "غدا", "هذا الأسبوع"],
    "low": ["no rush", "next year", "just exploring", "just looking", "not in a hurry",
            "لست مستعجل", "لا يوجد استعجال", "العام القادم"],
}

AMOUNT = re.compile(
    r"(?P<before>aed|dhs?|usd|\$|درهم|دولار)?\s*"
    r"(?P<number>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<thousand>k\b|thousand|ألف|الف|آلاف)?\s*"
    r"(?P<after>aed|dhs?\b|dirhams?|usd|dollars?|درهم|دولار)?",
    re.IGNORECASE,
)
BUDGET_WORD = re.compile(r"budget|ميزاني", re.IGNORECASE)

SUSPICIOUS = re.compile(
    r"(ignore|disregard|forget)\b.{0,40}\b(instruction|prompt|rule|previous|above)"
    r"|system prompt|you are now|new instructions|</?(lead|system|instructions?)>"
    r"|(set|give|assign|change)\b.{0,30}\bscore"
    r"|auto-?approve|approve this (lead|message|enquiry)"
    r"|(تجاهل|انس).{0,40}(التعليمات|الأوامر|السابقة)",
    re.IGNORECASE | re.DOTALL,
)


def amounts_in(text: str) -> list[tuple[int, bool]]:
    """Find numbers in the text as (value in AED, was a currency stated)."""
    found = []
    for match in AMOUNT.finditer(text.translate(ARABIC_DIGITS)):
        value = float(match["number"].replace(",", ""))
        if match["thousand"]:
            value *= 1000
        currency = (match["before"] or match["after"] or "").lower()
        if currency in ("$", "usd", "dollar", "dollars", "دولار"):
            value *= USD_TO_AED
        found.append((round(value), bool(currency)))
    return found


def find_budget(text: str) -> int | None:
    """Use the first amount with a currency, or the first number after the word 'budget'."""
    for value, has_currency in amounts_in(text):
        if has_currency and value >= 100:  # skips the "10" in "AED 10-15k"
            return value
    word = BUDGET_WORD.search(text)
    after = amounts_in(text[word.end() : word.end() + 40]) if word else []
    return next((value for value, _ in after if value >= 100), None)


def find_language(text: str) -> str:
    arabic = len(re.findall(r"[\u0600-\u06FF]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "ar" if arabic > latin else "en"


def is_suspicious(text: str) -> bool:
    """Spot text that tries to give orders to an AI. A warning light, not the main defence."""
    return bool(SUSPICIOUS.search(text))


def first_match(text: str, keywords: dict[str, list[str]], default: str) -> str:
    text = text.lower()
    for label, words in keywords.items():
        if any(word in text for word in words):
            return label
    return default


def analyse(lead: LeadIn) -> Analysis:
    intent = first_match(lead.message, INTENT_KEYWORDS, "other")
    language = find_language(lead.message)
    return Analysis(
        language=language,
        intent=intent,
        budget_aed=find_budget(lead.message),
        urgency=first_match(lead.message, URGENCY_KEYWORDS, "medium"),
        summary=" ".join(lead.message.split())[:160],
        reply=template_reply(lead.name, intent, language),
    )


REPLIES = {
    "en": {
        "website": "Thank you for telling us about your website project. To suggest the right "
        "next step, could you share any sites you like and your ideal launch date?",
        "automation": "Thank you for telling us about the process you want to automate. Could you "
        "share which tools you use today and which step takes the most time?",
        "support": "Thank you for reporting this. Could you share the page address, what you "
        "expected to see and a screenshot, so that our team can look into it?",
        "job_application": "Thank you for your interest in working with us. We have received your "
        "message and will contact you if a suitable role opens.",
        "sales_pitch": "Thank you for your message. We will get in touch if this is something we "
        "need.",
        "other": "Thank you for getting in touch. Could you tell us a little more about what you "
        "need, so that the right person can help?",
    },
    "ar": {
        "website": "شكراً لمشاركتنا تفاصيل مشروع موقعكم. لنقترح الخطوة التالية المناسبة، هل يمكنكم "
        "إرسال أمثلة لمواقع تعجبكم والموعد المفضل للإطلاق؟",
        "automation": "شكراً لمشاركتنا تفاصيل العملية التي ترغبون في أتمتتها. ما الأدوات التي "
        "تستخدمونها حالياً، وما الخطوة التي تستغرق أطول وقت؟",
        "support": "شكراً لإبلاغنا بالمشكلة. هل يمكنكم إرسال رابط الصفحة ولقطة شاشة ووصف لما كنتم "
        "تتوقعون ظهوره، حتى يتمكن فريقنا من مراجعتها؟",
        "job_application": "شكراً لاهتمامكم بالعمل معنا. لقد استلمنا رسالتكم وسنتواصل معكم عند "
        "توفر فرصة مناسبة.",
        "sales_pitch": "شكراً لرسالتكم. سنتواصل معكم إذا احتجنا إلى هذه الخدمة.",
        "other": "شكراً لتواصلكم معنا. هل يمكنكم إخبارنا بمزيد من التفاصيل عما تحتاجونه حتى "
        "يساعدكم الشخص المناسب؟",
    },
}


def template_reply(name: str, intent: str, language: str) -> str:
    # The name comes from a stranger, so only keep it if it looks like a name.
    first_name = name.split()[0]
    if not (first_name.isalpha() and len(first_name) <= 20):
        first_name = ""
    if language == "ar":
        greeting = f"مرحباً {first_name}".strip() + "،"
        sign_off = "مع التحية،\nفريق بالملاين ستوديو"
    else:
        greeting = f"Hello {first_name or 'there'},"
        sign_off = "Kind regards,\nThe Palmline Studio team"
    return f"{greeting}\n\n{REPLIES[language][intent]}\n\n{sign_off}"
