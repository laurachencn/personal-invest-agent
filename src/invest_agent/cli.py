from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from .config import data_home, repo_root
from .data.funds import fetch_funds, load_funds
from .data.lookthrough import fetch_lookthrough
from .core.portfolio import load_holdings
from .render import render_mp_data, render_web
from .snapshot import build_snapshot, load_snapshot, write_snapshot

FIX = repo_root() / "fixtures"


def _print_summary(s: dict) -> None:
    m = s["meta"]
    p = s["portfolio"]
    print(f"\n模式: {m['mode']} | 数据日期: {m['as_of']} | 总持仓: ¥{p['total_cny']:,.2f} | 持仓数: {p['holding_count']}")
    print("按渠道: " + " / ".join(f"{x['name']} {x['weight']:.1f}%" for x in p["by_channel"]))
    print("按档位: " + " / ".join(f"{x['name']} {x['weight']:.1f}%" for x in p["by_risk_bucket"]))
    wr = p["weighted_returns"]
    print("加权区间收益(覆盖%): " + " ".join(
        f"{k}={'--' if wr[k]['value'] is None else format(wr[k]['value'], '.2f') + '%'}({wr[k]['coverage_pct']:.0f}%)"
        for k in ["ret_1m", "ret_3m", "ret_6m", "ret_12m"]
    ))
    if p["targets"]:
        print("目标对比: " + " | ".join(
            f"{t['risk_bucket']} 目标{t['target']:.0f}% 当前{t['current']:.1f}% {t['status']}({t['gap']:+.1f}pp)"
            for t in p["targets"]
        ))
    for gc in s.get("gap_candidates", []):
        print(f"缺口候选 {gc['risk_bucket']}（缺口 {gc['gap']:+.1f}pp，规则筛选，非投资建议）:")
        if not gc.get("items"):
            print(f"  - {gc.get('note', '该档位暂无候选')}")
        for it in gc["items"]:
            print(f"  - [{it['kind']}] {it['product_name']} | {it.get('category', '')} | 1M {it['ret_1m']}% 3M {it['ret_3m']}% 6M {it['ret_6m']}% 12M {it['ret_12m']}% | {it.get('where', '')}")
    lk = s.get("lookthrough", {})
    if lk.get("top_companies"):
        print("穿透 Top 公司（估算）: " + " / ".join(
            f"{c['stock_name']} {c['contribution_pct']:.2f}%" for c in lk["top_companies"][:6]
        ))
        print(f"  报告期: {', '.join(lk.get('report_periods', [])) or 'n/a'} | 跳过: {len(lk.get('skipped', []))} 只基金")
    for n in p.get("notes", []):
        print(f"提示: {n}")
    print(f"声明: {m['disclaimer']}\n")


def cmd_refresh(args) -> int:
    out_dir = data_home(args.data_dir)
    df, meta = fetch_funds(out_dir, risk_path=args.risk_config)
    print(f"已保存 {meta['rows']} 只基金 -> {out_dir / 'funds.csv'} (as_of={meta['as_of']}, source={meta['source']})")
    print("按档位计数:\n" + df["risk_bucket"].value_counts().to_string())
    return 0


def _resolve_fixture_paths(args):
    holdings = Path(args.holdings) if args.holdings else FIX / "holdings.sample.csv"
    wealth = Path(args.wealth) if args.wealth else FIX / "wealth_products.sample.csv"
    rules = Path(args.rules) if args.rules else FIX / "rules.sample.yaml"
    if args.funds:
        funds = Path(args.funds)
    elif args.mode == "live":
        funds = data_home(args.data_dir) / "funds.csv"
    else:
        funds = FIX / "funds.sample.csv"
    return holdings, wealth, rules, funds


def cmd_build(args) -> int:
    ddir = data_home(args.data_dir)
    holdings_p, wealth_p, rules_p, funds_p = _resolve_fixture_paths(args)
    look = None
    if getattr(args, "lookthrough", None):
        look = json.loads(Path(args.lookthrough).read_text(encoding="utf-8"))
    elif getattr(args, "live_lookthrough", False):
        look = fetch_lookthrough(load_holdings(holdings_p), load_funds(funds_p), ddir)
    snap = build_snapshot(
        holdings_path=holdings_p,
        wealth_path=wealth_p,
        rules_path=rules_p,
        funds_path=funds_p,
        lookthrough=look,
        mode=args.mode,
        data_dir=ddir,
    )
    out = Path(args.out) if args.out else ddir / "snapshot.json"
    write_snapshot(snap, out)
    print(f"snapshot -> {out}")
    if getattr(args, "web_out", None):
        print(f"web -> {render_web(snap, args.template, args.web_out)}")
    if getattr(args, "mp_out", None):
        print(f"miniprogram data -> {render_mp_data(snap, args.mp_out)}")
    _print_summary(snap)
    return 0


