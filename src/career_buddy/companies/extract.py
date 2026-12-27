"""Turn one news headline into candidate company events, using rules only.

The rules are deliberately cautious: a headline that hedges, denies, looks back, gives an opinion
or does not clearly say which company acted produces nothing. A missed event is better than a
wrong one. Headlines are untrusted text; they are only ever matched against patterns here.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date, datetime

from career_buddy.text import slugify


@dataclass(frozen=True)
class Candidate:
    """What one article says about one company. Several of these are merged into an event."""

    company_id: str
    company_name: str
    type: str
    date: date
    headline: str
    url: str
    domain: str
    people_low: int | None = None
    people_high: int | None = None
    percent: float | None = None
    country: str | None = None
    stated_reason: str | None = None
    local: bool = False  # the number covers one state or city only, not the whole layoff
    source: str = ""  # `articles.source`; `newsroom:<id>` marks a company's own statement

    @property
    def people(self) -> int | None:
        return self.people_low if self.people_low == self.people_high else None


@dataclass(frozen=True)
class Mention:
    start: int
    end: int
    company_id: str
    name: str


# --- Cleaning -------------------------------------------------------------------------------------

_SITE_SUFFIX = re.compile(r"\s+[|]\s+[^|]{2,40}$|\s+-\s+(?:[\w ]+\.(?:com|in|org|net)|Moneycontrol|Mint)$")


def clean_title(title: str | None) -> str:
    """Plain one-line headline. Also undoes GDELT's habit of writing "14 , 000" and "10 %"."""
    text = unicodedata.normalize("NFKC", html.unescape(title or ""))
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'}))
    text = " ".join(text.split())
    text = re.sub(r"(\d) ?, ?(\d{2,3})\b", r"\1,\2", text)
    text = re.sub(r"(\d) \. (\d)", r"\1.\2", text)
    text = re.sub(r"(\d) %", r"\1%", text)
    text = re.sub(r" ([,:;?!'])(?=\s|$|s\b)", r"\1", text)
    return _SITE_SUFFIX.sub("", text).strip()


# --- Companies ------------------------------------------------------------------------------------

# Names that are also everyday words need a second clue before we believe they mean the company.
ORDINARY_WORDS = {"notion", "ramp", "glean", "elastic", "cohere", "cred", "scale", "postman", "block",
                  "snowflake", "harness", "zeta", "sigmoid", "canonical", "samsara"}  # fmt: skip
_CUE_AFTER = re.compile(
    r"^(?:'s)?,?\s*(?:AI\b|Inc\b|Labs\b|CEO\b|(?:raises|raised|lays|laid|layoffs|job cuts|cuts|"
    r"hires|hiring|opens|secures|bags|lands|announces|freezes|pauses|will|is|has|valuation|funding|"
    r"to (?:lay|cut|hire|open|raise))\b)",
    re.IGNORECASE,
)
_CUE_BEFORE = re.compile(r"\b(?:startup|firm|maker|platform|unicorn|company|app|giant|fintech|at)\s+$", re.I)
# "Amazon-backed X", "Infosys client X", "OpenAI rival X": the named company is not the actor.
_NOT_ACTOR_AFTER = re.compile(
    r"^(?:-(?:backed|owned|funded|led|powered)|(?:'s)? (?:backed|rival|customer|client|partner|supplier|"
    r"alumni|alum|veteran|investor|competitor|spinout|spin-off|user|reseller))\b",
    re.IGNORECASE,
)
_SUBSIDIARY_AFTER = re.compile(r"^'s [A-Z][a-z]+[A-Z]\w*")  # "Microsoft's LinkedIn" is LinkedIn's news
_PARENT = re.compile(r"^\S+'s (?=[A-Z][a-z]+[A-Z])")  # the same phrase, for a parent off the watchlist
_NOT_ACTOR_BEFORE = re.compile(
    r"(?:\b(?:using|uses|use|with|via|powered by|replaced by|switch(?:es|ing)? to|led by|backed by|from|"
    r"rival to|like|than|former)|\bex-)\s*$",
    re.IGNORECASE,
)


