"""Validation for the reporting settings shared by both interfaces."""
from src.equipment_reporting import Thresholds, configured_completion_thresholds, person_key

DEFAULT_VENDORS = ["Vixxo", "Smart Care Equipment Solutions", "Mako Industries"]
ASSIGNEE_CLASSES = ("Field Technician", "Management-held", "Unverified Assignee", "Help Desk",
                    "Vendor", "Unassigned", "Other assignee")
NUMERIC_FIELDS = {
    "heavy": ("Heavy workload %", 100, 500),
    "low": ("Low workload %", 1, 100),
    "gap": ("Material difference (points)", .1, 100),
    "completion_green": ("Green completion threshold %", 1, 100),
    "completion_yellow": ("Yellow completion threshold %", 0, 99),
    "completion_orange": ("Orange completion threshold %", 0, 99),
}


def form_values(config):
    defaults = Thresholds()
    green, yellow, orange = configured_completion_thresholds(config)
    ratios = {
        "heavy": config.get("heavy", defaults.heavy),
        "low": config.get("low", defaults.low),
        "gap": config.get("gap", defaults.gap),
        "completion_green": green, "completion_yellow": yellow, "completion_orange": orange,
    }
    values = {key: round(value * 100, 3) for key, value in ratios.items()}
    values["vendors"] = "\n".join(config.get("vendors", DEFAULT_VENDORS))
    for key in ("aliases", "assignee_classifications"):
        values[key] = "\n".join(f"{name} = {value}" for name, value in config.get(key, {}).items())
    return values


def parse_mapping(value, error, classifications=None):
    mapping = {}
    for line in value.splitlines():
        if not line.strip():
            continue
        left, separator, right = line.partition("=")
        key = person_key(left)
        right = right.strip()
        if not separator or not key or not right or (classifications is not None and right not in classifications):
            raise ValueError(error)
        mapping[key] = right if classifications is not None else person_key(right)
    return mapping


def parse_form(data):
    if not isinstance(data, dict):
        raise ValueError("Enter reporting settings.")
    result = {}
    for key, (label, minimum, maximum) in NUMERIC_FIELDS.items():
        value = data.get(key)
        if type(value) not in (int, float) or not minimum <= value <= maximum:
            raise ValueError(f"{label} must be between {minimum} and {maximum}.")
        result[key] = value / 100
    if not result["completion_orange"] < result["completion_yellow"] < result["completion_green"]:
        raise ValueError("Completion thresholds must be ordered: orange < yellow < green.")
    for key in ("vendors", "aliases", "assignee_classifications"):
        if not isinstance(data.get(key), str):
            raise ValueError("Enter vendors, aliases, and overrides as text.")
    result["vendors"] = [line.strip() for line in data["vendors"].splitlines() if line.strip()]
    result["aliases"] = parse_mapping(data["aliases"], "Enter aliases as Scheduled Name = Reported Name.")
    result["assignee_classifications"] = parse_mapping(
        data["assignee_classifications"],
        "Enter assignee overrides as Reported Name = one of the listed classifications.",
        ASSIGNEE_CLASSES,
    )
    return result
