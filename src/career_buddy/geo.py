"""Turn a free-text job location into a country code, a remote flag and an Indian city.

Job boards write locations in many ways ("Bangalore", "Remote - US", "Pune | Gurugram"), so this
is a lookup of known names, not a geocoder. Anything it does not recognise stays unknown (None).
"""

from __future__ import annotations

import re

from career_buddy.text import fold

# The six cities with the most tech jobs, with the other names job boards use for them.
_MAJOR_CITIES = {
    "Bengaluru": ("bengaluru", "bangalore", "bengalore", "banglore", "blr", "whitefield", "electronic city"),
    "Hyderabad": ("hyderabad", "secunderabad", "hitec city", "hitech city", "gachibowli"),
    "Pune": ("pune", "hinjewadi", "hinjawadi"),
    "Chennai": ("chennai",),
    "Mumbai": ("mumbai", "navi mumbai", "bombay", "thane", "powai", "andheri", "bkc", "airoli",
               "vikhroli", "santacruz", "lower parel"),
    "Delhi NCR": ("delhi ncr", "new delhi", "delhi", "gurugram", "gurgaon", "greater noida", "noida",
                  "faridabad", "ghaziabad", "ncr"),
}  # fmt: skip
_OTHER_CITIES = {
    "Kolkata": ("kolkata", "calcutta"), "Ahmedabad": ("ahmedabad", "ahmadabad"), "Jaipur": ("jaipur",),
    "Kochi": ("kochi", "cochin"), "Thiruvananthapuram": ("thiruvananthapuram", "trivandrum"),
    "Coimbatore": ("coimbatore",), "Indore": ("indore",), "Chandigarh": ("chandigarh",), "Mohali": ("mohali",),
    "Nagpur": ("nagpur",), "Lucknow": ("lucknow",), "Kanpur": ("kanpur",), "Surat": ("surat",),
    "Vadodara": ("vadodara", "baroda"), "Gandhinagar": ("gandhinagar", "gift city"), "Rajkot": ("rajkot",),
    "Bhubaneswar": ("bhubaneswar", "bhubaneshwar"), "Visakhapatnam": ("visakhapatnam", "vishakapatnam", "vizag"),
    "Vijayawada": ("vijayawada",), "Mysuru": ("mysuru", "mysore"), "Mangaluru": ("mangaluru", "mangalore"),
    "Hubballi": ("hubballi", "hubli"), "Madurai": ("madurai",), "Tiruchirappalli": ("tiruchirappalli", "trichy"),
    "Bhopal": ("bhopal",), "Patna": ("patna",), "Ranchi": ("ranchi",), "Raipur": ("raipur",),
    "Guwahati": ("guwahati",), "Dehradun": ("dehradun",), "Ludhiana": ("ludhiana",), "Amritsar": ("amritsar",),
    "Jodhpur": ("jodhpur",), "Udaipur": ("udaipur",), "Agra": ("agra",), "Varanasi": ("varanasi",),
    "Meerut": ("meerut",), "Nashik": ("nashik",), "Aurangabad": ("aurangabad",), "Kolhapur": ("kolhapur",),
    "Sri City": ("sri city",), "Goa": ("goa", "panaji"),
    # Towns where medicines are made
    "Halol": ("halol", "baska"), "Dadra and Silvassa": ("dadra", "silvassa"), "Baddi": ("baddi", "nalagarh"),
    "Ankleshwar": ("ankleshwar", "panoli"), "Paonta Sahib": ("paonta sahib",), "Pithampur": ("pithampur",),
    "Dewas": ("dewas",), "Tarapur": ("tarapur", "boisar"), "Sikkim": ("rangpo", "ranipool", "gangtok"),
    "Haridwar": ("haridwar",),
}  # fmt: skip
MAJOR_CITIES = tuple(_MAJOR_CITIES)
INDIAN_CITIES = (*MAJOR_CITIES, *sorted(_OTHER_CITIES))
_INDIA_WORDS = (
    "india", "bharat", "karnataka", "maharashtra", "tamil nadu", "telangana", "haryana", "kerala", "gujarat",
    "uttar pradesh", "west bengal", "rajasthan", "andhra pradesh", "madhya pradesh", "odisha", "punjab india",
)  # fmt: skip

