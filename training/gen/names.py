"""Fake people: names (Faker en_US / ar_AA pools + custom Kurdish Sorani lists), e-mails, phone numbers.

E-mails only use reserved, non-routable domains (RFC 2606 / RFC 6761: example.*, *.test, *.example).
Phone numbers follow Iraqi mobile formats with random digits; non-Iraqi numbers use fictional ranges
(US 555-01xx, UK 07700 900xxx).
"""
from __future__ import annotations

import random
import re

from . import textkit as T
from . import vocab_jobs as VJ
from . import vocab_text as VT

EMAIL_DOMAINS = ["example.com", "example.net", "example.org", "mail.test", "inbox.test", "mail.example"]
IQ_PREFIXES = ["750", "751", "770", "771", "772", "780", "781", "790"]


def _clean_pool(values, banned_check=True) -> list[str]:
    out, seen = [], set()
    skill_surfaces = [VJ.skill_surface(s, "en") for s in VJ.SKILLS]
    for v in values:
        v = v.strip()
        if not v or v in seen:
            continue
        if banned_check and T.banned_hits(v):
            continue
        if any(T.mentions(v, s) for s in skill_surfaces):
            continue
        seen.add(v)
        out.append(v)
    return out


class NamePools:
    """Faker-generated name pools, built once per run from the run seed (deterministic for a Faker version)."""

    def __init__(self, seed: int):
        from faker import Faker  # Faker (MIT) is the only third-party data library used

        en = Faker("en_US")
        en.seed_instance(seed)
        ar = Faker("ar_AA")
        ar.seed_instance(seed + 1)
        self.en_male = _clean_pool([en.first_name_male() for _ in range(700)])
        self.en_female = _clean_pool([en.first_name_female() for _ in range(700)])
        self.en_last = _clean_pool([en.last_name() for _ in range(1200)])
        self.en_company = _clean_pool([en.company() for _ in range(500)])
        self.ar_male = _clean_pool([ar.first_name_male() for _ in range(500)])
        self.ar_female = _clean_pool([ar.first_name_female() for _ in range(500)])
        self.ar_last = _clean_pool([ar.last_name() for _ in range(500)])


def make_person(lang: str, ri: random.Random, pools: NamePools) -> dict:
    """Name + gender + ASCII handle parts. Uses only the identity RNG stream."""
    gender = "f" if ri.random() < 0.5 else "m"
    if lang == "en":
        first = ri.choice(pools.en_female if gender == "f" else pools.en_male)
        last = ri.choice(pools.en_last)
        if ri.random() < 0.12:
            name = f"{first} {ri.choice('ABCDEFGHJKLMNPRSTW')}. {last}"
        else:
            name = f"{first} {last}"
        hf, hl = re.sub(r"[^a-z]", "", first.lower()), re.sub(r"[^a-z]", "", last.lower())
    elif lang == "ar":
        first = ri.choice(pools.ar_female if gender == "f" else pools.ar_male)
        father = ri.choice(pools.ar_male)
        last = ri.choice(pools.ar_last)
        name = f"{first} {father} {last}" if ri.random() < 0.5 else f"{first} {last}"
        hf, hl = T.translit_ar(first), T.translit_ar(last)
    else:
        first, hf = ri.choice(VT.CKB_FEMALE if gender == "f" else VT.CKB_MALE)
        father, _ = ri.choice(VT.CKB_MALE)
        last, hl = ri.choice(VT.CKB_FAMILY)
        name = f"{first} {father} {last}" if ri.random() < 0.6 else f"{first} {last}"
    return {"name": name, "gender": gender, "hf": hf or "user", "hl": hl or "cv"}


def make_email(person: dict, ri: random.Random) -> str:
    f, l = person["hf"], person["hl"]
    style = ri.randrange(6)
    nn = ri.randint(1, 99)
    handle = [f"{f}.{l}", f"{f}{l}{nn}", f"{f}_{l}", f"{f[0]}.{l}", f"{f}.{l}{nn:02d}", f"{l}.{f}"][style]
    return f"{handle}@{ri.choice(EMAIL_DOMAINS)}"


def alt_email(person: dict, ri: random.Random, first: str) -> str:
    """A second, different e-mail address of the same person (for the contact_inconsistent injection)."""
    for _ in range(10):
        e = f"{person['hf']}{ri.randint(100, 999)}@{ri.choice(EMAIL_DOMAINS)}"
        if e != first:
            return e
    return f"{person['hl']}.{person['hf']}.cv@mail.test"


def make_phone(lang: str, ri: random.Random) -> str:
    """Valid-looking phone number (Iraqi mobile formats mostly)."""
    if lang == "en" and ri.random() < 0.12:
        if ri.random() < 0.5:
            return f"+1 ({ri.choice(['202', '312', '415', '617'])}) 555-01{ri.randint(0, 99):02d}"
        return f"+44 7700 900{ri.randint(0, 999):03d}"
    p = ri.choice(IQ_PREFIXES)
    a, b = f"{ri.randint(0, 999):03d}", f"{ri.randint(0, 9999):04d}"
    style = ri.randrange(6)
    return [f"+964 {p} {a} {b}", f"0{p} {a} {b}", f"0{p}{a}{b}", f"+964{p}{a}{b}", f"+964-{p}-{a}-{b}",
            f"(+964) {p} {a} {b}"][style]


def broken_email(email: str, rc: random.Random) -> str:
    """Malformed version of an e-mail address (email_invalid injection)."""
    local, _, domain = email.partition("@")
    kind = rc.randrange(5)
    if kind == 0:
        return f"{local}.{domain}"                      # missing @
    if kind == 1:
        return f"{local}@@{domain}"                     # double @
    if kind == 2:
        return f"{local}@{domain.rsplit('.', 1)[0]}"    # missing TLD
    if kind == 3:
        return f"{local.replace('.', ' ').replace('_', ' ')} @{domain}" if ("." in local or "_" in local) \
            else f"{local} @{domain}"                   # space inside
    return f"{local}@{domain.replace('.', ',')}"        # comma instead of dot


def broken_phone(phone: str, rc: random.Random) -> str:
    """Malformed phone number (phone_invalid injection): a letter inside, far too short, or far too long."""
    digits = re.sub(r"\D", "", phone)
    kind = rc.randrange(3)
    if kind == 0:
        i = max(4, len(phone) // 2)
        return phone[:i] + "O" + phone[i + 1:] if phone[i].isdigit() else phone[:i] + "O" + phone[i:]
    if kind == 1:
        return f"0{digits[-9:-6]} {digits[-6:-4]}"       # 6 digits only
    return f"{phone} {rc.randint(100, 999)} {rc.randint(10, 99)}"   # 16+ digits
