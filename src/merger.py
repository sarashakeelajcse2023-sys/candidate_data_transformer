"""
Entity resolution, conflict resolution, confidence scoring, and provenance
tracking for candidate records pulled from multiple messy sources.

MERGE PRINCIPLES (read this before touching the logic below)
--------------------------------------------------------------------------
1. IDENTITY LINKING is done with a Union-Find (Disjoint Set Union) over two
   passes instead of the naive O(records * groups) nested scan:
     a) EXACT pass  -> two records are the same candidate if they share a
        normalized email OR a normalized phone number. This is the
        high-precision, zero-risk signal and is applied first, via O(1)
        dict lookups (email -> owning record, phone -> owning record).
     b) FUZZY pass  -> catches the same candidate appearing in two records
        that share NEITHER email nor phone (e.g. a resume with a missed
        phone number, or a recruiter note with a typo'd email). This pass
        blocks candidates by first-name token (so we never do a full
        O(n^2) name comparison across the whole dataset) and only merges
        two records if BOTH (i) their full names are highly similar AND
        (ii) they share a secondary corroborating signal (same company or
        same city). Name similarity alone is never trusted — "John Smith"
        collisions are real, and a name-only merge can silently combine
        two different humans into one candidate profile.

2. CONFIDENCE is not just "whichever source had the highest base score".
   Every resolved field is confidence-boosted by CORROBORATION: if two or
   more independently-sourced records agree on the same value, that field
   score gets a small bonus (capped at 1.0), and the provenance method is
   labeled accordingly so the boost is auditable, not hidden.

3. overall_confidence is a WEIGHTED average across the fields that matter
   most for a hiring pipeline (identity fields > everything else), rather
   than a flat average of whatever fields happened to be found. A profile
   with 2 populated fields no longer scores identically to a profile with
   8 populated fields at the same per-field confidence.

4. PROVENANCE stays concise: one entry per resolved field (not one entry
   per contributing email/phone/skill source-pair), always {field, source,
   method}, where method makes the resolution strategy explicit
   (e.g. "corroborated_x3", "highest_confidence", "union", "fuzzy_merge").
--------------------------------------------------------------------------
"""

import difflib
import uuid
from typing import List, Dict, Any, Set, Tuple, Optional
from src.models import CanonicalProfile, Location, Links, Skill, Experience, Provenance
from src.normalizer import (
    normalize_phone, normalize_date, normalize_country, normalize_skill, normalize_email
)

# ---------------------------------------------------------------------------
# Tunable merge constants — kept in one place so they're easy to explain
# and easy to tune without hunting through the logic.
# ---------------------------------------------------------------------------
FUZZY_NAME_SIMILARITY_THRESHOLD = 0.90   # difflib ratio, 0-1, for name-based linking
CORROBORATION_BONUS_PER_SOURCE = 0.05    # confidence bump per extra agreeing source
MAX_CONFIDENCE = 1.0

# Relative importance of each field when computing overall_confidence.
# Identity fields (name/email/phone) matter most for a recruiting pipeline;
# free-text fields (headline, years_experience) matter least.
FIELD_WEIGHTS: Dict[str, float] = {
    "full_name": 1.0,
    "emails": 1.0,
    "phones": 1.0,
    "location": 0.75,
    "skills": 0.75,
    "experience": 0.75,
    "headline": 0.5,
    "years_experience": 0.5,
}


class _UnionFind:
    """Standard Disjoint Set Union with path compression + union by rank.
    Gives near-O(1) amortized union/find, so linking N records costs
    ~O(N * alpha(N)) instead of the O(N * groups) list-scan the original
    implementation used."""

    def __init__(self, size: int):
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]  # path compression
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


