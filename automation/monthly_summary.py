"""Write a one-page Word summary of a trust's waiting list for one month.

    python monthly_summary.py --trust RHM
    python monthly_summary.py --all --month 202609
"""
import argparse
import io
import string
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Cm, Pt, RGBColor
from matplotlib import font_manager

AUTHOR = "Tawhidur Rahman Tanim"
MIN_TRUST = 5000       # --all leaves out trusts with smaller lists
MIN_SPECIALTY = 500    # smaller ones jump around too much from month to month
MAX_WORSE = 5
MAX_BETTER = 3
MAX_JUMP = 0.15        # a bigger change than this gets a warning
UNDER_18 = "% under 18 weeks"
OVER_52 = "% waiting 52 weeks or more"
BLUE = "#1F4E79"
FORECAST = Path(__file__).parents[1] / "forecast" / "output" / "forecast.csv"

# The published names for these are hard to read.
GROUP_NAMES = {
    "X02": "Other medical services",
    "X03": "Other mental health services",
    "X04": "Other paediatric services",
    "X05": "Other surgical services",
    "X06": "Other services",
}

# How to word each result from report.monthly_change. A longer list is bad,
# but a bigger share under 18 weeks is good.
RANGE_WORDS = {
    "Waiting": {
        "Above usual range": "bigger than usual",
        "Below usual range": "smaller than usual",
    },
    UNDER_18: {
        "Above usual range": "better than usual",
        "Below usual range": "worse than usual",
    },
    OVER_52: {
        "Above usual range": "worse than usual",
        "Below usual range": "better than usual",
    },
}
RANGE_NAMES = {
    "Waiting": "the waiting list",
    UNDER_18: "the share under 18 weeks",
    OVER_52: "the share at 52 weeks or more",
}

FIGURES = """
SELECT month_key, month_end, provider_code, provider_name, specialty_code, specialty_name,
       waiting, within_18_weeks, over_52_weeks
FROM report.trust_month
WHERE month_key BETWEEN ? AND ?
"""
RANGES = """
SELECT provider_code, specialty_code, measure, result
FROM report.monthly_change
WHERE month_key = ? AND measure IN ('Waiting', '% under 18 weeks', '% waiting 52 weeks or more')
"""


def read(connection, query, values):
    cursor = connection.execute(query, values)
    columns = [c[0] for c in cursor.description]
    return pd.DataFrame.from_records(cursor.fetchall(), columns=columns)


def connect(args):
    import pyodbc
    drivers = [d for d in pyodbc.drivers() if d.startswith("ODBC Driver")]
    if not drivers:
        raise SystemExit("Install the Microsoft ODBC Driver for SQL Server first.")
    return pyodbc.connect(
        f"DRIVER={{{drivers[-1]}}};SERVER={args.server};DATABASE={args.database};"
        "Trusted_Connection=yes;TrustServerCertificate=yes"
    )


def load_data(args):
    connection = connect(args)
    month = args.month
    if not month:
        month = connection.execute("SELECT MAX(month_key) FROM report.trust_month").fetchval()

    # Month keys are yyyymm, so taking off 100 goes back a year.
    figures_query, figures_values = FIGURES, [month - 200, month]
    ranges_query, ranges_values = RANGES, [month]
    if args.trust:
        figures_query += " AND provider_code = ?"
        figures_values.append(args.trust)
        ranges_query += " AND provider_code = ?"
        ranges_values.append(args.trust)

    figures = read(connection, figures_query, figures_values)
    ranges = read(connection, ranges_query, ranges_values)
    connection.close()
    return month, figures, ranges


def month_name(key):
    return pd.to_datetime(str(key), format="%Y%m").strftime("%B %Y")


def tidy_name(name):
    words = string.capwords(name).replace("Nhs", "NHS")
    return words.replace(" And ", " and ").replace(" Of ", " of ")


def join(words):
    """a, b and c"""
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + " and " + words[-1]