# Countries by the names and short forms boards use. Short forms in capitals are matched case-sensitively.
_COUNTRY_NAMES = {
    "US": ("united states of america", "united states", "usa", "u.s.a.", "u.s."),
    "GB": ("united kingdom", "england", "scotland", "northern ireland", "great britain"),
    "CA": ("canada",), "DE": ("germany", "deutschland"), "FR": ("france",), "IE": ("ireland",),
    "NL": ("netherlands",), "ES": ("spain",), "PL": ("poland",), "IT": ("italy",), "SE": ("sweden",),
    "DK": ("denmark",), "NO": ("norway",), "FI": ("finland",), "CH": ("switzerland",), "AT": ("austria",),
    "BE": ("belgium",), "PT": ("portugal",), "CZ": ("czech republic", "czechia"), "RO": ("romania",),
    "HU": ("hungary",), "BG": ("bulgaria",), "GR": ("greece",), "UA": ("ukraine",), "RS": ("serbia",),
    "EE": ("estonia",), "LT": ("lithuania",), "LV": ("latvia",), "LU": ("luxembourg",), "IL": ("israel",),
    "TR": ("turkey", "turkiye"), "AE": ("united arab emirates", "uae"), "SA": ("saudi arabia", "ksa"),
    "QA": ("qatar",), "EG": ("egypt",), "ZA": ("south africa",), "NG": ("nigeria",), "KE": ("kenya",),
    "MA": ("morocco",), "SG": ("singapore",), "JP": ("japan",), "CN": ("china",), "HK": ("hong kong",),
    "TW": ("taiwan",), "KR": ("south korea", "korea"), "AU": ("australia",), "NZ": ("new zealand",),
    "ID": ("indonesia",), "MY": ("malaysia",), "TH": ("thailand",), "VN": ("vietnam", "viet nam"),
    "PH": ("philippines",), "PK": ("pakistan",), "BD": ("bangladesh",), "LK": ("sri lanka",), "NP": ("nepal",),
    "HR": ("croatia",), "KW": ("kuwait",), "PA": ("panama",), "BM": ("bermuda",),
    "BR": ("brazil", "brasil"), "MX": ("mexico",), "AR": ("argentina",), "CO": ("colombia",), "CL": ("chile",),
    "PE": ("peru",), "CR": ("costa rica",), "UY": ("uruguay",), "AM": ("armenia",), "KZ": ("kazakhstan",),
}  # fmt: skip
# Code -> name for people. Only for choosing from a list, so the longest form of a name is not needed.
COUNTRIES = {"IN": "India"} | {
    code: {"US": "United States", "AE": "United Arab Emirates"}.get(code, names[0].title())
    for code, names in _COUNTRY_NAMES.items()
}
_CITIES_ABROAD = {
    "US": ("san francisco", "new york", "nyc", "seattle", "austin", "boston", "chicago", "los angeles",
           "denver", "atlanta", "washington dc", "palo alto", "mountain view", "sunnyvale", "san jose",
           "bellevue", "menlo park", "san mateo", "redwood city", "santa clara", "san diego", "pittsburgh",
           "dallas", "houston", "miami", "philadelphia", "portland", "phoenix", "raleigh", "indianapolis",
           "salt lake city", "bay area", "silicon valley"),
    "GB": ("london", "manchester", "edinburgh", "cambridge", "oxford", "bristol", "belfast"),
    "CA": ("toronto", "vancouver", "montreal", "ottawa", "waterloo"),
    "DE": ("berlin", "munich", "hamburg", "frankfurt", "cologne", "stuttgart"),
    "FR": ("paris",), "IE": ("dublin", "cork", "galway"), "NL": ("amsterdam", "eindhoven"),
    "ES": ("madrid", "barcelona"), "PL": ("warsaw", "krakow", "wroclaw"), "IT": ("milan", "rome"),
    "SE": ("stockholm",), "DK": ("copenhagen", "aarhus"), "NO": ("oslo",), "FI": ("helsinki",),
    "CH": ("zurich", "geneva"), "AT": ("vienna",), "BE": ("brussels",), "PT": ("lisbon", "porto"),
    "CZ": ("prague", "brno"), "RO": ("bucharest", "cluj"), "HU": ("budapest",), "BG": ("sofia",),
    "GR": ("athens",), "RS": ("belgrade", "novi sad"), "EE": ("tallinn",), "LT": ("vilnius",),
    "LV": ("riga",), "IL": ("tel aviv", "haifa"), "TR": ("istanbul",), "AE": ("dubai", "abu dhabi"),
    "SA": ("riyadh",), "EG": ("cairo",), "KE": ("nairobi",), "NG": ("lagos",),
    "ZA": ("cape town", "johannesburg"), "JP": ("tokyo", "osaka"), "KR": ("seoul",),
    "CN": ("shanghai", "beijing", "shenzhen", "suzhou", "wuxi", "guangzhou"), "TW": ("taipei",),
    "AU": ("sydney", "melbourne", "brisbane"), "NZ": ("auckland",), "ID": ("jakarta",),
    "MY": ("kuala lumpur", "penang"), "TH": ("bangkok",), "VN": ("ho chi minh", "hanoi"), "PH": ("manila",),
    "BR": ("sao paulo",), "MX": ("mexico city", "guadalajara"), "CO": ("bogota",), "AR": ("buenos aires",),
}  # fmt: skip
_US_STATES = (
    "alabama", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida",
    "georgia", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
    "maryland", "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska",
    "nevada", "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "ohio", "oklahoma",
    "oregon", "pennsylvania", "tennessee", "texas", "utah", "vermont", "virginia", "washington", "wisconsin",
)  # fmt: skip