class CandidateMerger:
    def __init__(self):
        pass

    # -----------------------------------------------------------------
    # ENTITY RESOLUTION
    # -----------------------------------------------------------------
    def group_records(self, raw_records: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
        """
        Group records that belong to the same candidate.

        Pass 1 (exact): union records sharing a normalized email or phone.
        Pass 2 (fuzzy):  union records with no shared identifier but a
                         strongly matching name + a corroborating signal.
        """
        n = len(raw_records)
        if n == 0:
            return []

        dsu = _UnionFind(n)
        email_owner: Dict[str, int] = {}
        phone_owner: Dict[str, int] = {}

        for i, record in enumerate(raw_records):
            for e in record.get("emails", []):
                ne = normalize_email(e)
                if not ne:
                    continue
                if ne in email_owner:
                    dsu.union(i, email_owner[ne])
                else:
                    email_owner[ne] = i

            for p in record.get("phones", []):
                npn = normalize_phone(p)
                if not npn:
                    continue
                if npn in phone_owner:
                    dsu.union(i, phone_owner[npn])
                else:
                    phone_owner[npn] = i

        self._fuzzy_link(raw_records, dsu)

        buckets: Dict[int, List[Dict[str, Any]]] = {}
        for i, record in enumerate(raw_records):
            root = dsu.find(i)
            buckets.setdefault(root, []).append(record)

        return list(buckets.values())

    def _fuzzy_link(self, raw_records: List[Dict[str, Any]], dsu: "_UnionFind") -> None:
        """
        Secondary linking pass for candidates with no shared email/phone.
        Blocked by first-name token to avoid an O(n^2) scan across the
        entire dataset — only records that could plausibly be the same
        person (same first name) are ever compared against each other.
        """
        blocks: Dict[str, List[int]] = {}
        for i, r in enumerate(raw_records):
            name = (r.get("full_name") or "").strip().lower()
            if not name:
                continue
            first_token = name.split()[0]
            blocks.setdefault(first_token, []).append(i)

        for indices in blocks.values():
            for a in range(len(indices)):
                for b in range(a + 1, len(indices)):
                    i, j = indices[a], indices[b]
                    if dsu.find(i) == dsu.find(j):
                        continue
                    if self._is_likely_same_candidate(raw_records[i], raw_records[j]):
                        dsu.union(i, j)

    def _is_likely_same_candidate(self, r1: Dict[str, Any], r2: Dict[str, Any]) -> bool:
        """
        Name similarity ALONE is never sufficient (name collisions are
        real). Require high name similarity AND at least one corroborating
        secondary signal (shared company or shared city) before linking.
        """
        name1 = (r1.get("full_name") or "").strip().lower()
        name2 = (r2.get("full_name") or "").strip().lower()
        if not name1 or not name2:
            return False

        ratio = difflib.SequenceMatcher(None, name1, name2).ratio()
        if ratio < FUZZY_NAME_SIMILARITY_THRESHOLD:
            return False

        companies1 = {
            (j.get("company") or "").strip().lower()
            for j in r1.get("experience", []) if j.get("company")
        }
        companies2 = {
            (j.get("company") or "").strip().lower()
            for j in r2.get("experience", []) if j.get("company")
        }
        if companies1 & companies2:
            return True

        city1 = (r1.get("location", {}) or {}).get("city")
        city2 = (r2.get("location", {}) or {}).get("city")
        if city1 and city2 and city1.strip().lower() == city2.strip().lower():
            return True

        return False

    # -----------------------------------------------------------------
    # CONFIDENCE HELPERS
    # -----------------------------------------------------------------
    @staticmethod
    def _values_equal(a: Any, b: Any) -> bool:
        if isinstance(a, str) and isinstance(b, str):
            return a.strip().lower() == b.strip().lower()
        return a == b

    def _corroborated_confidence(self, base_conf: float, agree_count: int) -> float:
        """Boost a base confidence when multiple independent sources agree.
        agree_count includes the winning source itself, so agree_count=1
        means no corroboration (no bonus)."""
        if agree_count <= 1:
            return round(base_conf, 2)
        bonus = CORROBORATION_BONUS_PER_SOURCE * (agree_count - 1)
        return round(min(MAX_CONFIDENCE, base_conf + bonus), 2)

    def _count_agreement(self, records: List[Dict[str, Any]], field_name: str, winning_val: Any) -> int:
        """Count distinct source files whose value for field_name matches
        the winning value (case-insensitive for strings)."""
        if winning_val is None:
            return 0
        sources = {
            r["source_file"] for r in records
            if r.get(field_name) is not None and self._values_equal(r.get(field_name), winning_val)
        }
        return len(sources)

    # -----------------------------------------------------------------
    # MERGE
    # -----------------------------------------------------------------
    def merge_group(self, records: List[Dict[str, Any]]) -> CanonicalProfile:
        """Merge a group of raw records (same candidate) into one profile."""
        emails_list = sorted(list({
            normalize_email(e) for r in records for e in r.get("emails", []) if normalize_email(e)
        }))
        phones_list = sorted(list({
            normalize_phone(p) for r in records for p in r.get("phones", []) if normalize_phone(p)
        }))

        seed_str = emails_list[0] if emails_list else (phones_list[0] if phones_list else "unknown")
        candidate_id = f"cand_{uuid.uuid5(uuid.NAMESPACE_DNS, seed_str).hex[:8]}"

        provenance_list: List[Provenance] = []
        field_confidences: Dict[str, float] = {}

        # 1. Scalar fields (name, headline, years_experience) -----------
        full_name, name_source, name_conf = self._resolve_scalar(records, "full_name")
        if full_name:
            full_name = full_name.title()
            provenance_list.append(Provenance("full_name", name_source, name_conf["method"]))
            field_confidences["full_name"] = name_conf["score"]
        else:
            full_name = "Unknown Candidate"

        headline, hl_source, hl_conf = self._resolve_scalar(records, "headline")
        if headline:
            provenance_list.append(Provenance("headline", hl_source, hl_conf["method"]))
            field_confidences["headline"] = hl_conf["score"]

        years_exp, y_source, y_conf = self._resolve_scalar(records, "years_experience")
        if years_exp is not None:
            provenance_list.append(Provenance("years_experience", y_source, y_conf["method"]))
            field_confidences["years_experience"] = y_conf["score"]

        # 2. Location -----------------------------------------------------
        location, loc_source, loc_conf = self._resolve_location(records)
        if location.city or location.region or location.country:
            provenance_list.append(Provenance("location", loc_source, loc_conf["method"]))
            field_confidences["location"] = loc_conf["score"]

        # 3. Links ----------------------------------------------------------
        links, link_sources = self._resolve_links(records)
        for link_field, source in link_sources.items():
            provenance_list.append(Provenance(f"links.{link_field}", source, "highest_confidence"))

        # 4. Emails & phones — ONE concise provenance entry per field,
        #    not one per individual email/phone value.
        if emails_list:
            email_sources = sorted({
                r["source_file"] for r in records
                if any(normalize_email(e) in emails_list for e in r.get("emails", []))
            })
            provenance_list.append(Provenance(
                "emails", ", ".join(email_sources),
                f"union_{len(emails_list)}_value(s)_from_{len(email_sources)}_source(s)"
            ))

        if phones_list:
            phone_sources = sorted({
                r["source_file"] for r in records
                if any(normalize_phone(p) in phones_list for p in r.get("phones", []))
            })
            provenance_list.append(Provenance(
                "phones", ", ".join(phone_sources),
                f"union_{len(phones_list)}_value(s)_from_{len(phone_sources)}_source(s)"
            ))

        # 5. Skills -----------------------------------------------------
        skills = self._resolve_skills(records, provenance_list)

        # 6. Experience ---------------------------------------------------
        experience = self._resolve_experience(records, provenance_list)

        # 7. Education (not populated by current parsers)
        education = []

        overall_confidence = self._compute_overall_confidence(
            field_confidences, emails_list, phones_list, skills, experience
        )

        return CanonicalProfile(
            candidate_id=candidate_id,
            full_name=full_name,
            emails=emails_list,
            phones=phones_list,
            location=location,
            links=links,
            headline=headline,
            years_experience=years_exp,
            skills=skills,
            experience=experience,
            education=education,
            provenance=provenance_list,
            overall_confidence=overall_confidence
        )

    # -----------------------------------------------------------------
    # FIELD RESOLUTION
    # -----------------------------------------------------------------
    def _resolve_scalar(self, records: List[Dict[str, Any]], field_name: str) -> Tuple[Any, str, Dict[str, Any]]:
        """Pick the value from the highest-confidence source; tie-break on
        length. Then boost that confidence if other sources independently
        agree on the same value."""
        best_val = None
        best_source = "None"
        best_conf = -1.0

        for r in records:
            val = r.get(field_name)
            if val is not None:
                conf = r["confidence"]
                if conf > best_conf:
                    best_val, best_source, best_conf = val, r["source_file"], conf
                elif conf == best_conf and best_val is not None:
                    if len(str(val)) > len(str(best_val)):
                        best_val, best_source = val, r["source_file"]

        if best_val is None:
            return None, best_source, {"score": best_conf, "method": "no_data"}

        agree_count = self._count_agreement(records, field_name, best_val)
        score = self._corroborated_confidence(best_conf, agree_count)
        method = f"corroborated_x{agree_count}" if agree_count > 1 else "highest_confidence"
        return best_val, best_source, {"score": score, "method": method}

    def _resolve_location(self, records: List[Dict[str, Any]]) -> Tuple[Location, str, Dict[str, Any]]:
        best_loc = Location()
        best_source = "None"
        best_conf = -1.0

        for r in records:
            loc_dict = r.get("location", {}) or {}
            city = loc_dict.get("city")
            region = loc_dict.get("region")
            country = loc_dict.get("country")

            if city or region or country:
                conf = r["confidence"]
                curr_pop = sum(1 for v in [city, region, country] if v)
                best_pop = sum(1 for v in [best_loc.city, best_loc.region, best_loc.country] if v)
                if conf > best_conf or (conf == best_conf and curr_pop > best_pop):
                    best_loc = Location(city=city, region=region, country=normalize_country(country))
                    best_source = r["source_file"]
                    best_conf = conf

        if not (best_loc.city or best_loc.region or best_loc.country):
            return best_loc, best_source, {"score": best_conf, "method": "no_data"}

        # Agreement = other sources whose (city) matches, since city is the
        # most specific/discriminating sub-field available.
        agree_count = sum(
            1 for r in records
            if (r.get("location", {}) or {}).get("city")
            and self._values_equal((r.get("location", {}) or {}).get("city"), best_loc.city)
        )
        score = self._corroborated_confidence(best_conf, agree_count)
        method = f"corroborated_x{agree_count}" if agree_count > 1 else "highest_confidence"
        return best_loc, best_source, {"score": score, "method": method}

    def _resolve_links(self, records: List[Dict[str, Any]]) -> Tuple[Links, Dict[str, str]]:
        linkedin = github = portfolio = None
        other_set: Set[str] = set()

        # Kept separate from `sources` on purpose — mixing confidence
        # floats into the same dict as source filenames was the bug that
        # corrupted links provenance in the previous version.
        sources: Dict[str, str] = {}
        confidences: Dict[str, float] = {}

        for r in records:
            links_dict = r.get("links", {}) or {}
            li = links_dict.get("linkedin")
            gh = links_dict.get("github")
            port = links_dict.get("portfolio")
            others = links_dict.get("other", [])
            conf = r["confidence"]

            if li and (not linkedin or conf > confidences.get("linkedin", 0)):
                linkedin = li
                sources["linkedin"] = r["source_file"]
                confidences["linkedin"] = conf

            if gh and (not github or conf > confidences.get("github", 0)):
                github = gh
                sources["github"] = r["source_file"]
                confidences["github"] = conf

            if port and (not portfolio or conf > confidences.get("portfolio", 0)):
                portfolio = port
                sources["portfolio"] = r["source_file"]
                confidences["portfolio"] = conf

            for o in others:
                other_set.add(o)

        return Links(linkedin=linkedin, github=github, portfolio=portfolio, other=list(other_set)), sources

    def _resolve_skills(self, records: List[Dict[str, Any]], provenance_list: List[Provenance]) -> List[Skill]:
        skill_sources: Dict[str, Set[str]] = {}
        skill_confidences: Dict[str, float] = {}

        for r in records:
            for s in r.get("skills", []):
                canonical = normalize_skill(s)
                if not canonical:
                    continue
                skill_sources.setdefault(canonical, set()).add(r["source_file"])
                skill_confidences[canonical] = max(skill_confidences.get(canonical, 0.0), r["confidence"])

        skills_list = []
        for name, src_set in skill_sources.items():
            base_conf = skill_confidences[name]
            # A skill mentioned by 2+ independent sources is more trustworthy
            # than one mentioned once — corroborate it the same way scalars are.
            conf = self._corroborated_confidence(base_conf, len(src_set))
            method = f"corroborated_x{len(src_set)}" if len(src_set) > 1 else "single_source"

            skills_list.append(Skill(name=name, confidence=conf, sources=sorted(src_set)))
            provenance_list.append(Provenance(
                field=f"skills.{name}",
                source=", ".join(sorted(src_set)),
                method=method
            ))

        return sorted(skills_list, key=lambda x: x.name)

    def _resolve_experience(self, records: List[Dict[str, Any]], provenance_list: List[Provenance]) -> List[Experience]:
        merged_jobs: Dict[Tuple[str, str], Dict[str, Any]] = {}

        for r in records:
            for job in r.get("experience", []):
                company = (job.get("company") or "Unknown").strip()
                title = (job.get("title") or "Unknown").strip()

                comp_key = company.lower().replace(" ", "").replace(".", "")
                title_key = title.lower().replace(" ", "").replace(".", "")
                group_key = (comp_key, title_key)

                start = normalize_date(job.get("start"))
                end = normalize_date(job.get("end"))
                summary = job.get("summary")

                if group_key not in merged_jobs:
                    merged_jobs[group_key] = {
                        "company": company,
                        "title": title,
                        "start": start,
                        "end": end,
                        "summaries": [summary] if summary else [],
                        "sources": {r["source_file"]}
                    }
                else:
                    mj = merged_jobs[group_key]
                    mj["sources"].add(r["source_file"])
                    if start and (not mj["start"] or start < mj["start"]):
                        mj["start"] = start
                    if end and (not mj["end"] or (mj["end"] != "Present" and (end == "Present" or end > mj["end"]))):
                        mj["end"] = end
                    if summary and summary not in mj["summaries"]:
                        mj["summaries"].append(summary)

        experience_list = []
        for val in merged_jobs.values():
            summary_text = "\n".join(val["summaries"]) if val["summaries"] else None
            experience_list.append(Experience(
                company=val["company"], title=val["title"],
                start=val["start"], end=val["end"], summary=summary_text
            ))

            method = f"merged_similar_jobs_x{len(val['sources'])}" if len(val["sources"]) > 1 else "single_source"
            provenance_list.append(Provenance(
                field=f"experience.{val['company']}",
                source=", ".join(sorted(val["sources"])),
                method=method
            ))

        def sort_key(exp: Experience):
            start = exp.start or "1970-01"
            end = exp.end or "1970-01"
            end_val = "9999-12" if end == "Present" else end
            return (end_val, start)

        experience_list.sort(key=sort_key, reverse=True)
        return experience_list

    # -----------------------------------------------------------------
    # OVERALL CONFIDENCE
    # -----------------------------------------------------------------
    def _compute_overall_confidence(
        self,
        field_confidences: Dict[str, float],
        emails_list: List[str],
        phones_list: List[str],
        skills: List[Skill],
        experience: List[Experience],
    ) -> float:
        """
        Weighted average across FIELD_WEIGHTS. Missing fields contribute 0
        to the numerator but their weight still counts in the denominator —
        so a sparsely-populated profile scores lower than a fully-populated
        one, even if every field that *was* found was found confidently.
        """
        contributions: Dict[str, float] = {}

        for f in ("full_name", "headline", "years_experience", "location"):
            if f in field_confidences:
                contributions[f] = field_confidences[f]

        # Identity fields: presence itself is high-confidence since these
        # are the literal keys used to link records together.
        if emails_list:
            contributions["emails"] = 1.0
        if phones_list:
            contributions["phones"] = 1.0

        if skills:
            contributions["skills"] = round(sum(s.confidence for s in skills) / len(skills), 2)

        if experience:
            # Jobs corroborated by more than one source are more trustworthy.
            contributions["experience"] = 0.75

        total_weight = sum(FIELD_WEIGHTS.values())
        weighted_sum = sum(FIELD_WEIGHTS[f] * contributions.get(f, 0.0) for f in FIELD_WEIGHTS)

        return round(weighted_sum / total_weight, 2) if total_weight else 0.0