def count_change(now, before):
    if now == before:
        return "no change"
    direction = "up" if now > before else "down"
    return f"{direction} {abs(now - before):,.0f}"


def point_change(now, before):
    size = f"{abs(now - before):.1f}"
    if size == "0.0":  # too small to show, so don't say "up 0.0"
        return "no change"
    direction = "up" if now > before else "down"
    return f"{direction} {size} points"


def compare(figures, ranges, month):
    """One row per specialty: this month, the same month last year and the usual range results."""
    figures = figures.copy()
    waiting = figures["waiting"].where(figures["waiting"] > 0)  # avoids dividing by 0
    figures["under_18"] = 100 * figures["within_18_weeks"] / waiting
    figures["over_52"] = 100 * figures["over_52_weeks"] / waiting

    now = figures[figures["month_key"] == month].set_index("specialty_code")
    before = figures[figures["month_key"] == month - 100].set_index("specialty_code")
    before = before[["waiting", "over_52_weeks", "under_18", "over_52"]]

    results = ranges.pivot(index="specialty_code", columns="measure", values="result")
    results = results.reindex(columns=["Waiting", UNDER_18, OVER_52])
    return now.join(before, rsuffix="_before").join(results)


def choose_specialties(table):
    """Pick the specialties for the "to look at" and "getting better" tables."""
    is_specialty = table.index != "C_999"
    rows = table[is_specialty & (table["waiting"] >= MIN_SPECIALTY)].copy()

    worse = (rows[UNDER_18] == "Below usual range") | (rows[OVER_52] == "Above usual range")

    # One share can be better while the other is worse. That only goes in the first table.
    better = (rows[UNDER_18] == "Above usual range") | (rows[OVER_52] == "Below usual range")
    under_18_held = rows["under_18"] >= rows["under_18_before"]
    over_52_held = rows["over_52"] <= rows["over_52_before"]
    better = better & ~worse & under_18_held & over_52_held

    rows["fall"] = rows["over_52_weeks_before"] - rows["over_52_weeks"]
    worse_rows = rows[worse].sort_values("over_52_weeks", ascending=False)
    better_rows = rows[better].sort_values("fall", ascending=False).head(MAX_BETTER)
    return worse_rows, better_rows


def range_text(row):
    # Measures with the same wording share a part of the sentence:
    # "the waiting list and the share under 18 weeks are within the usual range"
    groups = {}
    for measure, name in RANGE_NAMES.items():
        result = row[measure]
        if pd.isna(result):
            continue
        wording = RANGE_WORDS[measure].get(result, "within the usual range")
        if wording not in groups:
            groups[wording] = []
        groups[wording].append(name)
    if not groups:
        return "There isn't enough history yet to say what is usual for this trust."

    parts = []
    for wording, names in groups.items():
        verb = "are" if len(names) > 1 else "is"
        parts.append(f"{join(names)} {verb} {wording}")

    text = parts[-1]
    if len(parts) > 1:
        text = ", ".join(parts[:-1]) + ", and " + text
    return text[0].upper() + text[1:] + "."


def summary_text(row, month):
    """The opening sentences on the whole trust."""
    last_year = month_name(month - 100)
    waiting = f"The waiting list had {row['waiting']:,.0f} waits at the end of {month_name(month)}"
    under_18 = f"Of these, {row['under_18']:.1f}% were under 18 weeks"
    over_52 = f"The number at 52 weeks or more was {row['over_52_weeks']:,.0f}"

    if pd.isna(row["waiting_before"]):
        return [
            f"{waiting}. There are no figures for {last_year} to compare with.",
            f"{under_18}.",
            f"{over_52}.",
            range_text(row),
        ]

    waiting_change = count_change(row["waiting"], row["waiting_before"])
    if waiting_change != "no change":
        percent = abs(row["waiting"] / row["waiting_before"] - 1)
        waiting_change += f" ({percent:.1%})"
    under_18_change = point_change(row["under_18"], row["under_18_before"])
    under_18_change = under_18_change.replace("points", "percentage points")
    over_52_change = count_change(row["over_52_weeks"], row["over_52_weeks_before"])

    return [
        f"{waiting}, {waiting_change} on {last_year}.",
        f"{under_18}, {under_18_change} on the year.",
        f"{over_52}, {over_52_change} on the year.",
        range_text(row),
    ]