def cmd_demo(args) -> int:
    ddir = data_home(args.data_dir)
    look = None
    look_fixture = FIX / "lookthrough.sample.json"
    if look_fixture.exists():
        look = json.loads(look_fixture.read_text(encoding="utf-8"))
    snap = build_snapshot(
        holdings_path=FIX / "holdings.sample.csv",
        wealth_path=FIX / "wealth_products.sample.csv",
        rules_path=FIX / "rules.sample.yaml",
        funds_path=FIX / "funds.sample.csv",
        lookthrough=look,
        mode="fixture",
        data_dir=ddir,
    )
    snap_path = write_snapshot(snap, ddir / "demo" / "snapshot.json")
    web_out = render_web(snap, repo_root() / "apps" / "web" / "template.html", repo_root() / "apps" / "web" / "index.html")
    mp_out = render_mp_data(snap, repo_root() / "apps" / "miniprogram" / "data" / "snapshot.js")
    print(f"demo snapshot -> {snap_path}\nweb -> {web_out}\nminiprogram data -> {mp_out}")
    _print_summary(snap)
    return 0


def cmd_render(args) -> int:
    snap = load_snapshot(args.snapshot)
    if args.web_out:
        print(f"web -> {render_web(snap, args.template, args.web_out)}")
    if args.mp_out:
        print(f"miniprogram data -> {render_mp_data(snap, args.mp_out)}")
    return 0


def cmd_xray(args) -> int:
    snap = load_snapshot(args.snapshot)
    _print_summary(snap)
    return 0


def cmd_ask(args) -> int:
    root = repo_root()
    env = dict(os.environ)
    env.setdefault("OPENAI_API_KEY", "ollama")
    exe = Path(sys.executable).parent / "ms-agent"
    if not exe.exists():
        print("ms-agent not found in the current venv. Run: uv pip install -e .", file=sys.stderr)
        return 2
    cmd = [str(exe), "run", "--config", str(root / "agent.yaml"), "--query", args.query]
    print(f"$ {' '.join(cmd)}")
    return subprocess.call(cmd, cwd=str(root), env=env)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="invest-agent", description="Personal local investment research agent (P0 U1). Not investment advice.")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("refresh-funds", help="fetch public fund snapshot via AkShare into local/funds.csv")
    r.add_argument("--data-dir", default=None)
    r.add_argument("--risk-config", default=None)
    r.set_defaults(func=cmd_refresh)

    b = sub.add_parser("build", help="build snapshot.json (and optionally render web/miniprogram demo)")
    b.add_argument("--holdings", default=None)
    b.add_argument("--wealth", default=None)
    b.add_argument("--rules", default=None)
    b.add_argument("--funds", default=None)
    b.add_argument("--data-dir", default=None)
    b.add_argument("--out", default=None)
    b.add_argument("--mode", choices=["fixture", "live"], default="fixture")
    b.add_argument("--live-lookthrough", action="store_true")
    b.add_argument("--lookthrough", default=None, help="path to a JSON lookthrough block")
    b.add_argument("--template", default=str(repo_root() / "apps" / "web" / "template.html"))
    b.add_argument("--web-out", default=None)
    b.add_argument("--mp-out", default=None)
    b.set_defaults(func=cmd_build)

    d = sub.add_parser("demo", help="build synthetic fixture demo and render web + miniprogram data")
    d.add_argument("--data-dir", default=None)
    d.set_defaults(func=cmd_demo)

    rd = sub.add_parser("render", help="render web/miniprogram data from an existing snapshot")
    rd.add_argument("--snapshot", default=str(data_home() / "snapshot.json"))
    rd.add_argument("--template", default=str(repo_root() / "apps" / "web" / "template.html"))
    rd.add_argument("--web-out", default=None)
    rd.add_argument("--mp-out", default=None)
    rd.set_defaults(func=cmd_render)

    x = sub.add_parser("xray", help="print a readable x-ray summary from snapshot.json")
    x.add_argument("--snapshot", default=str(data_home() / "snapshot.json"))
    x.set_defaults(func=cmd_xray)

    a = sub.add_parser("ask", help="ask the local ms-agent (Ollama) using MCP tools over local/snapshot.json")
    a.add_argument("query")
    a.set_defaults(func=cmd_ask)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