class Watchlist:
    """Finds watchlist companies in a headline by whole words, never by substring."""

    def __init__(self, companies: list[dict]):
        entries: list[tuple[str, str, str]] = []
        for company in companies:
            for label in [company["name"], *(company.get("aliases") or [])]:
                entries.append((str(label), company["id"], company["name"]))
        entries.sort(key=lambda entry: -len(entry[0]))  # "Amazon Web Services" before "Amazon"
        self._patterns = [
            (re.compile(rf"(?<![\w&.]){re.escape(label)}(?![\w&]|\.\w)", re.I), label, company_id, name)
            for label, company_id, name in entries
        ]

    def find(self, title: str) -> list[Mention]:
        found: list[Mention] = []
        for pattern, label, company_id, name in self._patterns:
            for match in pattern.finditer(title):
                if any(match.start() < m.end and m.start < match.end() for m in found):
                    continue
                if self._is_company(title, match, label):
                    found.append(Mention(match.start(), match.end(), company_id, name))
        return sorted(found, key=lambda m: m.start)

    def _is_company(self, title: str, match: re.Match, label: str) -> bool:
        word = match.group(0)
        if not (word[0].isupper() or word == label):
            return False  # "meta description", "the notion that"
        if label.lower() not in ORDINARY_WORDS:
            return True
        if word not in {label, label.title()}:
            return False
        after, before = title[match.end() :].lstrip(), title[: match.start()]
        return bool(_CUE_AFTER.match(after) or _CUE_BEFORE.search(before))


# --- What happened --------------------------------------------------------------------------------

_PEOPLE_NOUNS = r"(?:jobs|roles|positions|staff|employees|workers|workforce|headcount|people|team members)\b"
# Words allowed between a verb and "jobs": "cuts about 4,000 customer support roles".
_QUALIFIERS = (
    r"(?:\s+(?:about|around|nearly|almost|roughly|some|over|up|to|more|than|another|its|their|of|the|a|"
    r"further|least|at|as|many|new|global|corporate|full-time|contract|tech|technology|engineering|support|"
    r"sales|hr|retail|customer|service|software|middle|management|india|indian|us|entry-level|washington|seattle|"
    r"california|latest|fresh|additional|jobs-cut|"
    r"[\d][\d,.]*[kK]?(?:-[\d,]+)?%?|per|cent|percent|thousands?|hundreds?|dozens?|lakh)){0,8}\s+"
)


def _action(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{pattern})", re.IGNORECASE)