def jump_text(total, month):
    """Warn about a jump in the list, often a merger, that makes last year hard to compare."""
    waiting = total.set_index("month_key")["waiting"].sort_index()
    waiting = waiting.loc[month - 100:]
    change = waiting.pct_change()
    jumps = change[change.abs() > MAX_JUMP]
    if jumps.empty:
        return None

    jump_month = jumps.index[-1]
    position = waiting.index.get_loc(jump_month)
    month_before = waiting.index[position - 1]
    size = jumps[jump_month]
    direction = "up" if size > 0 else "down"
    return (f"The list went {direction} by {abs(size):.0%} between {month_name(month_before)} "
            f"and {month_name(jump_month)}. After a change that big, the two years may not cover the same services, "
            "so take care with the comparisons on this page.")


def forecast_text(forecast, trust, month):
    if forecast is None:
        return None
    is_trust = forecast["provider_code"] == trust
    is_waiting = forecast["measure"] == "waiting"
    rows = forecast[is_trust & is_waiting].sort_values("month_end")
    if rows.empty:
        return None

    # Leave it out if the forecast was made from a different month. MonthEnd(2) from
    # the 1st gives the end of the next month.
    next_month_end = pd.to_datetime(str(month), format="%Y%m") + pd.offsets.MonthEnd(2)
    if pd.Timestamp(rows["month_end"].iloc[0]) != next_month_end:
        return None

    last = rows.iloc[-1]
    last_month = pd.Timestamp(last["month_end"])
    low = round(last["low"], -2)  # nearest 100
    high = round(last["high"], -2)
    return (f"By {last_month:%B %Y} the list is likely to be between "
            f"{low:,.0f} and {high:,.0f} waits, going by past changes.")


def chart_data(total, month):
    """The last 24 months. A missing month stays empty so the line breaks there."""
    last = pd.to_datetime(str(month), format="%Y%m")
    months = pd.date_range(end=last, periods=24, freq="MS")
    dates = pd.to_datetime(total["month_key"].astype(str), format="%Y%m")
    return total.set_index(dates)["waiting"].reindex(months)


def pick_font():
    # Carlito is the free font with the same widths as Calibri.
    installed = {font.name for font in font_manager.fontManager.ttflist}
    for name in ("Calibri", "Carlito"):
        if name in installed:
            return name
    return "DejaVu Sans"  # comes with matplotlib


def draw_chart(waiting):
    plt.rcParams["font.family"] = pick_font()
    fig, ax = plt.subplots(figsize=(6.7, 2.1), dpi=200)
    x = list(range(len(waiting)))
    ax.plot(x, waiting.to_numpy(dtype=float), color=BLUE, linewidth=2, marker="o", markersize=3.5)

    latest = waiting.iloc[-1]
    ax.annotate(f"{latest:,.0f}", (x[-1], latest), xytext=(7, 0),
                textcoords="offset points", va="center", fontsize=9, color="#333333")

    ticks = x[2::3]  # every third month, ending on the latest
    labels = [waiting.index[i].strftime("%b %Y") for i in ticks]
    ax.set_xticks(ticks, labels)
    ax.yaxis.set_major_locator(plt.MaxNLocator(4, integer=True))
    ax.yaxis.set_major_formatter("{x:,.0f}")
    ax.grid(axis="y", color="#E3E3E3", linewidth=0.8)
    ax.tick_params(length=0, labelsize=8.5, colors="#555555")
    ax.spines[:].set_visible(False)
    image = io.BytesIO()
    fig.savefig(image, bbox_inches="tight", metadata={"Software": None})
    plt.close(fig)
    image.seek(0)
    return image


