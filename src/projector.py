import re
from typing import Dict, Any, List, Optional
from src.models import CanonicalProfile
from src.normalizer import normalize_phone, normalize_skill

class ProjectionError(Exception):
    """Raised when projection or validation fails."""
    pass

class ProfileProjector:
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.fields_config = config.get("fields", [])
        self.on_missing = config.get("on_missing", "null")  # "null", "omit", "error"
        self.include_confidence = config.get("include_confidence", True)
        self.include_provenance = config.get("include_provenance", True)

    def project(self, profile: CanonicalProfile) -> Dict[str, Any]:
        """
        Projects a CanonicalProfile into a dictionary structure based on config.
        """
        output = {}
        profile_dict = profile.to_dict()

        for field_cfg in self.fields_config:
            dest_path = field_cfg.get("path")
            from_path = field_cfg.get("from", dest_path)
            field_type = field_cfg.get("type", "any")
            required = field_cfg.get("required", False)
            norm_type = field_cfg.get("normalize")

            val = self._resolve_path(profile_dict, from_path)

            if val is None or val == [] or val == {}:
                if required:
                    raise ProjectionError(f"Required field '{dest_path}' (from '{from_path}') is missing.")
                
                if self.on_missing == "error":
                    raise ProjectionError(f"Field '{dest_path}' is missing and on_missing is set to 'error'.")
                elif self.on_missing == "omit":
                    continue
                else:
                    val = None

            if val is not None and norm_type:
                val = self._apply_normalization(val, norm_type)

            self._validate_type(dest_path, val, field_type)
            output[dest_path] = val

        if self.include_confidence:
            output["overall_confidence"] = profile.overall_confidence
            
        if self.include_provenance:
            output["provenance"] = [
                {"field": p.field, "source": p.source, "method": p.method}
                for p in profile.provenance
            ]

        return output

    def _resolve_path(self, data: Dict[str, Any], path: str) -> Any:
        if not path:
            return None

        # 1. Matches list[index] like "emails[0]"
        idx_match = re.match(r"^(\w+)\[(\d+)\]$", path)
        if idx_match:
            field = idx_match.group(1)
            index = int(idx_match.group(2))
            lst = data.get(field, [])
            if isinstance(lst, list) and index < len(lst):
                return lst[index]
            return None

        # 2. Matches list[].attribute like "skills[].name"
        attr_match = re.match(r"^(\w+)\[\]\.(\w+)$", path)
        if attr_match:
            field = attr_match.group(1)
            attr = attr_match.group(2)
            lst = data.get(field, [])
            if isinstance(lst, list):
                results = []
                for item in lst:
                    if isinstance(item, dict) and attr in item:
                        results.append(item[attr])
                return results
            return None

        return data.get(path)

    def _apply_normalization(self, val: Any, norm_type: str) -> Any:
        norm_lower = norm_type.lower()
        if norm_lower == "e164":
            if isinstance(val, list):
                return [normalize_phone(v) for v in val if normalize_phone(v)]
            return normalize_phone(val)
        elif norm_lower == "canonical":
            if isinstance(val, list):
                return [normalize_skill(v) for v in val]
            return normalize_skill(val)
        return val

    def _validate_type(self, path: str, val: Any, expected_type: str) -> None:
        if val is None:
            return

        if expected_type == "string":
            if not isinstance(val, str):
                raise ProjectionError(f"Type validation failed for '{path}': Expected string, got {type(val).__name__}.")
        elif expected_type == "number":
            if not isinstance(val, (int, float)):
                raise ProjectionError(f"Type validation failed for '{path}': Expected number, got {type(val).__name__}.")
        elif expected_type == "boolean":
            if not isinstance(val, bool):
                raise ProjectionError(f"Type validation failed for '{path}': Expected boolean, got {type(val).__name__}.")
        elif expected_type == "object":
            if not isinstance(val, dict):
                raise ProjectionError(f"Type validation failed for '{path}': Expected object/dict, got {type(val).__name__}.")
        elif expected_type == "string[]":
            if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                raise ProjectionError(f"Type validation failed for '{path}': Expected list of strings, got {type(val).__name__}.")
        elif expected_type == "object[]":
            if not isinstance(val, list) or not all(isinstance(x, dict) for x in val):
                raise ProjectionError(f"Type validation failed for '{path}': Expected list of objects, got {type(val).__name__}.")