_ACTIONS: dict[str, re.Pattern[str]] = {
    "layoff": _action(
        r"lay(?:s|ing)?[ -]off\b|laid[ -]off\b|lay-?offs?\b|job[ -]cuts?\b|retrench\w*|pink slips\b|"
        r"(?:cuts?|cutting|slash(?:es|ed|ing)?|ax(?:es|ed|ing)|axe|sheds?|shedding|eliminat(?:e|es|ed|ing)|"
        rf"trim(?:s|med|ming)?|reduc(?:e|es|ed|ing)|fir(?:es|ed|ing))(?={_QUALIFIERS}{_PEOPLE_NOUNS})|"
        rf"let(?:s|ting)? go(?: of)?(?={_QUALIFIERS}{_PEOPLE_NOUNS})"
    ),
    "hiring_freeze": _action(
        r"hiring freeze\b|(?:freez(?:e|es|ing)|froze)(?: on)?(?: all| new)? hiring\b|"
        r"(?:paus(?:e|es|ed|ing)|halt(?:s|ed|ing)?|suspend(?:s|ed|ing)?|stops?|stopped)"
        r"(?: all| new| entry-level| campus)? (?:hiring|recruitment)\b|hiring (?:on hold|paused|frozen)\b"
    ),
    "hiring_drive": _action(
        r"(?:hir(?:e|es|ed|ing)|recruit(?:s|ing)?)(?="
        rf"{_QUALIFIERS}(?:freshers|graduates|engineers|employees|people|workers|staff|interns|"
        r"trainees|developers|jobs)\b|\s+(?:about |around |over |up to |nearly )?[\d,]{4,}\b)|"
        rf"(?:creat(?:e|es|ing)|add(?:ing)?)(?={_QUALIFIERS}jobs\b)|campus hiring\b|hiring (?:drive|spree)\b|"
        r"off-campus drive\b|walk-in drive\b"
    ),
    "funding": _action(
        r"(?:rais(?:es|ed|ing|e)|secur(?:es|ed|ing)|bags|bagged|lands|landed|nabs|closes|closed|snags|"
        r"gets|receives)(?=[^.;:|]{0,60}?(?:(?:\$|₹|€|£|\brs\.? ?|\binr ?)\s?\d|\d(?:\.\d+)? ?"
        r"(?:crore|cr\b|mn\b|million|bn\b|billion)|\bseries [a-k]\b|\bfunding\b|\bseed round\b))"
    ),
    "office_opening": _action(
        r"(?:open(?:s|ed|ing)?(?!-)|launch(?:es|ed|ing)?|inaugurat(?:e|es|ed|ing)|sets? up|setting up)"
        r"(?=[^.;:|]{0,60}?\b(?:offices?|campus(?! (?:hiring|program|ambassador|drive|placement))|"
        r"headquarters|GCC|(?:development|capability|delivery|engineering|R&D) cent(?:er|re)|"
        r"(?:engineering|R&D|tech|technology|innovation|AI) (?:hub|lab|cent(?:er|re)))\b)"
    ),
    "office_closing": _action(
        r"(?:clos(?:e|es|ed|ing)|shut(?:s|ting)?(?: down)?|vacat(?:e|es|ed|ing))"
        r"(?=[^.;:|]{0,50}?\b(?:offices?|campus|(?:development|delivery|engineering|R&D) cent(?:er|re)|"
        r"(?:AI|engineering|R&D) (?:site|lab)|headquarters)\b)"
    ),
}

# A money verb is only funding if the money is not for a contract, a price or a venture fund.
_NOT_FUNDING = re.compile(
    r"\b(?:fund(?! ?rais)|deals?|contracts?|orders?|tender|agreement|price|guidance|target|forecast|outlook|"
    r"salar\w+|pay|fees?|concerns?|questions?|bar|ipo|qip|bonds?|loan|stake|suit|lawsuit|fine|corpus|"
    r"first close|for (?:[\w-]+ ){0,2}(?:startups|founders))\b",
    re.IGNORECASE,
)
_FUNDING_WORDS = re.compile(r"\b(?:funding|series [a-k]|round|investment|capital|valuation|seed)\b", re.I)
_INVESTOR_NAME = re.compile(r"\b(?:Ventures|Capital|Partners|Catalyst|Fund)$")
_PLAIN_RAISE = re.compile(r"^(?:rais|secur)", re.IGNORECASE)

# --- Reasons to say nothing -------------------------------------------------------------------------