def cell_texts(row):
    """The three number cells for one specialty."""
    waiting = f"{row['waiting']:,.0f}"
    under_18 = f"{row['under_18']:.1f}%"
    over_52 = f"{row['over_52_weeks']:,.0f} ({row['over_52']:.1f}%)"
    if pd.isna(row["waiting_before"]):
        waiting_change = under_18_change = over_52_change = "no figure last year"
    else:
        waiting_change = count_change(row["waiting"], row["waiting_before"])
        under_18_change = point_change(row["under_18"], row["under_18_before"])
        over_52_change = count_change(row["over_52_weeks"], row["over_52_weeks_before"])
    return [
        f"{waiting}, {waiting_change}",
        f"{under_18}, {under_18_change}",
        f"{over_52}, {over_52_change}",
    ]


def fill_cell(cell, text, bold, width):
    cell.width = Cm(width)
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_before = Pt(2)
    paragraph.paragraph_format.space_after = Pt(2)
    run = paragraph.add_run(text)
    run.bold = bold
    run.font.size = Pt(9.5)


def fill_row(table_row, texts, bold):
    widths = [4.8, 3.8, 4.4, 4.4]
    for i, cell in enumerate(table_row.cells):
        fill_cell(cell, texts[i], bold[i], widths[i])


def add_table(doc, rows, under_18_flag, over_52_flag):
    """A figure is bold if its result matches the flag, which is why the specialty was picked."""
    table = doc.add_table(rows=1, cols=4, style="Light List Accent 1")
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    headings = ["Specialty", "Waiting list", "Under 18 weeks", "52 weeks or more"]
    fill_row(table.rows[0], headings, [True, True, True, True])

    for code, row in rows.iterrows():
        name = GROUP_NAMES.get(code, row["specialty_name"])
        bold = [False, False, row[UNDER_18] == under_18_flag, row[OVER_52] == over_52_flag]
        fill_row(table.add_row(), [name] + cell_texts(row), bold)


def worse_text(count):
    if count == 0:
        return f"No specialty with {MIN_SPECIALTY} or more waits is worse than its usual range this month."
    if count == 1:
        text = f"1 specialty with {MIN_SPECIALTY} or more waits is worse than its usual range"
    else:
        text = f"{count} specialties with {MIN_SPECIALTY} or more waits are worse than their usual range"
    if count > MAX_WORSE:
        text += f". These {MAX_WORSE} have the most waits of 52 weeks or more"
    return text + ". The figures in bold are the reason, and changes are on last year."


def set_up_page(doc):
    page = doc.sections[0]
    page.page_width = Cm(21)
    page.page_height = Cm(29.7)
    page.left_margin = page.right_margin = Cm(1.8)
    page.top_margin = page.bottom_margin = Cm(1.5)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)

    doc.styles["Heading 1"].font.size = Pt(17)
    doc.styles["Heading 1"].paragraph_format.space_before = Pt(0)
    doc.styles["Heading 2"].font.size = Pt(13)
    doc.styles["Heading 2"].paragraph_format.space_before = Pt(10)
    for name in ("Heading 1", "Heading 2"):
        doc.styles[name].font.color.rgb = RGBColor.from_string(BLUE[1:])  # without the #
        doc.styles[name].paragraph_format.space_after = Pt(4)


def add_chart(doc, waiting):
    doc.add_heading(f"Waiting list, {waiting.index[0]:%B %Y} to {waiting.index[-1]:%B %Y}", 2)
    picture = doc.add_picture(draw_chart(waiting), width=Cm(17))
    # python-docx has no setting for alt text, so write it straight into the XML.
    picture._inline.docPr.set("descr", f"Line chart of the waiting list, ending at {waiting.iloc[-1]:,.0f}")

    note = "The scale doesn't start at zero."
    missing = [f"{m:%B %Y}" for m in waiting.index[waiting.isna()]]
    if missing:
        note = f"There are no figures for {join(missing)}, so the line has a gap. " + note
    small(doc, note)