# Three-letter country codes, which some boards use ("Zagreb, HRV").
_ISO3 = {
    "USA": "US", "GBR": "GB", "CAN": "CA", "DEU": "DE", "FRA": "FR", "IRL": "IE", "NLD": "NL", "ESP": "ES",
    "POL": "PL", "ITA": "IT", "SWE": "SE", "CHE": "CH", "PRT": "PT", "ROU": "RO", "SRB": "RS", "HRV": "HR",
    "ISR": "IL", "ARE": "AE", "SGP": "SG", "JPN": "JP", "CHN": "CN", "KOR": "KR", "TWN": "TW", "AUS": "AU",
    "NZL": "NZ", "IDN": "ID", "MYS": "MY", "THA": "TH", "VNM": "VN", "PHL": "PH", "BRA": "BR", "MEX": "MX",
    "ARG": "AR", "COL": "CO", "CHL": "CL", "CRI": "CR",
}  # fmt: skip
_ISO3_CODE = re.compile(r"\b(?:" + "|".join(_ISO3) + r")\b")

# Two-letter codes written as in "Austin, TX", "Remote - TX" or "Toronto, ON".
_US_STATE_CODE = re.compile(
    r"(?:,|[Rr]emote\s*-)\s*(?:AL|AK|AZ|AR|CA|CO|CT|DC|DE|FL|GA|HI|IA|ID|IL|KS|KY|LA|MA|MD|ME|MI|MN|MO|MS|"
    r"MT|NC|ND|NE|NH|NJ|NM|"
    r"NV|NY|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VA|VT|WA|WI|WV|WY)\b"
)
_CANADA_CODE = re.compile(r",\s*(?:ON|BC|QC|AB)\b")
_US_CODE = re.compile(r"\b(?:US|USA)\b")
_GB_CODE = re.compile(r"\bUK\b")
# "IN" alone is also Indiana, so it only means India as the third part of an address.
_INDIA_CODE = re.compile(r"\bIND\b|[^,]+,[^,]+,\s*IN\s*$")