_DENIAL = re.compile(
    r"\b(?:den(?:y|ies|ied|ying|ial)|refut\w+|rules? out|ruled out|dismiss(?:es|ed) (?:report|rumou?r|claim)\w*|"
    r"no (?:plans? (?:for|to)|layoffs?|job cuts|hiring freeze)|not (?:laying|cutting|planning|freezing|hiring)|"
    r"(?:won't|will not|didn't|did not|doesn't|does not|isn't|is not) (?:\w+ )?(?:lay|cut|fire|freez|rais|open)(?:e|t?ing)?|"
    r"fake|hoax|misleading)\b|^no,",
    re.IGNORECASE,
)
# "ends its hiring freeze", "cancels plan to lay off 14,000": the opposite of the event it names.
_REVERSAL = re.compile(
    r"\b(?:lift|end|scrap|revers|cancel|reject|drop|abandon|shelv|withdraw|halt|call(?:s|ed) off|roll(?:s|ed)? back)"
    r"(?:[pl]?(?:e?s|e?d|ing))?\s+(?:(?!with\b|against\b|in\b|by\b|after\b|amid\b|for\b|and\b|as\b)[\w'’-]+\s+){0,5}"
    r"(?:lay-?offs?|lay(?:ing)? off|job[ -]cuts?|hiring freeze|freeze)\b",
    re.IGNORECASE,
)
_NOT_NEWS = re.compile(
    r"^(?:why|how|what|when|where|who|is|are|will|can|could|should|inside|opinion|explained|explainer|analysis|"
    r"column|podcast|watch|video|photos?|meet)\b|\?|\b(?:explained|opinion|here's|list of|top \d+|"
    r"\d+ (?:\w+ )?(?:companies|startups|firms)|roundup|round-up|recap|year in review|in review|timeline|"
    r"tracker|all the|so far|last year|lessons|what .{0,30}means|this week|weekly|biggest|galore|"
    r"(?:layoffs|job cuts) (?:in|of) 20\d\d|since (?:20\d\d|january))\b",
    re.IGNORECASE,
)
_AFTERMATH = re.compile(
    r"\b(?:sues?|sued|lawsuit|court|tribunal|laid[- ]off (?:workers?|employees?|staff|engineers?|techie))\b",
    re.IGNORECASE,
)
# "amid layoffs", "after the job cuts": the layoff is background, not what this headline reports.
_BACKGROUND = re.compile(
    r"\b(?:after|amid|despite|following|since|over|before|survived?|beyond)\s+"
    r"(?:(?:the|its|their|recent|mass|massive|ai|tech|fresh|latest|sweeping|major|reported|brutal|"
    r"rounds? of|[\d,]+)\s+){0,3}$",
    re.IGNORECASE,
)
_UNCERTAIN = re.compile(
    r"\b(?:may|might|could|can|would|should|likely|expected|weigh(?:s|ing)?|mull(?:s|ing)?|"
    r"consider(?:s|ing)?|explor(?:es|ing)|eye(?:s|ing)?|planning|preparing|in talks|talks to|"
    r"rumou?r\w*|speculat\w+|possible|potential|fears?|feared|braces?|if|whether|"
    r"reportedly (?:plans?|to|set)|to reportedly|(?:seek(?:s|ing)?|looking|plans?|aims?|hopes?) to raise|to raise|wants)\b",
    re.IGNORECASE,
)
_HIRING_NEGATED = re.compile(
    r"\b(?:no|not|won't|stop\w*|freez\w*|paus\w*|halt\w*|slow\w*|fewer|less|end\w*|cut\w*)\b", re.I
)

_HIRING_FELL = re.compile(
    r"\b(?:fewer|less|falls?|fell|drop(?:s|ped)?|declin\w*|down|slump\w*|plung\w*|dips?|slow\w*)\b", re.I
)

_CLAUSE_BREAK = re.compile(
    r";|:|\||!| [-–—] |(?<=[a-z0-9]{2})\. (?=[A-Z])|,? (?:while|but|even as|and now|whereas) |,? as (?=[A-Z][\w.]+ )",
    re.IGNORECASE,
)


def _clauses(title: str) -> list[tuple[int, int]]:
    edges = [0]
    for match in _CLAUSE_BREAK.finditer(title):
        edges += [match.start(), match.end()]
    edges.append(len(title))
    return [(edges[i], edges[i + 1]) for i in range(0, len(edges), 2) if edges[i + 1] > edges[i]]


def _is_uncertain(clause: str, kind: str) -> bool:
    text = re.sub(r"\b(?:in|since|by|from|till) May\b|\bMay \d", " ", clause)
    if kind != "funding":
        text = re.sub(r"(?i)\bto raise\b", " ", text)
    elif re.search(r"(?i)\breported(?:ly)?\b", text):
        return True  # rumoured funding rounds often never happen
    return bool(_UNCERTAIN.search(text))


