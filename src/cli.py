import argparse
import json
import os
import sys
from typing import List, Dict, Any

from src.parser import CSVRecruiterParser, ATSJsonParser, TextResumeParser, RecruiterNotesParser
from src.merger import CandidateMerger
from src.projector import ProfileProjector, ProjectionError

def detect_and_parse(file_path: str) -> List[Dict[str, Any]]:
    filename = os.path.basename(file_path).lower()
    
    if not os.path.exists(file_path):
        print(f"Warning: File not found: {file_path}", file=sys.stderr)
        return []
        
    print(f"Parsing: {file_path} ... ", end="")
    
    try:
        if filename.endswith(".csv"):
            parser = CSVRecruiterParser(file_path)
            records = parser.parse()
        elif filename.endswith(".json"):
            parser = ATSJsonParser(file_path)
            records = parser.parse()
        elif filename.endswith(".txt"):
            if "resume" in filename:
                parser = TextResumeParser(file_path)
                records = parser.parse()
            elif "notes" in filename:
                parser = RecruiterNotesParser(file_path)
                records = parser.parse()
            else:
                print("unknown text format. Defaulting to Resume Parser.")
                parser = TextResumeParser(file_path)
                records = parser.parse()
        else:
            print("unsupported format. Skipping.")
            return []
            
        print(f"Success! Extracted {len(records)} raw record(s).")
        return records
    except Exception as e:
        print(f"Failed! Error: {e}", file=sys.stderr)
        return []

def run_pipeline(inputs: List[str], config_path: str, output_path: str) -> int:
    if not os.path.exists(config_path):
        print(f"Error: Configuration file not found: {config_path}", file=sys.stderr)
        return 1
        
    with open(config_path, 'r', encoding='utf-8') as f:
        try:
            config = json.load(f)
        except json.JSONDecodeError as e:
            print(f"Error: Invalid configuration JSON: {e}", file=sys.stderr)
            return 1

    all_raw_records = []
    for input_file in inputs:
        records = detect_and_parse(input_file)
        all_raw_records.extend(records)
        
    if not all_raw_records:
        print("Error: No raw candidate records were parsed.", file=sys.stderr)
        return 1

    print(f"\nTotal raw records ingested: {len(all_raw_records)}")

    print("Executing Entity Resolution and Merging...")
    merger = CandidateMerger()
    groups = merger.group_records(all_raw_records)
    print(f"Identified {len(groups)} unique candidate(s) from input sources.")

    canonical_profiles = []
    for g in groups:
        profile = merger.merge_group(g)
        canonical_profiles.append(profile)

    print("Executing Configurable Projection and Schema Validation...")
    projector = ProfileProjector(config)
    projected_profiles = []
    
    validation_failures = 0
    for profile in canonical_profiles:
        try:
            projected = projector.project(profile)
            projected_profiles.append(projected)
        except ProjectionError as e:
            print(f"Validation Failure for candidate {profile.full_name}: {e}", file=sys.stderr)
            validation_failures += 1

    if validation_failures > 0:
        print(f"Warning: {validation_failures} profile(s) failed schema validation.", file=sys.stderr)

    if output_path:
        out_dir = os.path.dirname(output_path)
        if out_dir and not os.path.exists(out_dir):
            os.makedirs(out_dir, exist_ok=True)
            
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(projected_profiles, f, indent=2)
        print(f"\nSuccess! Saved {len(projected_profiles)} clean candidate profile(s) to: {output_path}")
    else:
        print("\nProjected Output JSON:")
        print(json.dumps(projected_profiles, indent=2))
        
    return 0

def main():
    parser = argparse.ArgumentParser(
        description="Multi-Source Candidate Data Transformer"
    )
    parser.add_argument(
        "--inputs",
        nargs="+",
        required=True,
        help="Paths to input files"
    )
    parser.add_argument(
        "--config",
        required=True,
        help="Path to the projection configuration JSON file"
    )
    parser.add_argument(
        "--output",
        help="Path to save the resulting projected JSON profiles"
    )

    args = parser.parse_args()
    sys.exit(run_pipeline(args.inputs, args.config, args.output))

if __name__ == "__main__":
    main()
