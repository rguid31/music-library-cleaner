"""
Reporting and logging utilities.
"""

import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, Any, List


@dataclass
class ProcessingRecord:
    """Record of processing actions for a single file."""
    file: str
    before: Dict[str, Any]
    after: Dict[str, Any]
    actions: List[str]
    errors: List[str]
    youtube: Dict[str, Any]


def write_report(report_path: Path, src_root: Path, dest_root: Path, 
                apply: bool, use_youtube: bool, scanned: int, processed: int,
                records: List[ProcessingRecord] = None, verbose: bool = False) -> None:
    """Write processing report to JSON file."""
    report = {
        "src_root": str(src_root),
        "dest_root": str(dest_root),
        "apply": bool(apply),
        "use_youtube": bool(use_youtube),
        "scanned_files": scanned,
        "processed_files": processed,
    }
    
    if verbose and records:
        report["records"] = [asdict(r) for r in records]

    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")