# --- Who did it -----------------------------------------------------------------------------------

_LIST_JOINER = re.compile(r"^(?:'s)?\s*(?:,|,? and|,? &|/)\s*(?:other )?$", re.IGNORECASE)
# Words that show the company before the verb is only mentioned, not acting.
_GAP_BLOCKERS = re.compile(
    r"\b(?:using|with|via|for|by|powered|than|like|from|customers?|clients?|partners?|rivals?|backed|"
    r"after|amid|because|thanks|replac\w*|adopt\w*|switch\w*|study|survey|data|reports?|analyst\w*|"
    r"employees? of|invests? in)\b|\bsays?\b(?! (?:it|that it|will|to)\b)",
    re.IGNORECASE,
)
_AT_COMPANY = re.compile(r"^(?:\s+\S+){0,4}?\s+(?:at|hits?)\s+(?:the )?(?:\w+ )?$", re.IGNORECASE)


def _groups(title: str, mentions: list[Mention]) -> list[list[Mention]]:
    """Companies written as a list ("Amazon, Meta and Google") act together."""
    groups: list[list[Mention]] = []
    for mention in mentions:
        if groups and _LIST_JOINER.match(title[groups[-1][-1].end : mention.start]):
            groups[-1].append(mention)
        else:
            groups.append([mention])
    return groups


def _actors(title: str, mentions: list[Mention]) -> list[Mention]:
    return [
        m
        for m in mentions
        if not _NOT_ACTOR_AFTER.match(title[m.end :])
        and not _SUBSIDIARY_AFTER.match(title[m.end :])
        and not _NOT_ACTOR_BEFORE.search(title[: m.start])
    ]


def _subject(
    title: str, clause: tuple[int, int], action: re.Match, groups: list[list[Mention]]
) -> list[Mention] | None:
    """The companies that did `action`: "layoffs at X", or the company named just before the verb."""
    for group in groups:  # "job cuts at Amazon"
        first = group[0]
        if action.end() <= first.start < clause[1] and _AT_COMPANY.match(title[action.end() : first.start]):
            return group
    before = [g for g in groups if clause[0] <= g[0].start and g[-1].end <= action.start()]
    if not before:
        return None
    group = before[-1]
    gap = title[group[-1].end : action.start()]
    if len(gap.split()) > 9 or _GAP_BLOCKERS.search(gap):
        return None
    return group


# Outsiders: take the name from the words just before the verb.
_FILLER_END = re.compile(
    r"(?:\s+(?:to|will|plans?|is|has|have|announces?|announced|also|set|begins?|starts?|confirms?|quietly|now|"
    r"reportedly|officially|in|fresh|more|another|over|nearly|about|just|latest))+\s*$",
    re.IGNORECASE,
)
# "Kroger plans 3,000 corporate" job cuts: the count and what follows it are not part of the name.
_TRAILING_COUNT = re.compile(
    r"\s+(?:\d[\d,.]*\+?(?:\s*(?:-|–|to)\s*\d[\d,.]*)?k?|hundreds of|thousands of|dozens of)"
    r"(?:\s+(?:more|new|additional|of|its|global|corporate|tech|white-collar|support|sales|engineering|hr|retail))*\s*$",
    re.IGNORECASE,
)
_DESCRIPTOR = re.compile(
    r"^.*\b(?:startup|firm|company|unicorn|platform|maker|giant|major|app|developer|provider|brand|"
    r"marketplace|lender|player|venture|client|customer|rival|partner)\s+|^(?:\S+-(?:backed|based|owned)\s+)+|^latest\s+",
    re.IGNORECASE,
)
_NAME = re.compile(r"^[A-Z0-9][\w.&'-]*(?: (?:[A-Z0-9][\w.&'-]*|and|&)){0,2}$|^[a-z]+[A-Z][\w.]*$")
_NOT_A_NAME = {
    "ai", "tech", "it", "indian", "india", "us", "uk", "companies", "firms", "startups", "startup", "company",
    "government", "govt", "centre", "report", "reports", "layoffs", "jobs", "funding", "big", "global",
    "the", "a", "an", "this", "these", "more", "another", "new", "sector", "industry", "giants", "unicorns",
    "fintech", "edtech", "saas", "workers", "employees", "ceo", "founder", "he", "she", "they", "we",
    "former", "chinese", "japanese", "european", "american", "trump", "musk", "state", "city", "police",
    "court", "investors", "vc", "fund", "software", "now", "exclusive", "breaking", "staff", "why", "how",
    "after", "amid", "as", "mass", "job", "tech's", "india's", "bank", "banks", "hiring", "exclusive:",
    "china", "japan", "europe", "america", "kerala", "karnataka", "telangana", "tamil", "nadu", "pradesh",
    "cuts", "layoff", "wave", "season", "spree", "freshers", "deal", "deals", "round", "d2c", "b2b",
    "retailer", "latest", "quick", "commerce", "gaming", "crypto", "cloud", "data", "chip", "ev", "it's", "series", "seed",
}  # fmt: skip


