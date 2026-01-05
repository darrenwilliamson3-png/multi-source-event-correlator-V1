import json
import sys
import argparse
from datetime import datetime

EXIT_OK = 0
EXIT_SCHEMA_ERROR = 2
EXIT_RUNTIME_ERROR = 1

REQUIRED_FIELDS = {
    "timestamp": str,
    "user": str,
    "source": str,
    "action": str,
    "result": str
}

ALLOWED_RESULTS = {"success", "fail"}

def parse_args():
    parser = argparse.ArgumentParser(description='Multi Source Correlator'
    )

    parser.add_argument(
        "--input",
        type=str,
        required=True,
        metavar="File",
        help="Path to input JSON file"
    )

    parser.add_argument(
        "--window",
        required=False,
        type=int,
        default=10,
        help="Reports all error events within a set time period (default = 10 minutes)",
    )

    parser.add_argument(
        "--json",
        metavar="FILE",
        type=str,
        help="Export to a json file",
    )

    parser.add_argument(
        "--quiet",
        required= False,
        action="store_true",
        help="Suppress console output",
    )

    parser.add_argument(
        "--dump",
        action="store_true",
        help="Force JSON export even if no errors detected (testing only)"
    )

    return parser.parse_args()

def load_events(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def validate_event_schema(event: dict):
    """
    Validate a single event.
    Returns (is_valid: bool, error_reason: str | None)
    """
    # 1. Must be a dict
    if not isinstance(event, dict):
        return False, "Event is not an object"

    # 2. Required fields & types
    for field, expected_type in REQUIRED_FIELDS.items():
        if field not in event:
            return False, f'missing required field "{field}"'

        if not isinstance(event[field], expected_type):
            return False, f'field "{field}" must be {expected_type.__name__}'

    # 3. Validate result value
    if event["result"] not in ALLOWED_RESULTS:
        return False, f'invalid result "{event["result"]}"'

    return True, None


def validate_events(records):
    """
    Validate basic structure of records.
    Raises error and exits if validation fails.
    """
    if not isinstance(records, list):
        raise ValueError("ERROR: JSON root must be a list")

    valid_events = []
    invalid_events = []

    for idx, record in enumerate(records, start=1):
        is_valid, error = validate_event_schema(record)
        if is_valid:
            valid_events.append(record)
        else:
            invalid_events.append({
                "index": idx,
                "error": error,
                "event": record
            })

    return valid_events, invalid_events

VALID_RESULTS = {"success", "fail"}

def normalize_events(valid_events):
    normalized = []

    for event in valid_events:
        result = event["result"].lower()

        success = result == "success"

        normalized.append({
            "timestamp": datetime.fromisoformat(event["timestamp"]),
            "user": event["user"],
            "source": event["source"],
            "action": event["action"],
            "result": success,
        })

    return normalized

def correlate_events(normalized_events, window_minutes):
    """
    Very simple correlation:
    - group failed logins by (user, source)
    - return any group with 3+ failures
    """
    from collections import defaultdict
    from datetime import timedelta

    failures = defaultdict(list)
    alerts = []

    window = timedelta(minutes=window_minutes)

    for event in normalized_events:
        if event["action"] != "login":
            continue
        if event["result"] is True:
            continue

        key = (event["user"], event["source"])
        failures[key].append(event["timestamp"])

        # Keep only events in window
        failures[key] = [
            ts for ts in failures[key]
            if ts >= event["timestamp"] - window
        ]

        if len(failures[key]) == 3:
            alerts.append({
                "type": "failed login burst",
                "user": event["user"],
                "source": event["source"],
                "count": len(failures[key]),
                "first_seen": failures[key][0].isoformat(),
                "last_seen": failures[key][-1].isoformat(),
            })
            failures[key].clear()   # prevent duplicates

    return alerts

def summarize_results(valid_events, schema_errors, correlated):
    """
    Build final report structure for output.
    """

    return {
        "summary": {
            "total_events": len(valid_events) + len(schema_errors),
            "valid events": len(valid_events),
            "schema errors": len(schema_errors),
            "alerts_detected": len(correlated),
        },
        "schema_errors": schema_errors,
        "alerts": correlated,
    }

def export_json(data, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def main():
    try:
        args = parse_args()

        raw_events = load_events(args.input)

        valid_events, schema_errors = validate_events(raw_events)

        normalized = normalize_events(valid_events)

        correlated = correlate_events(normalized, args.window)

        summary = summarize_results(
            valid_events=valid_events,
            schema_errors=schema_errors,
            correlated=correlated
        )

        if not args.quiet:
            print(summary)

        if schema_errors:
            if args.json:
                export_json({
                    "summary": summary,
                    "schema_errors": schema_errors,
                    "alerts": []
                }, args.json)
            return EXIT_SCHEMA_ERROR

    except ValueError as e:
        print(f"SCHEMA ERROR: {e}", file=sys.stderr)
        return EXIT_SCHEMA_ERROR

    except Exception as e:
        print(f"RUNTIME ERROR: {e}", file=sys.stderr)
        return EXIT_RUNTIME_ERROR

    return EXIT_OK

if __name__ == '__main__':
    sys.exit(main())
