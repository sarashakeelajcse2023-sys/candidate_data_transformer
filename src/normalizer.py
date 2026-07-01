import re
from datetime import datetime
from typing import Optional, Dict

# Country mapping database (subset for common cases)
COUNTRY_MAP: Dict[str, str] = {
    "united states": "US",
    "united states of america": "US",
    "usa": "US",
    "u.s.a.": "US",
    "us": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "u.k.": "GB",
    "great britain": "GB",
    "gb": "GB",
    "canada": "CA",
    "ca": "CA",
    "india": "IN",
    "in": "IN",
    "germany": "DE",
    "de": "DE",
    "france": "FR",
    "fr": "FR",
    "australia": "AU",
    "au": "AU",
}

# Skill mapping database
SKILL_MAP: Dict[str, str] = {
    "python": "Python",
    "python3": "Python",
    "py": "Python",
    "react": "React",
    "react.js": "React",
    "reactjs": "React",
    "react js": "React",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "node": "Node.js",
    "node.js": "Node.js",
    "nodejs": "Node.js",
    "docker": "Docker",
    "sql": "SQL",
    "mysql": "SQL",
    "postgres": "SQL",
    "postgresql": "SQL",
    "pandas": "Pandas",
    "scikit-learn": "Scikit-Learn",
    "sklearn": "Scikit-Learn",
}

MONTH_MAP: Dict[str, str] = {
    "jan": "01", "january": "01",
    "feb": "02", "february": "02",
    "mar": "03", "march": "03",
    "apr": "04", "april": "04",
    "may": "05",
    "jun": "06", "june": "06",
    "jul": "07", "july": "07",
    "aug": "08", "august": "08",
    "sep": "09", "september": "09", "sept": "09",
    "oct": "10", "october": "10",
    "nov": "11", "november": "11",
    "dec": "12", "december": "12"
}

def normalize_phone(phone: Optional[str]) -> Optional[str]:
    """
    Normalize phone number to E.164 format.
    E.164: +[country_code][number] (up to 15 digits)
    """
    if not phone:
        return None
    
    # Strip everything except digits and '+'
    cleaned = re.sub(r"[^\d+]", "", phone)
    
    if not cleaned:
        return None
        
    # If starts with 00, replace with +
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
        
    # Check if we already have a plus prefix
    if cleaned.startswith("+"):
        return cleaned
        
    # Guessing logic for common country codes
    # 10 digits -> Assume US/Canada (+1)
    if len(cleaned) == 10:
        return "+1" + cleaned
    # 11 digits starting with 1 -> Assume US/Canada
    elif len(cleaned) == 11 and cleaned.startswith("1"):
        return "+" + cleaned
    # 11 or 12 digits starting with 44 -> UK number
    elif len(cleaned) in (11, 12) and cleaned.startswith("44"):
        return "+" + cleaned
    
    # Default fallback: if it doesn't have +, prepend +
    return "+" + cleaned

def normalize_date(date_str: Optional[str]) -> Optional[str]:
    """
    Normalize dates from various formats (e.g. "Jan 2020", "2020-01-15", "01/2020")
    to YYYY-MM format. Returns "Present" if the value indicates current.
    """
    if not date_str:
        return None
        
    cleaned = date_str.strip().lower()
    if cleaned in ("present", "current", "now", "ongoing"):
        return "Present"
        
    # 1. Look for YYYY-MM-DD or YYYY-MM
    match = re.search(r"(\d{4})[-\/](\d{2})(?:[-\/]\d{2})?", cleaned)
    if match:
        return f"{match.group(1)}-{match.group(2)}"
        
    # 2. Look for MM/YYYY or MM-YYYY
    match = re.search(r"(\d{1,2})[-\/](\d{4})", cleaned)
    if match:
        month = match.group(1).zfill(2)
        year = match.group(2)
        return f"{year}-{month}"
        
    # 3. Look for Month Name/Abbreviation and Year (e.g., "Jan 2020", "January 2020")
    # Matches words followed by 4 digits
    match = re.search(r"([a-z]+)\s+(\d{4})", cleaned)
    if match:
        month_word = match.group(1)
        year = match.group(2)
        if month_word in MONTH_MAP:
            return f"{year}-{MONTH_MAP[month_word]}"
            
    # 4. Look for just Year (e.g. "2020")
    match = re.search(r"\b(\d{4})\b", cleaned)
    if match:
        return f"{match.group(1)}-01"  # Default to January
        
    return None

def normalize_country(country: Optional[str]) -> Optional[str]:
    """
    Map country name or abbreviation to ISO-3166 alpha-2 code.
    """
    if not country:
        return None
    cleaned = country.strip().lower().replace(".", "")
    return COUNTRY_MAP.get(cleaned, country.strip().upper()[:2])

def normalize_skill(skill: str) -> str:
    """
    Normalize skill name to its canonical version if found, otherwise capitalize.
    """
    cleaned = skill.strip().lower()
    return SKILL_MAP.get(cleaned, skill.strip())

def normalize_email(email: Optional[str]) -> Optional[str]:
    """
    Basic email cleanup (lowercase and strip whitespace).
    """
    if not email:
        return None
    return email.strip().lower()