_REMOTE = re.compile(
    r"\b(?:remote|wfh|work from home|home[ -]based|anywhere|worldwide|globally|telecommut\w*|distributed)\b"
)
_NOT_REMOTE = re.compile(r"\b(?:no|not|non)[ -]remote\b")
_ON_SITE = re.compile(r"\b(?:hybrid|on[ -]?site|in[ -]office)\b")
_EVERYWHERE = re.compile(r"\b(?:worldwide|anywhere|global|globally)\b")
_REGION = re.compile(
    r"\b(?:emea|s\.amer|apac|apj|amer|americas|north america|south america|latam|latin america|europe|european|eu|"
    r"anz|mena|africa|asia|nordics|dach|benelux|gmt|utc|est|pst|cet)\b"
)
_PART_BREAK = re.compile(r"\s*(?:;|\||/|\n|\bor\b|\band\b)\s*")


def _words(names: tuple[str, ...] | list[str]) -> re.Pattern[str]:
    """One pattern matching any of the names as whole words, longest first."""
    ordered = sorted(names, key=len, reverse=True)
    return re.compile(r"(?<![a-z])(?:" + "|".join(re.escape(n) for n in ordered) + r")(?![a-z])")


_CITY_NAMES = {alias: city for city, aliases in (_MAJOR_CITIES | _OTHER_CITIES).items() for alias in aliases}
_CITY_PATTERN = _words(list(_CITY_NAMES))
_INDIA_PATTERN = _words(_INDIA_WORDS)
_COUNTRY_PATTERNS = {code: _words(names) for code, names in _COUNTRY_NAMES.items()}
_ABROAD_PATTERNS = {code: _words(names) for code, names in _CITIES_ABROAD.items()}
_STATE_PATTERN = _words(_US_STATES)


def india_city(text: str | None) -> str | None:
    """The first Indian city named, using one spelling per city (Gurgaon becomes Delhi NCR)."""
    folded = fold(text)
    if "pakistan" in folded:  # there is a Hyderabad there too
        folded = folded.replace("hyderabad", "")
    match = _CITY_PATTERN.search(folded)
    return _CITY_NAMES[match.group()] if match else None


def _in_india(text: str) -> bool:
    return bool(_INDIA_PATTERN.search(fold(text)) or india_city(text) or _INDIA_CODE.search(text))


def _first_match(folded: str, patterns: dict[str, re.Pattern[str]]) -> str | None:
    """The country whose name appears earliest in the text."""
    found = [(m.start(), code) for code, pattern in patterns.items() if (m := pattern.search(folded))]
    return min(found)[1] if found else None


def _country_abroad(part: str) -> str | None:
    """Country of one location. A written country or state beats a city name (Dublin, CA is in the US)."""
    folded = fold(part)
    if code := _first_match(folded, _COUNTRY_PATTERNS):
        return code
    if _CANADA_CODE.search(part):
        return "CA"
    if _US_CODE.search(part) or _US_STATE_CODE.search(part):
        return "US"
    if _GB_CODE.search(part):
        return "GB"
    if match := _ISO3_CODE.search(part):
        return _ISO3[match.group()]
    return _first_match(folded, _ABROAD_PATTERNS) or ("US" if _STATE_PATTERN.search(folded) else None)


def _remote_flag(folded: str) -> bool | None:
    """True or False only when the text says so; a bare city name does not."""
    if _NOT_REMOTE.search(folded):
        return False
    if _REMOTE.search(folded):
        return True
    return False if _ON_SITE.search(folded) else None


def parse_location(text: str | None) -> tuple[str | None, bool | None]:
    """Return `(ISO-2 country or None, remote or None)`.

    If any of several locations is in India the country is IN, because the student can take that one.
    Otherwise it is the first location whose country is recognised.
    """
    if not text or not text.strip():
        return None, None
    remote = _remote_flag(fold(text))
    if _in_india(text):
        return "IN", remote
    for part in _PART_BREAK.split(text):
        if country := _country_abroad(part):
            return country, remote
    return None, remote


def is_worldwide_remote(text: str | None) -> bool:
    """Remote with no country, and either "worldwide" or no region limit, so India is not ruled out."""
    country, remote = parse_location(text)
    if country or not remote:
        return False
    folded = fold(text)
    if any(_EVERYWHERE.search(part) and not _REGION.search(part) for part in _PART_BREAK.split(folded)):
        return True
    return not _REGION.search(folded)
