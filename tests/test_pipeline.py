import unittest
import os
from src.normalizer import normalize_phone, normalize_date, normalize_country, normalize_skill, normalize_email
from src.parser import CSVRecruiterParser, ATSJsonParser, TextResumeParser, RecruiterNotesParser
from src.merger import CandidateMerger
from src.projector import ProfileProjector, ProjectionError
from src.models import CanonicalProfile, Location

class TestNormalizer(unittest.TestCase):
    def test_phone_normalization(self):
        self.assertEqual(normalize_phone("(555) 123-4567"), "+15551234567")
        self.assertEqual(normalize_phone("1-555-123-4567"), "+15551234567")
        self.assertEqual(normalize_phone("+44 20 7946 0958"), "+442079460958")
        self.assertEqual(normalize_phone("18005550199"), "+18005550199")

    def test_date_normalization(self):
        self.assertEqual(normalize_date("Jan 2022"), "2022-01")
        self.assertEqual(normalize_date("06/2019"), "2019-06")
        self.assertEqual(normalize_date("2020-05-15"), "2020-05")
        self.assertEqual(normalize_date("Present"), "Present")
        self.assertEqual(normalize_date("2020"), "2020-01")

    def test_country_normalization(self):
        self.assertEqual(normalize_country("USA"), "US")
        self.assertEqual(normalize_country("United States"), "US")
        self.assertEqual(normalize_country("United Kingdom"), "GB")
        self.assertEqual(normalize_country("India"), "IN")

    def test_skill_normalization(self):
        self.assertEqual(normalize_skill("python3"), "Python")
        self.assertEqual(normalize_skill("reactjs"), "React")
        self.assertEqual(normalize_skill("react.js"), "React")
        self.assertEqual(normalize_skill("nodejs"), "Node.js")
        self.assertEqual(normalize_skill("custom_skill"), "custom_skill")

class TestParser(unittest.TestCase):
    def setUp(self):
        self.data_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")

    def test_csv_parser(self):
        csv_path = os.path.join(self.data_dir, "recruiter_export.csv")
        if os.path.exists(csv_path):
            parser = CSVRecruiterParser(csv_path)
            records = parser.parse()
            self.assertGreater(len(records), 0)
            self.assertEqual(records[0]["full_name"], "jane doe")
            self.assertEqual(records[0]["confidence"], 0.75)

    def test_json_parser(self):
        json_path = os.path.join(self.data_dir, "ats.json")
        if os.path.exists(json_path):
            parser = ATSJsonParser(json_path)
            records = parser.parse()
            self.assertGreater(len(records), 0)
            self.assertIn("Jane Doe", [r["full_name"] for r in records])
            self.assertEqual(records[0]["confidence"], 0.85)

    def test_resume_parser(self):
        resume_path = os.path.join(self.data_dir, "resume.txt")
        if os.path.exists(resume_path):
            parser = TextResumeParser(resume_path)
            records = parser.parse()
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["full_name"], "JANE DOE")
            self.assertIn("jane.doe@example.com", records[0]["emails"])
            self.assertEqual(records[0]["confidence"], 0.60)

class TestMerger(unittest.TestCase):
    def test_grouping(self):
        raw_records = [
            {"emails": ["jane@example.com"], "phones": ["123"], "source_file": "src1", "confidence": 0.7},
            {"emails": ["other@example.com"], "phones": ["123"], "source_file": "src2", "confidence": 0.8},
            {"emails": ["bob@example.com"], "phones": ["456"], "source_file": "src3", "confidence": 0.9}
        ]
        merger = CandidateMerger()
        groups = merger.group_records(raw_records)
        self.assertEqual(len(groups), 2)
        self.assertEqual(len(groups[0]), 2)
        self.assertEqual(len(groups[1]), 1)

    def test_merging_scalars(self):
        records = [
            {"full_name": "jane doe", "headline": "Software Engineer", "source_file": "csv", "confidence": 0.75},
            {"full_name": "Jane Doe", "headline": "Senior Software Engineer", "source_file": "ats", "confidence": 0.85}
        ]
        merger = CandidateMerger()
        profile = merger.merge_group(records)
        self.assertEqual(profile.full_name, "Jane Doe")
        self.assertEqual(profile.headline, "Senior Software Engineer")

class TestProjector(unittest.TestCase):
    def setUp(self):
        self.profile = CanonicalProfile(
            candidate_id="cand_123",
            full_name="Jane Doe",
            emails=["jane.doe@example.com", "jane@gmail.com"],
            phones=["+15551234567"],
            location=Location(city="San Francisco", region="CA", country="US"),
            overall_confidence=0.85
        )

    def test_projection_filtering_and_renaming(self):
        config = {
            "fields": [
                {"path": "candidate_id", "type": "string", "required": True},
                {"path": "full_name", "type": "string", "required": True},
                {"path": "primary_email", "from": "emails[0]", "type": "string", "required": True},
                {"path": "phone", "from": "phones[0]", "type": "string"}
            ],
            "include_confidence": True,
            "include_provenance": False,
            "on_missing": "null"
        }
        projector = ProfileProjector(config)
        output = projector.project(self.profile)
        
        self.assertEqual(output["candidate_id"], "cand_123")
        self.assertEqual(output["full_name"], "Jane Doe")
        self.assertEqual(output["primary_email"], "jane.doe@example.com")
        self.assertEqual(output["phone"], "+15551234567")
        self.assertEqual(output["overall_confidence"], 0.85)
        self.assertNotIn("provenance", output)
        self.assertNotIn("emails", output)

    def test_missing_values(self):
        config = {
            "fields": [
                {"path": "full_name", "type": "string"},
                {"path": "headline", "type": "string"}
            ],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "omit"
        }
        projector = ProfileProjector(config)
        output = projector.project(self.profile)
        self.assertNotIn("headline", output)
        self.assertIn("full_name", output)

        config["on_missing"] = "error"
        projector_err = ProfileProjector(config)
        with self.assertRaises(ProjectionError):
            projector_err.project(self.profile)

if __name__ == "__main__":
    unittest.main()
