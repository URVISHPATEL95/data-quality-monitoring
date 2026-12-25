from pathlib import Path

from main import load_table
from quality_engine import run_quality_checks

sample = Path(__file__).resolve().parent.parent / "sample_data" / "sales_sample.csv"
report, clean, errors, warnings, log = run_quality_checks(load_table(str(sample)))

report.pop("column_profile")
print(report)
print(errors.to_string(index=False))
print(log.to_string(index=False))
