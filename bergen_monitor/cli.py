"""Kommandolinjegrensesnitt (CLI) for Bergen Boligmonitor."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .analytics import build_dashboard_payload
from .config import PROJECT_ROOT, MonitorConfig
from .db import Database
from .exporter import export_csv, export_json, export_standalone_html
from .pipeline import run_collection


def _fmt_num(val: float | int | None, suffix: str = "") -> str:
    if val is None:
        return "–"
    formatted = f"{round(val):,}".replace(",", " ") if float(val).is_integer() else f"{val:,.1f}".replace(",", " ")
    return f"{formatted}{suffix}"


def cmd_collect(args: argparse.Namespace) -> int:
    cfg = MonitorConfig.load(Path(args.config) if args.config else None)
    print("Starter datainnsamling for Bergen Boligmonitor ...")
    result = run_collection(
        cfg,
        include_finn=not args.skip_finn,
        include_hybel=not args.skip_hybel,
        include_ssb=not args.skip_ssb,
        include_news=not args.skip_news,
        notify=args.notify,
    )
    print(f"Status:            {result['status']}")
    print(f"Finn.no hentet:    {result['finn_count']}")
    print(f"Hybel.no hentet:   {result['hybel_count']}")
    print(f"Nye annonser:      {result['new_listings']}")
    print(f"Fjernede annonser: {result['removed_listings']}")
    print(f"Prisendringer:     {result['price_changes']}")
    print(f"SSB-observasjoner: {result['ssb_rows']}")
    print(f"Nyhetssaker:       {result['news_count']}")
    if result["notes"]:
        print("Merknader:")
        for note in result["notes"]:
            print(f"  - {note}")
    if result["notifications"]:
        print(f"Varsling:          {result['notifications']}")

    if args.export_dir:
        out_dir = Path(args.export_dir)
        db = Database(cfg.db_path)
        csv_p = export_csv(db, out_dir / "bergen_leiemarked.csv")
        json_p = export_json(db, out_dir / "bergen_boligmonitor.json")
        html_p = export_standalone_html(db, out_dir / "dashboard.html")
        print(f"Eksportert til:    {csv_p}, {json_p}, {html_p}")

    return 0 if result["status"] in ("ok", "partial") else 1


def cmd_summary(args: argparse.Namespace) -> int:
    cfg = MonitorConfig.load(Path(args.config) if args.config else None)
    db = Database(cfg.db_path)
    data = build_dashboard_payload(db)
    m = data["market"]
    ssb = data["ssb"]["latest_kpis"]

    print("=== BERGEN BOLIGMONITOR — STATUS ===")
    print(f"Aktive annonser:           {_fmt_num(m['active_listings'])} (Finn: {m['by_source']['finn']['count']}, Hybel: {m['by_source']['hybel']['count']})")
    print(f"Median leie (hele bolig):  {_fmt_num(m['median_price_whole'], ' kr/mnd')}")
    print(f"Snitt leie (hele bolig):   {_fmt_num(m['avg_price_whole'], ' kr/mnd')}")
    print(f"Median kvadratmeterpris:   {_fmt_num(m['median_price_per_sqm'], ' kr/m²')}")
    print(f"Nye siste 24 timer:        {_fmt_num(m['new_last_24h'])}")
    print("")
    print("=== KOMMUNALE BOLIGTJENESTER & BOLIGKØ (SSB KOSTRA) ===")
    for label, key, unit in [
        ("Nye på venteliste (boligkø)", "venteliste_nye", " husstander"),
        ("Søknader om kommunal bolig", "soknader_totalt", " søknader"),
        ("Avslagsprosent", "avslagsprosent", " %"),
        ("Tildelte kommunale boliger", "tildelinger", " husstander"),
        ("Kommunalt disponerte boliger", "kommunale_boliger_totalt", " boliger"),
        ("Midlertidige botilbud", "midlertidig_botilbud", " husstander"),
        ("Statlig bostøtte (Husbanken)", "bostotte_husstander", " husstander"),
        ("SSB 2-roms snittleie Bergen", "ssb_leie_2roms", " kr/mnd"),
    ]:
        item = ssb.get(key)
        if item:
            print(f"{label + ':':32s} {_fmt_num(item['value'], unit)} ({item['year']})")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    cfg = MonitorConfig.load(Path(args.config) if args.config else None)
    db = Database(cfg.db_path)
    out_dir = Path(args.output_dir)
    csv_p = export_csv(db, out_dir / "bergen_leiemarked.csv")
    json_p = export_json(db, out_dir / "bergen_boligmonitor.json")
    html_p = export_standalone_html(db, out_dir / "dashboard.html")
    print(f"CSV:  {csv_p}")
    print(f"JSON: {json_p}")
    print(f"HTML: {html_p}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        print("Feil: uvicorn og fastapi må være installert for web-dashboardet. Kjør: pip install -r requirements.txt", file=sys.stderr)
        return 1

    from .web.app import create_app

    cfg = MonitorConfig.load(Path(args.config) if args.config else None)
    app = create_app(cfg)
    print(f"Starter Bergen Boligmonitor på http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def cmd_weekly_digest(args: argparse.Namespace) -> int:
    from .digest import generate_weekly_digest, send_weekly_digest

    cfg = MonitorConfig.load(Path(args.config) if args.config else None)
    db = Database(cfg.db_path)
    digest = generate_weekly_digest(db)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(digest["markdown"], encoding="utf-8")
        print(f"Skrev ukerapport til: {out}")
    else:
        print(digest["markdown"])

    if args.notify:
        res = send_weekly_digest(cfg, digest)
        print(f"Varsling: {res}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bergen-boligmonitor",
        description="Overvåker Bergens leiemarked (Finn.no/Hybel.no) og offentlige SSB-tall for boligkø og kommunale boligtjenester.",
    )
    parser.add_argument("--config", help="Sti til valgfri config.json", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    p_col = sub.add_parser("collect", help="Hent dagens annonser og SSB-statistikk til databasen")
    p_col.add_argument("--skip-finn", action="store_true", help="Hopp over Finn.no")
    p_col.add_argument("--skip-hybel", action="store_true", help="Hopp over Hybel.no")
    p_col.add_argument("--skip-ssb", action="store_true", help="Hopp over SSB API")
    p_col.add_argument("--skip-news", action="store_true", help="Hopp over nyhetsfeed (RSS)")
    p_col.add_argument("--notify", action="store_true", help="Send varsel på konfigurerte kanaler ved nye treff")
    p_col.add_argument("--export-dir", help="Eksporter samtidig CSV, JSON og frittstående HTML til denne mappen", default=None)
    p_col.set_defaults(func=cmd_collect)

    p_sum = sub.add_parser("summary", help="Skriv ut nøkkeltall i terminalen")
    p_sum.set_defaults(func=cmd_summary)

    p_exp = sub.add_parser("export", help="Eksporter CSV, JSON og frittstående HTML-rapport")
    p_exp.add_argument("--output-dir", default=str(PROJECT_ROOT / "reports"), help="Mappe for eksportfiler")
    p_exp.set_defaults(func=cmd_export)

    p_dig = sub.add_parser("weekly-digest", help="Generer (og send) ukentlig oppsummering i Markdown")
    p_dig.add_argument("--output", default=None, help="Skriv Markdown-rapport til fil (f.eks. reports/ukerapport.md)")
    p_dig.add_argument("--notify", action="store_true", help="Send ukerapporten til Discord/Telegram/e-post")
    p_dig.set_defaults(func=cmd_weekly_digest)

    p_srv = sub.add_parser("serve", help="Start interaktivt web-dashboard (FastAPI)")
    p_srv.add_argument("--host", default="127.0.0.1", help="Vertsadresse (standard: 127.0.0.1)")
    p_srv.add_argument("--port", type=int, default=8000, help="Portnummer (standard: 8000)")
    p_srv.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
