"""The shapes of data that move through the app."""

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Intent = Literal["website", "automation", "support", "job_application", "sales_pitch", "other"]
Urgency = Literal["high", "medium", "low"]
Language = Literal["en", "ar"]

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
EMAIL = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+")


def normalise_phone(raw: str) -> str:
    """Reduce a phone number to digits with a country code. UAE is the default country."""
    digits = re.sub(r"\D", "", raw.translate(ARABIC_DIGITS))
    if digits.startswith("00"):
        return digits[2:]
    if digits.startswith("0"):
        return "971" + digits[1:]
    return digits


class LeadIn(BaseModel):
    """One enquiry, as it arrives from the form, a CSV row or the webhook."""

    model_config = {"str_strip_whitespace": True}

    name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    phone: str = Field(default="", max_length=30)
    company: str = Field(default="", max_length=100)
    message: str = Field(min_length=5, max_length=4000)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        if not EMAIL.fullmatch(value):
            raise ValueError("not a valid email address")
        return value.lower()

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        phone = normalise_phone(value)
        if value and not 7 <= len(phone) <= 15:
            raise ValueError("not a valid phone number")
        return phone


class Analysis(BaseModel):
    """What the model (or the demo rules) must return for a lead."""

    language: Language
    intent: Intent
    budget_aed: int | None = Field(description="Budget in AED, or null if none is stated")
    urgency: Urgency
    summary: str = Field(description="One neutral English sentence for the reviewer")
    reply: str = Field(description="Draft reply in the lead's language")