def _outsider(title: str, clause: tuple[int, int], action: re.Match) -> Mention | None:
    head = title[clause[0] : action.start()]
    head = re.sub(r"^(?:Exclusive|Breaking|Report)\b\W*", "", head.strip(), flags=re.IGNORECASE)
    head = _FILLER_END.sub("", _TRAILING_COUNT.sub("", " " + head)).strip()
    head = re.split(r",\s", head)[-1]  # not the comma inside "3,000"
    name = _PARENT.sub("", _DESCRIPTOR.sub("", head).strip().removesuffix("'s"))
    words = name.lower().split()
    if (
        not name
        or (len(name) < 3 and not name.isupper())
        or not _NAME.match(name)
        or any(w in _NOT_A_NAME for w in words)
    ):
        return None
    if name.lower().endswith(("-based", "-backed", "-led")):
        return None
    start = title.index(name, clause[0])
    if words[0].replace(",", "").isdigit() or re.search(r"\d[.,]$", title[:start]):
        return None  # a piece of a number is never a name
    return Mention(start, start + len(name), slugify(name), name)


# --- Details ----------------------------------------------------------------------------------------

_NUMBER = r"(\d+(?:,\d+)*(?:\.\d+)?)\s*(k\b|lakh\b|crore\b|thousand\b|million\b)?\+?"
_RANGE = rf"{_NUMBER}(?:\s*(?:-|–|to)\s*{_NUMBER})?"
_COUNTED = re.compile(
    rf"(?<![$₹€£.\d,])(?<!rs )(?<!rs\. ){_RANGE}\s+(?:(?:more|new|additional|of|its|the|global|corporate|tech|"
    r"support|customer|service|software|engineering|sales|indian|india|us|entry-level|fresh|hr|retail|"
    r"full-time|contract)\s+){0,3}(?:jobs|roles|positions|staff|employees|workers|people|freshers|graduates|"
    r"engineers|hires|interns|layoffs|lay-offs|trainees|developers|job cuts)\b",
    re.IGNORECASE,
)
_AFTER_VERB = re.compile(
    r"\b(?:lay(?:s|ing)? off|laid off|hire|hiring|hires|cut(?:s|ting)?|fir(?:es|ing)|"
    r"(?:layoffs|job cuts) (?:hit|hits|affect|affects|impact|impacts))\s+"
    rf"(?:about |around |nearly |almost |over |more than |up to |some |another )?{_RANGE}"
    r"(?![\d,]|\s*(?:%|per ?cent|percent|crore|billion|million|bn\b|mn\b))",
    re.IGNORECASE,
)
_SCALE = {"k": 1_000, "thousand": 1_000, "lakh": 100_000, "crore": 10_000_000, "million": 1_000_000}


