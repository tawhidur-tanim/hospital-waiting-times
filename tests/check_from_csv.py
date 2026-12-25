"""Works out Southampton's figures straight from the CSV files, separately from the database,
and compares them with the ones in 01_check_figures.sql.

    python tests/check_from_csv.py
"""
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
CHECK_FILE = ROOT / "tests" / "01_check_figures.sql"


def read_expected():
    """The rows in the SQL file look like (202104, 'C_130', 5982, 3606, 504, 1456, 1066)"""
    expected = {}
    pattern = r"\((\d{6}), '(\w+)', (\d+), (\d+), (\d+), (\d+), (\d+)\)"
    for row in re.findall(pattern, CHECK_FILE.read_text()):
        month, specialty = row[0], row[1]
        expected[(month, specialty)] = [int(value) for value in row[2:]]
    return expected


def add_up(cells):
    # An empty cell means 0.
    return sum(int(cell or 0) for cell in cells)


def work_out(month):
    """Waiting, under 18 weeks, 52 weeks or more, new and treated for each specialty."""
    figures = {}
    path = ROOT / "data" / f"{month[:4]}-{month[4:]}.csv"
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as file:
        reader = csv.reader(file)
        header = next(reader)
        provider = header.index("Provider Org Code")
        part = header.index("RTT Part Type")
        specialty = header.index("Treatment Function Code")
        total = header.index("Total All")
        week_0 = header.index("Gt 00 To 01 Weeks SUM 1")
        week_18 = week_0 + 18
        week_52 = week_0 + 52
        week_end = week_0 + 105  # the last one is 104 weeks or more

        # There is a row for each commissioner, so add them together.
        for row in reader:
            if row[provider] != "RHM":
                continue
            result = figures.setdefault(row[specialty], [0, 0, 0, 0, 0])
            if row[part] == "Part_2":
                result[0] += add_up([row[total]])
                result[1] += add_up(row[week_0:week_18])
                result[2] += add_up(row[week_52:week_end])
            elif row[part] == "Part_3":
                result[3] += add_up([row[total]])
            elif row[part] in ("Part_1A", "Part_1B"):
                result[4] += add_up([row[total]])
    return figures


def main():
    expected = read_expected()
    if not expected:
        sys.exit(f"No figures found in {CHECK_FILE.name}.")

    wrong = 0
    for month in sorted({key[0] for key in expected}):
        figures = work_out(month)
        for (row_month, specialty), values in expected.items():
            if row_month != month:
                continue
            found = figures.get(specialty)
            line = f"{month} {specialty} {found}"
            if found != values:
                line += f" doesn't match {values}"
                wrong += 1
            print(line)

    if wrong > 0:
        sys.exit(f"{wrong} of {len(expected)} rows don't match.")
    print(f"All {len(expected)} rows match.")


if __name__ == "__main__":
    main()
