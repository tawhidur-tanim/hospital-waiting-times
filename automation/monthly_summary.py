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
MIN_SPECIALTY = 500    # smaller specialties move too much from month to month
MAX_WORSE = 5
MAX_BETTER = 3
MAX_JUMP = 0.15        # a bigger change between published months gets a warning
UNDER_18 = "% under 18 weeks"
OVER_52 = "% waiting 52 weeks or more"
BLUE = "#1F4E79"
FORECAST = Path(__file__).parents[1] / "forecast" / "output" / "forecast.csv"

# The published names for these groups are hard to read on their own.
GROUP_NAMES = {
    "X02": "Other medical services", "X03": "Other mental health services",
    "X04": "Other paediatric services", "X05": "Other surgical services", "X06": "Other services",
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
    """The chosen month, two years of figures up to it, and the usual-range results for it."""
    connection = connect(args)
    month = args.month or connection.execute("SELECT MAX(month_key) FROM report.trust_month").fetchval()
    only, trust = (" AND provider_code = ?", [args.trust]) if args.trust else ("", [])
    figures = read(connection, FIGURES + only, [month - 200, month] + trust)
    ranges = read(connection, RANGES + only, [month] + trust)
    connection.close()
    return month, figures, ranges


def month_name(key):
    return pd.to_datetime(str(key), format="%Y%m").strftime("%B %Y")


def tidy_name(name):
    words = string.capwords(name).replace("Nhs", "NHS")
    return words.replace(" And ", " and ").replace(" Of ", " of ")


def join(words):
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


def count_change(now, before):
    if now == before:
        return "no change"
    return f"{'up' if now > before else 'down'} {abs(now - before):,.0f}"


def point_change(now, before):
    size = f"{abs(now - before):.1f}"
    if size == "0.0":
        return "no change"
    return f"{'up' if now > before else 'down'} {size} points"


def compare(figures, ranges, month):
    """One row per specialty for the month, with last year's figures and the usual-range results."""
    waiting = figures["waiting"].where(figures["waiting"] > 0)
    figures = figures.assign(under_18=100 * figures["within_18_weeks"] / waiting,
                             over_52=100 * figures["over_52_weeks"] / waiting)
    numbers = ["waiting", "over_52_weeks", "under_18", "over_52"]
    now = figures[figures["month_key"] == month].set_index("specialty_code")
    before = figures[figures["month_key"] == month - 100].set_index("specialty_code")[numbers]
    results = ranges.pivot(index="specialty_code", columns="measure", values="result")
    results = results.reindex(columns=["Waiting", UNDER_18, OVER_52])
    return now.join(before, rsuffix="_before").join(results)


def choose_specialties(table):
    """Pick the rows for the two tables. Only specialties with MIN_SPECIALTY waits or more count.

    Worse: either share is worse than its usual range. Most waits of 52 weeks or more first.
    Better: either share is better than its usual range, and neither is worse than its range
    or than last year. Biggest fall in waits of 52 weeks or more first.
    """
    rows = table[(table.index != "C_999") & (table["waiting"] >= MIN_SPECIALTY)]
    rows = rows.assign(fall=rows["over_52_weeks_before"] - rows["over_52_weeks"])
    worse = (rows[UNDER_18] == "Below usual range") | (rows[OVER_52] == "Above usual range")
    better = (rows[UNDER_18] == "Above usual range") | (rows[OVER_52] == "Below usual range")
    better &= ~worse & (rows["under_18"] >= rows["under_18_before"]) & (rows["over_52"] <= rows["over_52_before"])
    return (rows[worse].sort_values("over_52_weeks", ascending=False),
            rows[better].sort_values("fall", ascending=False).head(MAX_BETTER))


def range_text(row):
    words = {"Waiting": ("bigger than usual", "smaller than usual"),
             UNDER_18: ("better than usual", "worse than usual"), OVER_52: ("worse than usual", "better than usual")}
    names = {"Waiting": "waiting list", UNDER_18: "share under 18 weeks", OVER_52: "share at 52 weeks or more"}
    groups = {}
    for measure, name in names.items():
        if pd.notna(row[measure]):
            above, below = words[measure]
            word = {"Above usual range": above, "Below usual range": below}.get(row[measure], "within the usual range")
            groups.setdefault(word, []).append("the " + name)
    if not groups:
        return "There isn't enough history yet to say what is usual for this trust."
    parts = [f"{join(names)} {'are' if len(names) > 1 else 'is'} {word}" for word, names in groups.items()]
    text = ", and ".join(filter(None, [", ".join(parts[:-1]), parts[-1]]))
    return text[0].upper() + text[1:] + "."


def summary_text(row, month):
    """The opening sentences on the whole trust."""
    last_year = month_name(month - 100)
    text = f"The waiting list had {row['waiting']:,.0f} waits at the end of {month_name(month)}"
    under_18 = f"Of these, {row['under_18']:.1f}% were under 18 weeks"
    over_52 = f"The number at 52 weeks or more was {row['over_52_weeks']:,.0f}"
    if pd.isna(row["waiting_before"]):
        text += f". There are no figures for {last_year} to compare with."
        return [text, under_18 + ".", over_52 + ".", range_text(row)]

    change = count_change(row["waiting"], row["waiting_before"])
    if change != "no change":
        change += f" ({abs(row['waiting'] / row['waiting_before'] - 1):.1%})"
    share = point_change(row["under_18"], row["under_18_before"]).replace("points", "percentage points")
    return [f"{text}, {change} on {last_year}.",
            f"{under_18}, {share} on the year.",
            f"{over_52}, {count_change(row['over_52_weeks'], row['over_52_weeks_before'])} on the year.",
            range_text(row)]


def jump_text(total, month):
    """Warn when the list changed so much in one step that last year may not be comparable."""
    waiting = total.set_index("month_key")["waiting"].sort_index().loc[month - 100:]
    change = waiting.pct_change()
    jumps = change[change.abs() > MAX_JUMP]
    if jumps.empty:
        return None
    key = jumps.index[-1]
    before = waiting.index[waiting.index.get_loc(key) - 1]
    return (f"The list went {'up' if jumps[key] > 0 else 'down'} by {abs(jumps[key]):.0%} between {month_name(before)} "
            f"and {month_name(key)}. After a change that big, the two years may not cover the same services, "
            "so take care with the comparisons on this page.")


def forecast_text(forecast, trust, month):
    """Only used when the forecast starts from the month of the summary."""
    if forecast is None:
        return None
    rows = forecast[(forecast["provider_code"] == trust) & (forecast["measure"] == "waiting")].sort_values("month_end")
    start = pd.to_datetime(str(month), format="%Y%m") + pd.offsets.MonthEnd(2)
    if rows.empty or pd.Timestamp(rows["month_end"].iloc[0]) != start:
        return None
    last = rows.iloc[-1]
    return (f"By {pd.Timestamp(last['month_end']):%B %Y} the list is likely to be between "
            f"{round(last['low'], -2):,.0f} and {round(last['high'], -2):,.0f} waits, going by past changes.")


def chart_data(total, month):
    """24 calendar months. A month with no figures stays empty, so the line breaks there."""
    months = pd.date_range(end=pd.to_datetime(str(month), format="%Y%m"), periods=24, freq="MS")
    dates = pd.to_datetime(total["month_key"].astype(str), format="%Y%m")
    return total.set_index(dates)["waiting"].reindex(months)


def draw_chart(waiting):
    installed = {f.name for f in font_manager.fontManager.ttflist}
    plt.rcParams["font.family"] = next(f for f in ("Calibri", "Carlito", "DejaVu Sans") if f in installed)
    fig, ax = plt.subplots(figsize=(6.7, 2.1), dpi=200)
    x = range(len(waiting))
    ax.plot(x, waiting.to_numpy(dtype=float), color=BLUE, linewidth=2, marker="o", markersize=3.5)
    ax.annotate(f"{waiting.iloc[-1]:,.0f}", (x[-1], waiting.iloc[-1]), xytext=(7, 0),
                textcoords="offset points", va="center", fontsize=9, color="#333333")
    ticks = list(x)[2::3]
    ax.set_xticks(ticks, [waiting.index[i].strftime("%b %Y") for i in ticks])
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
    texts = [f"{row['waiting']:,.0f}", f"{row['under_18']:.1f}%",
             f"{row['over_52_weeks']:,.0f} ({row['over_52']:.1f}%)"]
    if pd.isna(row["waiting_before"]):
        changes = ["no figure last year"] * 3
    else:
        changes = [count_change(row["waiting"], row["waiting_before"]),
                   point_change(row["under_18"], row["under_18_before"]),
                   count_change(row["over_52_weeks"], row["over_52_weeks_before"])]
    return [f"{text}, {change}" for text, change in zip(texts, changes)]


def add_table(doc, rows, under_18_flag, over_52_flag):
    """Bold marks the figures that put the specialty in the table."""
    table = doc.add_table(rows=1, cols=4, style="Light List Accent 1")
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    lines = [(["Specialty", "Waiting list", "Under 18 weeks", "52 weeks or more"], [True] * 4)]
    for code, row in rows.iterrows():
        flags = [False, False, row[UNDER_18] == under_18_flag, row[OVER_52] == over_52_flag]
        lines.append(([GROUP_NAMES.get(code, row["specialty_name"])] + cell_texts(row), flags))
        table.add_row()
    for cells, (texts, flags) in zip(table.rows, lines):
        for cell, text, bold, width in zip(cells.cells, texts, flags, (4.8, 3.8, 4.4, 4.4)):
            cell.width = Cm(width)
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(2)
            run = paragraph.add_run(text)
            run.bold = bold
            run.font.size = Pt(9.5)


def worse_text(count):
    if count == 0:
        return f"No specialty with {MIN_SPECIALTY} or more waits is worse than its usual range this month."
    text = f"{count} {'specialty' if count == 1 else 'specialties'} with {MIN_SPECIALTY} or more waits"
    text += " is worse than its usual range" if count == 1 else " are worse than their usual range"
    if count > MAX_WORSE:
        text += f". These {MAX_WORSE} have the most waits of 52 weeks or more"
    return text + ". The figures in bold are the reason, and changes are on last year."


def build_document(figures, ranges, month, forecast=None):
    """The whole page for one trust."""
    table = compare(figures, ranges, month)
    total = figures[figures["specialty_code"] == "C_999"]
    whole = table.loc["C_999"]
    worse, better = choose_specialties(table)

    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Cm(21), Cm(29.7)
    page.left_margin = page.right_margin = Cm(1.8)
    page.top_margin = page.bottom_margin = Cm(1.5)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    doc.styles["Normal"].paragraph_format.space_after = Pt(6)
    for level, size in ((1, 17), (2, 13)):
        style = doc.styles[f"Heading {level}"]
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(BLUE[1:])
        style.paragraph_format.space_before = Pt(10 if level == 2 else 0)
        style.paragraph_format.space_after = Pt(4)

    trust_name = tidy_name(whole["provider_name"])
    doc.add_heading(trust_name, 1)
    doc.add_heading(f"Waiting list summary, {month_name(month)}", 2).paragraph_format.space_before = Pt(0)
    doc.add_paragraph(" ".join(summary_text(whole, month)))
    for text in (jump_text(total, month), forecast_text(forecast, whole["provider_code"], month)):
        if text:
            doc.add_paragraph(text)

    waiting = chart_data(total, month)
    doc.add_heading(f"Waiting list, {waiting.index[0]:%B %Y} to {waiting.index[-1]:%B %Y}", 2)
    picture = doc.add_picture(draw_chart(waiting), width=Cm(17))
    picture._inline.docPr.set("descr", f"Line chart of the waiting list, ending at {waiting.iloc[-1]:,.0f}")
    missing = [f"{m:%B %Y}" for m in waiting.index[waiting.isna()]]
    note = f"There are no figures for {join(missing)}, so the line has a gap. " if missing else ""
    small(doc, note + "The scale doesn't start at zero.")

    doc.add_heading("Specialties to look at", 2)
    doc.add_paragraph(worse_text(len(worse)))
    if len(worse):
        add_table(doc, worse.head(MAX_WORSE), "Below usual range", "Above usual range")
    doc.add_heading("Specialties getting better", 2)
    if len(better):
        doc.add_paragraph("The figures in bold are better than their usual range.")
        add_table(doc, better, "Above usual range", "Below usual range")
    else:
        doc.add_paragraph(f"No specialty with {MIN_SPECIALTY} or more waits is clearly better this month.")

    end = small(doc, "These figures count waits, not people waiting, because one person can have more than one wait. "
                     "The usual range comes from 12 earlier published months and leaves out the latest six. "
                     "Source: NHS England referral to treatment data.")
    end.paragraph_format.space_before = Pt(10)

    about = doc.core_properties
    about.author = about.last_modified_by = AUTHOR
    about.title = f"{trust_name}, {month_name(month)}"
    about.comments = ""
    about.created = about.modified = datetime.now()
    return doc


def small(doc, text):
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
        doc = build_document(figures[figures["provider_code"] == trust],
                             ranges[ranges["provider_code"] == trust], month, forecast)
        doc.save(args.output / f"{trust}-{month // 100}-{month % 100:02d}.docx")
    print(f"{len(trusts)} {'summary' if len(trusts) == 1 else 'summaries'} saved in {args.output}")


if __name__ == "__main__":
    main()