def _value(number: str, unit: str | None) -> int | None:
    if unit is None and re.fullmatch(r"(?:19|20)\d\d", number):
        return None  # a year, not a head count
    value = float(number.replace(",", "")) * _SCALE.get((unit or "").lower(), 1)
    return int(value) if 1 < value <= 2_000_000 and value == int(value) else None


def people_range(text: str) -> tuple[int | None, int | None]:
    """Head count stated in the text, as (low, high). "1,000-1,200" gives both ends."""
    match = _COUNTED.search(text) or _AFTER_VERB.search(text)
    if not match:
        return None, None
    first, unit, second, second_unit = match.groups()
    low = _value(first, unit or second_unit)
    high = _value(second, second_unit) if second else low
    if low is None or high is None or high < low:
        return None, None
    return low, high


_PERCENT = r"(\d{1,3}(?:\.\d+)?)\s?(?:%|per ?cent\b|percent\b)"
_PERCENT_OF_STAFF = re.compile(
    rf"{_PERCENT}(?=\s*(?:of\s+)?(?:(?:its|the|their|global|total|india|indian)\s+){{0,3}}"
    r"(?:workforce|staff|employees|headcount|jobs|team|people|roles|work force))",
    re.IGNORECASE,
)
_PERCENT_AFTER_VERB = re.compile(
    rf"\b(?:lay(?:s|ing)? off|laid off)\s+(?:about |around |nearly |over |up to )?{_PERCENT}", re.IGNORECASE
)


def percent(text: str) -> float | None:
    match = _PERCENT_OF_STAFF.search(text) or _PERCENT_AFTER_VERB.search(text)
    value = float(match.group(1)) if match else None
    return value if value is not None and 0 < value <= 100 else None


_COUNTRIES = {
    "IN": r"\b(?:India|Indian|Bengaluru|Bangalore|Hyderabad|Pune|Chennai|Mumbai|Gurugram|Gurgaon|Noida|Delhi|"
    r"Kolkata|Kochi|Coimbatore|Ahmedabad|Jaipur|Visakhapatnam|Vizag|Mysuru|Indore)\b",
    "US": r"\bU\.?S\.?(?!\$)\b|\b(?:United States|American?|Seattle|California|San Francisco|New York|Texas|Redmond)\b",
    "GB": r"\b(?:UK|Britain|British|London)\b",
    "IE": r"\b(?:Ireland|Dublin)\b",
    "DE": r"\b(?:Germany|German|Berlin)\b",
    "IL": r"\b(?:Israel|Tel Aviv)\b",
    "CA": r"\b(?:Canada|Toronto|Vancouver)\b",
    "PL": r"\b(?:Poland|Warsaw)\b",
    "SG": r"\bSingapore\b",
    "JP": r"\b(?:Japan|Tokyo)\b",
}


_LOCAL = re.compile(
    r"\b(?:Washington|California|Texas|New York|New Jersey)\b|\b(?:Seattle|Bellevue|Redmond|Bay Area)\b"
)


def country(title: str) -> str | None:
    """The one country the headline names; None if it names none or several."""
    found = {code for code, pattern in _COUNTRIES.items() if re.search(pattern, title)}
    return found.pop() if len(found) == 1 else None


_REASON = re.compile(
    r"\b(?:as part of|amid|due to|because of|citing|blaming|as (?:it|AI)|in (?=(?:an? )?AI (?:push|pivot|shift))|"
    r"to (?=focus|invest|cut costs|save|streamline|fund|boost|double down|shift))\s*([^;|]{4,90})",
    re.IGNORECASE,
)
_REASON_WORDS = re.compile(
    r"\b(?:AI|artificial|cost|restructur\w*|reorgani\w*|slowdown|tariffs?|automation|demand|merger|"
    r"acquisition|performance|efficiency|focus|invest\w*|profit\w*|spending|overhiring|pivot|revenue)\b",
    re.IGNORECASE,
)


