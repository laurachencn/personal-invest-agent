from __future__ import annotations

import argparse
import json
import pandas as pd
import os
import subprocess
import sys
from pathlib import Path

from .config import data_home, repo_root
from .data.funds import fetch_funds, load_funds
from .data.lookthrough import fetch_lookthrough
from .data.wealth import load_wealth
from .data import bocwm, cib_onsale, spdb, xingyin
from .core.portfolio import load_holdings
from .core.ranking import build_ranking
from .core.advisor import advise_with_enrichment, default_rules
from .core.resolver import is_confident, parse_intake, resolve_from_text, resolve_product
from .ocr import OCRUnavailable, ocr_image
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
    advice_pool = getattr(args, "advice_pool", None)
    xingyin_p = getattr(args, "xingyin_shelf", None)
    spdb_p = getattr(args, "spdb_shelf", None)
    cib_p = getattr(args, "cib_shelf", None)
    bocwm_p = getattr(args, "bocwm_shelf", None)
    if not advice_pool:
        if args.mode == "live" and (ddir / "wealth_xingyin.csv").exists():
            advice_pool = ddir / "wealth_xingyin.csv"
        else:
            advice_pool = wealth_p
    if args.mode == "live":
        if not xingyin_p and (ddir / "wealth_xingyin.csv").exists():
            xingyin_p = ddir / "wealth_xingyin.csv"
        if not spdb_p and (ddir / "wealth_spdb.csv").exists():
            spdb_p = ddir / "wealth_spdb.csv"
        if not cib_p and (ddir / "wealth_cib_onsale.csv").exists():
            cib_p = ddir / "wealth_cib_onsale.csv"
        if not bocwm_p and (ddir / "wealth_bocwm.csv").exists():
            bocwm_p = ddir / "wealth_bocwm.csv"
    snap = build_snapshot(
        holdings_path=holdings_p,
        wealth_path=wealth_p,
        rules_path=rules_p,
        funds_path=funds_p,
        lookthrough=look,
        mode=args.mode,
        data_dir=ddir,
        advice_pool_path=advice_pool,
        shelf_xingyin_path=xingyin_p,
        shelf_spdb_path=spdb_p,
        shelf_cib_path=cib_p,
        shelf_bocwm_path=bocwm_p,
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
    advice_pool = getattr(args, "advice_pool", None) or FIX / "wealth_products.sample.csv"
    snap = build_snapshot(
        holdings_path=FIX / "holdings.sample.csv",
        wealth_path=FIX / "wealth_products.sample.csv",
        rules_path=FIX / "rules.sample.yaml",
        funds_path=FIX / "funds.sample.csv",
        lookthrough=look,
        mode="fixture",
        data_dir=ddir,
        advice_pool_path=advice_pool,
        shelf_spdb_path=getattr(args, "spdb_shelf", None),
        shelf_cib_path=getattr(args, "cib_shelf", None),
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


def cmd_refresh_wealth(args) -> int:
    source = args.source
    if source in ("xingyin", "all"):
        df, meta = xingyin.fetch_xingyin_wealth(
            args.data_dir,
            risk_levels=tuple(args.risk or ("R2", "R3")),
            enrich_per_bucket=args.enrich,
            progress=print,
        )
        print(f"已保存 {meta['rows']} 只银行理财 -> {data_home(args.data_dir) / 'wealth_xingyin.csv'}")
        print(f"按档位: {meta['by_risk']} | 已补全详情: {meta['enriched_rows']} | as_of={meta['as_of']}")
    if source in ("spdb", "all"):
        df, meta = spdb.fetch_spdb_shelf(args.data_dir, progress=print)
        print(f"已保存 {meta['rows']} 条浦发代销货架 -> {data_home(args.data_dir) / 'wealth_spdb.csv'}")
        print(f"按档位: {meta['by_risk']} | 状态: {meta['by_status']} | 发行机构数: {len(meta['by_manager'])}")
    if source in ("bocwm", "all"):
        df, meta = bocwm.fetch_bocwm_shelf(args.data_dir, progress=print)
        print(f"已保存 {meta['rows']} 条中银理财个人产品货架 -> {data_home(args.data_dir) / 'wealth_bocwm.csv'}")
        print(f"按档位: {meta['by_risk']} | 期限可解析: {meta['with_term']} | 类型可识别: {meta['with_type']}")
    if source in ("cib_onsale", "all"):
        df, meta = cib_onsale.fetch_cib_onsale(args.data_dir, progress=print)
        home = data_home(args.data_dir)
        refs = []
        for fn in ("wealth_xingyin.csv", "wealth_spdb.csv", "wealth_bocwm.csv"):
            rp = home / fn
            if rp.exists():
                try:
                    refs.append(pd.read_csv(rp, encoding="utf-8-sig", dtype=str))
                except Exception:  # noqa: BLE001
                    pass
        print(f"已保存 {meta['rows']} 条兴业代销在售货架 -> {home / 'wealth_cib_onsale.csv'}（CSV 保持页面原样，发行机构在排名时推断）")
        print(f"按档位: {meta['by_risk']}")
        if refs:
            _, st = cib_onsale.backfill_managers(df, *refs)
            print(
                f"发行机构可推断: {st['filled']}/{st['total']} ({st['coverage']:.1%}) | "
                f"精确 {st['exact']} / 前缀 {st['prefix']} | 前几: {list(st['by_manager'].items())[:6]}"
            )
    print("说明：公开页面低频读取，仅个人研究；收益口径因渠道而异；不构成投资建议。")
    return 0


def cmd_rank_wealth(args) -> int:
    ddir = data_home(args.data_dir)
    xp = Path(args.xingyin) if args.xingyin else ddir / "wealth_xingyin.csv"
    sp = Path(args.spdb) if args.spdb else ddir / "wealth_spdb.csv"
    cb = Path(args.cib) if args.cib else ddir / "wealth_cib_onsale.csv"
    bw = Path(args.bocwm) if getattr(args, "bocwm", None) else ddir / "wealth_bocwm.csv"
    if not sp.exists() and not cb.exists() and not xp.exists() and not bw.exists():
        print("没有可用的货架数据：先运行 invest-agent refresh-wealth --source all", file=sys.stderr)
        return 2
    xdf = pd.read_csv(xp, dtype={"product_code": str}, encoding="utf-8-sig") if xp.exists() else None
    spdf = pd.read_csv(sp, dtype={"product_code": str}, encoding="utf-8-sig") if sp.exists() else None
    cbdf = pd.read_csv(cb, dtype={"product_code": str}, encoding="utf-8-sig") if cb.exists() else None
    bwdf = pd.read_csv(bw, dtype={"product_code": str}, encoding="utf-8-sig") if bw.exists() else None
    ranking = build_ranking(spdf, cbdf, xdf, bwdf)
    out = Path(args.out) if args.out else ddir / "wealth_ranking.json"
    out.write_text(json.dumps(ranking, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"排名结果 -> {out}")
    print(f"渠道覆盖: {json.dumps(ranking['channels'], ensure_ascii=False)}")
    print("发行机构层级（在售数）: " + " | ".join(f"{i['manager']}[{i['tier_key']}]{i['in_sale']}" for i in ranking["issuers"][:12]))
    top = args.top
    for sec in ranking["sections"]:
        print(f"\n== {sec['risk_level']} · {sec['tenor']}")
        for it in sec["items"]:
            line = f"  {it['product_name']} ({it['product_code']}) | {it['manager']} | {it['channel']} | 安全系数 {it['safety']}"
            if it.get("rate_value") is not None:
                line += f" | 参考收益 {it['rate_value']}%（{it['rate_basis']}）"
            if it.get("ret_12m") is not None:
                line += f" | 近1年 {it['ret_12m']:.2f}%"
            print(line)
            top -= 1
            if top <= 0:
                break
        if top <= 0:
            break
    print(f"\n声明: {ranking['disclaimer']}")
    return 0


def _load_advice_products(args):
    if args.wealth:
        return load_wealth(args.wealth), Path(args.wealth)
    xp = data_home(args.data_dir) / "wealth_xingyin.csv"
    if xp.exists():
        return load_wealth(xp), xp
    sample = FIX / "wealth_products.sample.csv"
    return load_wealth(sample), sample


def _print_advice(res: dict) -> None:
    p = res["product"]
    ps = res["peer_stats"]
    print(f"\n产品: {p['product_name']} ({p['product_code']}) | {p['risk_level']} | {p['product_type']} | 期限 {p.get('term') or '--'} | 持有 {res['held_days']} 天")
    print(f"动作建议: {res['action_label']}  [{res['action']}]  (as_of {res['as_of']})")
    for r in res["reasons"]:
        print(f"  - {r}")
    if ps.get("percentile") is not None:
        print(f"同类同期限对比: 样本 {ps['peer_count']} 只 | {ps['percentile_metric']} 分位 {ps['percentile']}% | 中位数 {ps['peer_median']}%")
    elif ps.get("percentile_metric"):
        print(f"同类同期限对比: 样本 {ps['peer_count']} 只 | 分位数据不足")
    cur = " ".join(f"{k.upper().replace('RET_', '')}={'--' if p.get(k) is None else format(p[k], '.2f') + '%'}" for k in ("ret_1m", "ret_3m", "ret_6m", "ret_12m"))
    print(f"当前产品区间收益: {cur}")
    alts = res.get("alternatives") or []
    if alts:
        print(f"同组优选替代（{ps['switch_metric']} 高于当前 >= 阈值，开放申购/募集期；仅供研究，非买入指令）:")
        for i, a in enumerate(alts, 1):
            rets = " ".join(f"{k.upper().replace('RET_', '')}={'--' if a.get(k) is None else format(a[k], '.2f') + '%'}" for k in ("ret_1m", "ret_3m", "ret_6m", "ret_12m"))
            fees = []
            for fk, fl in (("management_fee", "管理"), ("sales_fee", "销售"), ("redemption_fee", "赎回")):
                if a.get(fk) is not None:
                    fees.append(f"{fl}{a[fk]}%")
            print(f"  {i}. {a['short_name'] or a['product_name']} ({a['product_code']}) | {a['risk_level']} | {a['tenor_group']} | {rets} | {a['purchase_status']} | {' '.join(fees)}")
            print(f"     {a['product_name']} | 来源: {a['source']} | {a['source_url']}")
    for n in res.get("notes", []):
        print(f"  提示: {n}")
    print(f"声明: {res['disclaimer']}\n")


def cmd_advise(args) -> int:
    ddir = data_home(args.data_dir)
    try:
        products, src_path = _load_advice_products(args)
    except Exception as exc:  # noqa: BLE001
        print(f"加载产品池失败: {exc}", file=sys.stderr)
        return 2

    text = args.text or ""
    intake = {"held_days": None, "amount_cny": None, "code_hint": None}
    if args.image:
        try:
            text = ocr_image(args.image)
        except (OCRUnavailable, FileNotFoundError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print("OCR 识别文本:\n" + "\n".join("  " + ln for ln in text.splitlines()))
        intake = parse_intake(text)

    hits: list[dict] = []
    if args.code:
        hits = resolve_product(args.code, products, top_k=5)
    else:
        query_text = args.name or text
        if not query_text:
            print("请提供 --image / --text / --name / --code 之一", file=sys.stderr)
            return 2
        hits = resolve_from_text(query_text, products, top_k=5)

    if not hits:
        print(f"未在 {src_path} 中找到匹配产品；可先用 refresh-wealth 拉取，或换用 --code 指定代码。", file=sys.stderr)
        return 2
    if not args.code and not is_confident(hits):
        print("匹配不够确定，请确认以下候选后用 --code 指定:", file=sys.stderr)
        for h in hits[:5]:
            print(f"  - {h['score']:.2f} {h['product_code']} {h['product_name']} [{h['risk_level']}]", file=sys.stderr)
        return 2
    best = hits[0]
    row = dict(best["row"])
    print(f"匹配产品: {row['product_name']} ({row['product_code']}) score={best['score']:.2f} ({best['match']})")

    held_days = args.held_days if args.held_days is not None else intake.get("held_days")
    if held_days is None:
        print("请提供持有天数 --held-days（或截图里包含“已持有 N 天”）。", file=sys.stderr)
        return 2
    amount = args.amount if args.amount is not None else intake.get("amount_cny")

    enrich_fn = None
    if not args.no_fetch:
        cache = xingyin.load_price_cache(ddir)
        xingyin_codes = set(products.loc[products["source_url"].astype(str).str.startswith(xingyin.BASE), "product_code"].astype(str)) if "source_url" in products.columns else set()

        def enrich_fn(codes):
            codes = [c for c in codes if str(c) in xingyin_codes]
            if not codes:
                return {}
            out = xingyin.enrich_codes(codes, cache)
            xingyin.save_price_cache(cache, ddir)
            return out

    res = advise_with_enrichment(row, int(held_days), products, default_rules(), enrich_fn=enrich_fn)
    if amount is not None:
        res["amount_cny"] = amount
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
    else:
        _print_advice(res)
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


def _chat_engine(model=None, data_dir=None):
    """Build the chat engine (ms-agent backend + snapshot provider on one data home)."""
    from .chat.engine import ChatEngine, read_snapshot_safe
    from .chat.msagent import MsAgentBackend

    home = data_home(data_dir)
    return ChatEngine(
        MsAgentBackend(model=model, data_dir=home),
        snapshot_provider=lambda: read_snapshot_safe(home / "snapshot.json"),
    )


def cmd_chat(args) -> int:
    """One-shot terminal chat turn (streams deltas; tool calls on stderr)."""
    import asyncio

    from .chat.engine import sanitize_session_id, validate_message

    engine = _chat_engine(args.model, args.data_dir)
    sid = sanitize_session_id(None)
    try:
        msg = validate_message(args.query, max_chars=engine.max_message_chars)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    failed = False

    async def run() -> None:
        nonlocal failed
        async for ev in engine.turn(msg, sid):
            t = ev.get("type")
            if t == "tool" and ev.get("phase") == "start":
                print(f"[工具] {ev.get('label')} ({ev.get('name')})", file=sys.stderr, flush=True)
            elif t == "delta":
                print(ev.get("text") or "", end="", flush=True)
            elif t == "error":
                failed = True
                print(f"\n[错误:{ev.get('code')}] {ev.get('message')}", file=sys.stderr)

    asyncio.run(run())
    print()
    return 1 if failed else 0


def cmd_chat_server(args) -> int:
    """Local HTTP + SSE chat service for the web page and the mini program."""
    from .chat.server import run_server

    run_server(args.host, args.port, model=args.model, data_dir=args.data_dir)
    return 0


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
    b.add_argument("--advice-pool", default=None, help="产品池 CSV（默认：live 用 local/wealth_xingyin.csv；fixture 用 fixtures 产品样例）")
    b.add_argument("--xingyin-shelf", default=None, help="兴银官网货架 CSV（默认 live 读 local/wealth_xingyin.csv）")
    b.add_argument("--spdb-shelf", default=None, help="浦发代销货架 CSV（默认 live 读 local/wealth_spdb.csv）")
    b.add_argument("--cib-shelf", default=None, help="兴业代销在售货架 CSV（默认 live 读 local/wealth_cib_onsale.csv）")
    b.add_argument("--bocwm-shelf", default=None, help="中银理财官网货架 CSV（默认 live 读 local/wealth_bocwm.csv）")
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

    rw = sub.add_parser("refresh-wealth", help="pull public bank wealth shelves: xingyin / spdb (浦发代销) / cib_onsale (兴业代销) / bocwm (中银理财) / all")
    rw.add_argument("--source", default="xingyin", choices=["xingyin", "spdb", "cib_onsale", "bocwm", "all"])
    rw.add_argument("--data-dir", default=None)
    rw.add_argument("--risk", nargs="+", default=None, help="risk levels, default R2 R3")
    rw.add_argument("--enrich", type=int, default=12, help="per bucket: enrich top N with 1/3/6/12m returns + fees")
    rw.set_defaults(func=cmd_refresh_wealth)

    ad = sub.add_parser("advise", help="hold / watch / switch-candidate advice for one wealth product (rule-based, deterministic)")
    ad.add_argument("--code", default=None, help="product code / registration code")
    ad.add_argument("--name", default=None, help="product name (fuzzy matched)")
    ad.add_argument("--text", default=None, help="free text, e.g. pasted screenshot text")
    ad.add_argument("--image", default=None, help="screenshot path; OCR via macOS Vision locally")
    ad.add_argument("--held-days", type=int, default=None)
    ad.add_argument("--amount", type=float, default=None)
    ad.add_argument("--wealth", default=None, help="product CSV; default local/wealth_xingyin.csv or synthetic fixture")
    ad.add_argument("--data-dir", default=None)
    ad.add_argument("--no-fetch", action="store_true", help="offline: do not call Xingyin public API for extra returns")
    ad.add_argument("--json", action="store_true")
    ad.set_defaults(func=cmd_advise)

    rk = sub.add_parser("rank-wealth", help="safe-score ranking + cross-channel recommendations from local shelves")
    rk.add_argument("--data-dir", default=None)
    rk.add_argument("--xingyin", default=None)
    rk.add_argument("--spdb", default=None)
    rk.add_argument("--cib", default=None)
    rk.add_argument("--bocwm", default=None)
    rk.add_argument("--out", default=None)
    rk.add_argument("--top", type=int, default=30, help="max lines printed")
    rk.set_defaults(func=cmd_rank_wealth)

    a = sub.add_parser("ask", help="ask the local ms-agent (Ollama) using MCP tools over local/snapshot.json")
    a.add_argument("query")
    a.set_defaults(func=cmd_ask)

    ch = sub.add_parser("chat", help="one-shot terminal chat turn (streams answer; same agent as chat-server)")
    ch.add_argument("query")
    ch.add_argument("--model", default=None, help="override agent.yaml llm.model")
    ch.add_argument("--data-dir", default=None, help="data home with snapshot.json (default: local/)")
    ch.set_defaults(func=cmd_chat)

    cs = sub.add_parser("chat-server", help="local chat API + SSE for the web page and the WeChat mini program")
    cs.add_argument("--host", default="127.0.0.1", help="bind host; 0.0.0.0 allows phones on the same LAN (no auth; trusted LAN only)")
    cs.add_argument("--port", type=int, default=8787)
    cs.add_argument("--model", default=None, help="override agent.yaml llm.model")
    cs.add_argument("--data-dir", default=None, help="data home with snapshot.json (default: local/)")
    cs.set_defaults(func=cmd_chat_server)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
