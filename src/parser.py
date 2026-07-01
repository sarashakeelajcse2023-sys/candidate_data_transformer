import csv
import json
import re
import os
from typing import List, Dict, Any, Optional

def clean_value(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None

class BaseParser:
    def __init__(self, filename: str):
        self.filename = os.path.basename(filename)
        self.filepath = filename

    def parse(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

class CSVRecruiterParser(BaseParser):
    def parse(self) -> List[Dict[str, Any]]:
        records = []
        if not os.path.exists(self.filepath):
            return records
            
        with open(self.filepath, mode='r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                name = clean_value(row.get('name'))
                email = clean_value(row.get('email'))
                phone = clean_value(row.get('phone'))
                company = clean_value(row.get('current_company'))
                title = clean_value(row.get('title'))
                
                exp_list = []
                if company or title:
                    exp_list.append({
                        "company": company or "Unknown",
                        "title": title or "Unknown",
                        "start": None,
                        "end": None,
                        "summary": "Current position from recruiter CSV export"
                    })
                    
                records.append({
                    "full_name": name,
                    "emails": [email] if email else [],
                    "phones": [phone] if phone else [],
                    "location": {"city": None, "region": None, "country": None},
                    "links": {"linkedin": None, "github": None, "portfolio": None, "other": []},
                    "headline": title,
                    "years_experience": None,
                    "skills": [],
                    "experience": exp_list,
                    "education": [],
                    "source_file": self.filename,
                    "confidence": 0.75
                })
        return records

class ATSJsonParser(BaseParser):
    def parse(self) -> List[Dict[str, Any]]:
        records = []
        if not os.path.exists(self.filepath):
            return records
            
        with open(self.filepath, mode='r', encoding='utf-8') as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError:
                return records
                
        for item in data:
            first_name = item.get('first_name', '')
            last_name = item.get('last_name', '')
            full_name = f"{first_name} {last_name}".strip()
            
            emails = item.get('emails', [])
            phones = item.get('phones', [])
            
            city = item.get('city')
            state = item.get('state')
            country = item.get('country_name')
            
            skills = item.get('skills', [])
            
            work_history = []
            for job in item.get('work_history', []):
                work_history.append({
                    "company": job.get('company', 'Unknown'),
                    "title": job.get('job_title', 'Unknown'),
                    "start": job.get('start_date'),
                    "end": job.get('end_date'),
                    "summary": job.get('summary')
                })
                
            records.append({
                "full_name": full_name if full_name else None,
                "emails": emails,
                "phones": phones,
                "location": {"city": city, "region": state, "country": country},
                "links": {"linkedin": None, "github": None, "portfolio": None, "other": []},
                "headline": work_history[0]["title"] if work_history else None,
                "years_experience": None,
                "skills": skills,
                "experience": work_history,
                "education": [],
                "source_file": self.filename,
                "confidence": 0.85
            })
        return records

class TextResumeParser(BaseParser):
    def parse(self) -> List[Dict[str, Any]]:
        records = []
        if not os.path.exists(self.filepath):
            return records
            
        with open(self.filepath, mode='r', encoding='utf-8') as f:
            content = f.read()
            
        # Parse emails
        emails = re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b", content)
        
        # Parse phones
        phones = re.findall(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b", content)
        
        # Parse links
        github_match = re.search(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9_-]+", content, re.IGNORECASE)
        linkedin_match = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9_-]+", content, re.IGNORECASE)
        
        github = github_match.group(0) if github_match else None
        linkedin = linkedin_match.group(0) if linkedin_match else None
        
        # Parse Name: Usually first non-empty line of a resume
        lines = [line.strip() for line in content.split('\n') if line.strip()]
        full_name = lines[0] if lines else None
        
        # Heuristic for Job Title/Headline (second line if short)
        headline = None
        if len(lines) > 1 and len(lines[1].split()) <= 4:
            headline = lines[1]
            
        # Parse Skills: Scan for a section or look for keywords
        skills = []
        skill_section_found = False
        for line in lines:
            if "skills" in line.lower() or "programming" in line.lower():
                skill_section_found = True
                continue
            if skill_section_found:
                # Split line by commas or colons
                parts = re.split(r"[,:|]", line)
                for part in parts:
                    clean_skill = part.strip()
                    if clean_skill and len(clean_skill.split()) <= 2:
                        skills.append(clean_skill)
                # Keep collecting skills until we hit a new section
                if line.isupper() and len(line.split()) <= 2:
                    break
                    
        # Parse Experience: Match lines like "Company | Title" or "Jan 2022 - Present"
        experience = []
        current_job = None
        for i, line in enumerate(lines):
            # Heuristic for Job Title and Company: "Company | Title" or "Company - Title"
            if "|" in line or ("-" in line and len(line.split()) <= 8 and any(m in lines[max(0, i-2):i+2] for m in ["Experience", "EXPERIENCE"])):
                parts = [p.strip() for p in re.split(r"[|\-]", line)]
                if len(parts) >= 2:
                    company, title = parts[0], parts[1]
                    # Look for dates in the next line
                    dates_line = lines[i+1] if i+1 < len(lines) else ""
                    date_match = re.search(r"([A-Za-z]+\s+\d{4})\s*-\s*([A-Za-z]+\s+\d{4}|Present|Current)", dates_line, re.IGNORECASE)
                    
                    start, end = None, None
                    if date_match:
                        start, end = date_match.group(1), date_match.group(2)
                        
                    current_job = {
                        "company": company,
                        "title": title,
                        "start": start,
                        "end": end,
                        "summary": ""
                    }
                    experience.append(current_job)
            elif current_job and line.startswith("-"):
                # Append bullet points to summary
                current_job["summary"] = (current_job["summary"] + "\n" + line.strip()).strip()

        records.append({
            "full_name": full_name,
            "emails": list(set(emails)),
            "phones": list(set(phones)),
            "location": {"city": None, "region": None, "country": None},
            "links": {"linkedin": linkedin, "github": github, "portfolio": None, "other": []},
            "headline": headline,
            "years_experience": None,
            "skills": skills,
            "experience": experience,
            "education": [],
            "source_file": self.filename,
            "confidence": 0.60
        })
        return records

class RecruiterNotesParser(BaseParser):
    def parse(self) -> List[Dict[str, Any]]:
        records = []
        if not os.path.exists(self.filepath):
            return records
            
        with open(self.filepath, mode='r', encoding='utf-8') as f:
            content = f.read()
            
        # Split notes by candidate sections
        sections = re.split(r"([A-Za-z\s]+Notes:)", content)
        
        header = None
        for item in sections:
            if item.strip().endswith("Notes:"):
                header = item.strip()
            elif header and item.strip():
                # Extract candidate name from header
                name = header[:-6].strip()  # Remove " Notes:"
                
                # Parse details from this section
                emails = re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b", item)
                phones = re.findall(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b", item)
                
                # Parse years of experience
                exp_match = re.search(r"(\d+)\+?\s*years? of experience", item, re.IGNORECASE)
                years_experience = float(exp_match.group(1)) if exp_match else None
                
                # Parse Location
                location = {"city": None, "region": None, "country": None}
                loc_match = re.search(r"based in\s+([A-Za-z\s]+),\s*([A-Za-z\s]{2,})|lives in\s+([A-Za-z\s]+),\s*([A-Za-z\s]{2,})", item, re.IGNORECASE)
                if loc_match:
                    city = loc_match.group(1) or loc_match.group(3)
                    region = loc_match.group(2) or loc_match.group(4)
                    location = {"city": city.strip(), "region": region.strip(), "country": None}
                else:
                    country_match = re.search(r"based in\s+([A-Za-z\s]+)", item, re.IGNORECASE)
                    if country_match:
                        country_val = country_match.group(1).strip()
                        if "," in country_val:
                            parts = country_val.split(",")
                            location = {"city": parts[0].strip(), "region": None, "country": parts[1].strip()}
                        else:
                            location = {"city": None, "region": None, "country": country_val}
                
                # Parse current company & job title
                job_match = re.search(r"([A-Za-z\s]+)\s+at\s+([A-Za-z0-9\s]+?)(?:\s+since|\.|\n|$)", item, re.IGNORECASE)
                experience = []
                headline = None
                if job_match:
                    title = job_match.group(1).strip()
                    company = job_match.group(2).strip()
                    title = re.sub(r"\b(?:currently works as|works as|is a)\b", "", title, flags=re.IGNORECASE).strip()
                    headline = title
                    
                    since_match = re.search(r"since\s+([A-Za-z]+\s+\d{4})", item, re.IGNORECASE)
                    start_date = since_match.group(1) if since_match else None
                    
                    experience.append({
                        "company": company,
                        "title": title,
                        "start": start_date,
                        "end": None,
                        "summary": "Extracted from recruiter notes"
                    })
                
                # Parse GitHub
                github_match = re.search(r"github\.com/[A-Za-z0-9_-]+", item, re.IGNORECASE)
                github = "https://" + github_match.group(0) if github_match else None
                
                records.append({
                    "full_name": name,
                    "emails": list(set(emails)),
                    "phones": list(set(phones)),
                    "location": location,
                    "links": {"linkedin": None, "github": github, "portfolio": None, "other": []},
                    "headline": headline,
                    "years_experience": years_experience,
                    "skills": [],
                    "experience": experience,
                    "education": [],
                    "source_file": self.filename,
                    "confidence": 0.50
                })
                
                header = None
        return records