def stated_reason(title: str) -> str | None:
    """The reason the headline itself gives, quoted as written."""
    match = _REASON.search(title)
    if not match:
        return None
    reason = title[match.start() : match.end()].strip(" .,'\"")
    return reason if _REASON_WORDS.search(reason) else None


# --- The rules together ---------------------------------------------------------------------------


def _rejects(title: str, seen_year: int) -> bool:
    if not title or _DENIAL.search(title) or _REVERSAL.search(title) or _NOT_NEWS.search(title):
        return True
    return any(int(year) < seen_year for year in re.findall(r"\bin (20\d\d)\b", title))


def _valid_action(title: str, clause: tuple[int, int], kind: str, action: re.Match) -> bool:
    before = title[clause[0] : action.start()]
    text = title[clause[0] : clause[1]]
    comma = title.find(", ", action.end(), clause[1])  # ", more could follow" is a different claim
    if _BACKGROUND.search(before) or _is_uncertain(
        title[clause[0] : comma if comma > 0 else clause[1]], kind
    ):
        return False
    if kind == "layoff":
        return not _AFTERMATH.search(title)
    if kind == "hiring_drive":
        after = title[action.start() : comma if comma > 0 else clause[1]]
        return not (_HIRING_NEGATED.search(before) or _HIRING_FELL.search(after))
    if kind == "funding":
        rest = title[action.start() : clause[1]]
        if _NOT_FUNDING.search(rest) or _INVESTOR_NAME.search(before.strip()):
            return False
        return bool(_PLAIN_RAISE.match(action.group(0)) or _FUNDING_WORDS.search(text))
    return True


def extract(
    title: str,
    domain: str,
    seen_at: datetime,
    url: str,
    *,
    watchlist: Watchlist,
    outsiders: bool = True,
    source: str = "",
) -> list[Candidate]:
    """Zero or more events this headline reports. `outsiders` allows companies not on the watchlist."""
    title = clean_title(title)
    if _rejects(title, seen_at.year):
        return []
    mentions = watchlist.find(title)
    groups = _groups(title, _actors(title, mentions))
    found: dict[tuple[str, str], Candidate] = {}
    for kind, pattern in _ACTIONS.items():
        for clause in _clauses(title):
            for action in pattern.finditer(title, clause[0], clause[1]):
                if not _valid_action(title, clause, kind, action):
                    continue
                subjects = _subject(title, clause, action, groups)
                # A headline that only mentions a watchlist company ("Amazon-backed X") is about X.
                if subjects is None and outsiders and not groups:
                    outsider = _outsider(title, clause, action)
                    subjects = [outsider] if outsider else None
                if subjects is None:
                    continue
                # With one company, any number is its own; with several, only this clause's.
                alone = len(mentions) <= 1
                scope = title if alone else title[subjects[0].start : clause[1]]
                base = _details(title, scope, kind, shared=len(subjects) > 1)
                for company in subjects:
                    found.setdefault(
                        (company.company_id, kind),
                        replace(
                            base,
                            company_id=company.company_id,
                            company_name=company.name,
                            date=seen_at.date(),
                            url=url,
                            domain=domain,
                            source=source,
                        ),
                    )
    return list(found.values())


def _details(title: str, scope: str, kind: str, *, shared: bool) -> Candidate:
    """Numbers, country and reason. A number shared by several companies belongs to none of them."""
    low = high = share = None
    if not shared and kind in {"layoff", "hiring_drive"}:
        low, high = people_range(scope)
        share = percent(scope) if kind == "layoff" else None
    return Candidate(
        company_id="", company_name="", type=kind, date=date.min, headline=title, url="", domain="",
        people_low=low, people_high=high, percent=share, country=country(title),
        stated_reason=stated_reason(title), local=bool(_LOCAL.search(title)),
    )  # fmt: skip