def build_document(figures, ranges, month, forecast=None):
    table = compare(figures, ranges, month)
    total = figures[figures["specialty_code"] == "C_999"]
    whole_trust = table.loc["C_999"]
    worse, better = choose_specialties(table)

    doc = Document()
    set_up_page(doc)

    trust_name = tidy_name(whole_trust["provider_name"])
    doc.add_heading(trust_name, 1)
    subtitle = doc.add_heading(f"Waiting list summary, {month_name(month)}", 2)
    subtitle.paragraph_format.space_before = Pt(0)
    doc.add_paragraph(" ".join(summary_text(whole_trust, month)))

    warning = jump_text(total, month)
    if warning:
        doc.add_paragraph(warning)
    outlook = forecast_text(forecast, whole_trust["provider_code"], month)
    if outlook:
        doc.add_paragraph(outlook)

    add_chart(doc, chart_data(total, month))

    doc.add_heading("Specialties to look at", 2)
    doc.add_paragraph(worse_text(len(worse)))
    if len(worse) > 0:
        add_table(doc, worse.head(MAX_WORSE), "Below usual range", "Above usual range")

    doc.add_heading("Specialties getting better", 2)
    if len(better) > 0:
        doc.add_paragraph("The figures in bold are better than their usual range.")
        add_table(doc, better, "Above usual range", "Below usual range")
    else:
        doc.add_paragraph(f"No specialty with {MIN_SPECIALTY} or more waits is clearly better this month.")

    end = small(doc, "These figures count waits, not people waiting, because one person can have more than one wait. "
                     "The usual range comes from 12 earlier published months and leaves out the latest six. "
                     "Source: NHS England referral to treatment data.")
    end.paragraph_format.space_before = Pt(10)

    about = doc.core_properties
    about.author = AUTHOR
    about.last_modified_by = AUTHOR
    about.title = f"{trust_name}, {month_name(month)}"
    about.comments = ""  # python-docx puts its own note here
    about.created = about.modified = datetime.now()
    return doc


def small(doc, text):
    """Add a paragraph in small grey text."""
    paragraph = doc.add_paragraph()
    run = paragraph.add_run(text)
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
    return paragraph


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--trust", type=str.upper, help="trust code, for example RHM")
    which.add_argument("--all", action="store_true", help=f"every trust with more than {MIN_TRUST:,} waits")
    parser.add_argument("--month", type=int, help="for example 202609, the latest month if left out")
    parser.add_argument("--server", default="localhost")
    parser.add_argument("--database", default="HospitalWaits")
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "output")
    args = parser.parse_args()

    month, figures, ranges = load_data(args)
    now = figures[(figures["month_key"] == month) & (figures["specialty_code"] == "C_999")]
    if args.all:
        now = now[now["waiting"] > MIN_TRUST]
    trusts = sorted(now.loc[now["waiting"] > 0, "provider_code"])
    if not trusts:
        raise SystemExit(f"There are no figures for {args.trust or 'any trust'} in {month}.")

    forecast = pd.read_csv(FORECAST) if FORECAST.exists() else None
    args.output.mkdir(parents=True, exist_ok=True)
    for trust in trusts:
        trust_figures = figures[figures["provider_code"] == trust]
        trust_ranges = ranges[ranges["provider_code"] == trust]
        doc = build_document(trust_figures, trust_ranges, month, forecast)
        year, month_number = month // 100, month % 100
        doc.save(args.output / f"{trust}-{year}-{month_number:02d}.docx")
    word = "summary" if len(trusts) == 1 else "summaries"
    print(f"{len(trusts)} {word} saved in {args.output}")


if __name__ == "__main__":
    main()
