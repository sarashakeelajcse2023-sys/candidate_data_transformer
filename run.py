#!/usr/bin/env python
"""
Main entrypoint for the Multi-Source Candidate Data Transformer.
Provides both a default auto-runner mode and custom CLI argument mode.
"""
import sys
import os
import json
from src.cli import run_pipeline, detect_and_parse, main
from src.merger import CandidateMerger
from src.projector import ProfileProjector, ProjectionError

def run_defaults() -> int:
    data_dir = "data"
    config_path = os.path.join("config", "projection_config.json")
    canonical_out = "canonical_output.json"
    projected_out = "projected_output.json"

    # Default inputs
    inputs = [
        os.path.join(data_dir, "recruiter_export.csv"),
        os.path.join(data_dir, "ats.json"),
        os.path.join(data_dir, "resume.txt"),
        os.path.join(data_dir, "recruiter_notes.txt"),
    ]

    print("====================================================")
    print("Multi-Source Candidate Data Transformer - Default Run")
    print("====================================================\n")

    # Verify input files exist
    missing_inputs = [f for f in inputs if not os.path.exists(f)]
    if missing_inputs:
        print(f"Error: The following default inputs are missing: {missing_inputs}")
        print("Please make sure you are executing run.py from the project root directory.")
        return 1

    # 1. Parse all inputs
    all_raw_records = []
    for file_path in inputs:
        records = detect_and_parse(file_path)
        all_raw_records.extend(records)

    print(f"\nTotal raw records ingested: {len(all_raw_records)}")

    # 2. Entity Resolution & Merging
    print("\n--- Step 1: Merging & Entity Resolution ---")
    merger = CandidateMerger()
    groups = merger.group_records(all_raw_records)
    print(f"Identified {len(groups)} unique candidate(s).")

    canonical_profiles = [merger.merge_group(g) for g in groups]

    # Save Canonical profiles (Default Output with all fields)
    canonical_data = [p.to_dict() for p in canonical_profiles]
    with open(canonical_out, 'w', encoding='utf-8') as f:
        json.dump(canonical_data, f, indent=2)
    print(f"Saved default canonical profiles (all fields) to: {canonical_out}")

    # 3. Projection and Validation (Config Projection)
    print("\n--- Step 2: Configuration-based Projection & Validation ---")
    if not os.path.exists(config_path):
        print(f"Error: Default configuration file not found at {config_path}.")
        return 1

    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    projector = ProfileProjector(config)
    projected_profiles = []
    
    validation_failures = 0
    for profile in canonical_profiles:
        try:
            projected = projector.project(profile)
            projected_profiles.append(projected)
        except ProjectionError as e:
            print(f"Validation Failure for {profile.full_name}: {e}")
            validation_failures += 1

    # Save Projected profiles
    with open(projected_out, 'w', encoding='utf-8') as f:
        json.dump(projected_profiles, f, indent=2)
    print(f"Saved custom projected profiles to: {projected_out}")

    print("\n====================================================")
    print("Default execution completed successfully!")
    print(f"1. Check '{canonical_out}' for the full un-projected profiles.")
    print(f"2. Check '{projected_out}' for the custom config-projected profiles.")
    print("\nTo run with custom inputs/configs, use command line arguments:")
    print("  python run.py --inputs <files...> --config <config_file> [--output <out_file>]")
    print("====================================================")
    return 0

if __name__ == "__main__":
    # If no arguments are provided, run default demo pipeline.
    # Otherwise, run using command line arguments parser.
    if len(sys.argv) == 1:
        sys.exit(run_defaults())
    else:
        main()
