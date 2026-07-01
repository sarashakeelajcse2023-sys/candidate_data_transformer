# Multi-Source Candidate Data Transformer

A clean, deterministic, and explainable data pipeline built in Python to ingest, clean, normalize, merge, and project candidate profiles from multiple structured (CSV, JSON) and unstructured (Resume TXT, Recruiter Notes TXT) data sources.

Developed as an assignment submission for Eightfold's Engineering Intern role.

---

## Features
- **Deterministic Parsers**: Parses raw recruiter CSVs, ATS JSON dumps, and extracts candidate details from unstructured resume text files and recruiter notes using robust regular expressions and pattern-matching heuristics.
- **Data Normalization**: Cleans and standardizes names (Title Case), email (lowercase), phones (E.164 formatting), dates (YYYY-MM), locations (ISO-3166 alpha-2 country codes), and skills (canonical mappings).
- **Entity Resolution**: Groups candidate records belonging to the same individual by matching overlapping emails or phone numbers.
- **Conflict Resolution**: Selects values for candidate profile fields based on source confidence weights (ATS: 0.85, Recruiter CSV: 0.75, Resume: 0.60, Recruiter Notes: 0.50), falling back to longer/more descriptive strings.
- **Provenance Tracking**: Records the exact source file and method used to resolve every field in the final output.
- **Projection Layer**: Reshapes the internal canonical profile structure using a runtime configuration JSON (selects fields, resolves indexes like `emails[0]`, handles missing fields, and runs type-check validation).

---

## Directory Structure

```
candidate_data_transformer/
│
├── data/                       # Messy input files (CSV, JSON, text)
│   ├── recruiter_export.csv
│   ├── ats.json
│   ├── resume.txt
│   └── recruiter_notes.txt
│
├── config/                     # Configuration files
│   └── projection_config.json
│
├── src/                        # Source code
│   ├── __init__.py
│   ├── models.py               # Canonical profile and schemas
│   ├── parser.py               # Ingestors and text extractors
│   ├── normalizer.py           # Standardizing utilities
│   ├── merger.py               # Entity resolution and conflict policies
│   ├── projector.py            # Custom projection and validation layer
│   └── cli.py                  # CLI implementation
│
├── tests/                      # Unit tests
│   ├── __init__.py
│   └── test_pipeline.py
│
├── run.py                      # Main entrypoint script (Default/Custom runner)
├── README.md                   # Setup and usage guide
└── design_document.md          # Stage 1 Design document
```

---

## Setup & Running

### Requirements
- Python 3.8+ (No external dependencies required!)

### 1. Run the Pipeline with Default Inputs
To execute the pipeline on the messy default inputs and configuration files, run:
```bash
python run.py
```
This automatically produces two files:
- `canonical_output.json`: Full clean profiles containing **all candidate fields**.
- `projected_output.json`: Profiles mapped and filtered according to the rules in `config/projection_config.json`.

### 2. Run the Pipeline with Custom Inputs/Configs (CLI Mode)
To run the transformer using custom inputs, a custom configuration file, or to print/save to a custom path:
```bash
python run.py --inputs data/recruiter_export.csv data/ats.json data/resume.txt data/recruiter_notes.txt --config config/projection_config.json --output output.json

python run.py --inputs data/recruiter_export.csv data/ats.json data/resume.txt data/recruiter_notes.txt --config config/projection_config_debug.json --output custom_output.json
```
If `--output` is omitted, the resulting JSON profiles will print directly to standard output.

### 3. Run Unit Tests
To verify all individual components (parsers, normalizers, merger, projector, validation), run:
```bash
python -m unittest discover -s tests
```

---

## Projection Configurations

You can modify `config/projection_config.json` to alter the final JSON structure without changing any code.

Example Config:
```json
{
  "fields": [
    { "path": "candidate_id", "type": "string", "required": true },
    { "path": "full_name", "type": "string", "required": true },
    { "path": "primary_email", "from": "emails[0]", "type": "string", "required": true },
    { "path": "phone", "from": "phones[0]", "type": "string", "normalize": "E164" },
    { "path": "skills", "from": "skills[].name", "type": "string[]", "normalize": "canonical" }
  ],
  "include_confidence": true,
  "include_provenance": true,
  "on_missing": "null"
}
```
