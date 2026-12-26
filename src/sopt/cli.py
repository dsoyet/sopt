import argparse
import hashlib
import json
import math
import os
import platform
import re
import sys
import time
import tomllib
from importlib.metadata import version
from pathlib import Path

from .cases import ACTIONS, ORDERS, record, results

LINES = {
    "telecom": "101.230.119.217",
    "unicom": "58.246.38.41",
    "mobile": "183.195.153.221",
}
READS = (
    "check",
    "results",
    "status",
    "contracts",
    "quote",
    "accounts",
    "positions",
    "orders",
    "trades",
    "securities",
    "locked",
    "locks",
    "exercises",
)
SDK = "v3.7.5_P2_CP_20260625 16:32:48.f96b157d"


def settings(cfg):
    g = cfg["galaxy"]
    host = LINES[g["line"]]
    if (
        set(g) != {"line", "broker", "user", "password", "auth", "appid"}
        or g["broker"] != "1010"
    ):
        raise ValueError("Invalid Galaxy configuration")
    for key, size in (("user", 12), ("password", 40), ("auth", 16), ("appid", 32)):
        v = g[key]
        if (
            not isinstance(v, str)
            or not v.strip()
            or len(v.encode()) > size
            or "\0" in v
        ):
            raise ValueError("Missing or invalid " + key)
    for name in ("trade_interval", "query_interval", "timeout", "max_age"):
        value = cfg["limits"][name]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError("Invalid limit")
    for rule in cfg.get("exercise", {}).values():
        for start, end in rule["windows"]:
            if not start < end or any(
                time.strftime("%H:%M:%S", time.strptime(t, "%H:%M:%S")) != t
                for t in (start, end)
            ):
                raise ValueError("Invalid exercise window")
    return {
        "用户名": g["user"],
        "密码": g["password"],
        "经纪商代码": "1010",
        "交易服务器": host + ":53205",
        "行情服务器": host + ":53213",
        "产品名称": g["appid"],
        "授权编码": g["auth"],
    }


def verify(md, td, gateway):
    if gateway != "3.7.5.2+cp" or any(
        (m.target, m.sdk) != ("CP", SDK) for m in (md, td)
    ):
        raise RuntimeError("CP build required")


def arguments(argv=None):
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("command", choices=READS + ACTIONS)
    p.add_argument("--exchange", choices=("SSE", "SZSE"))
    p.add_argument("--symbol")
    p.add_argument("--volume", type=int)
    p.add_argument("--price", type=float)
    p.add_argument("--id")
    p.add_argument(
        "--submit",
        action="store_true",
        help="Send one specified Galaxy simulation request",
    )
    a = p.parse_args(argv)
    if a.submit != (a.command in ACTIONS):
        p.error("Only a transaction requires --submit")
    if (a.submit or a.command == "quote") and (
        not a.exchange or not re.fullmatch("[0-9]{6,12}", a.symbol or "")
    ):
        p.error("Specify --exchange and --symbol")
    if not a.submit and a.volume is not None:
        p.error("Unexpected --volume")
    if a.submit and (not a.volume or not 1 <= a.volume <= 2147483647):
        p.error("Specify positive --volume")
    if a.command in (*ORDERS, "covered-open", "covered-close"):
        if not a.price or not math.isfinite(a.price) or a.price <= 0:
            p.error("Specify positive --price")
    elif a.price is not None:
        p.error("Unexpected --price")
    if (
        (a.command in ("cancel", "withdraw")) != (a.id is not None)
        or a.id
        and not re.fullmatch(r"-?\d+_-?\d+_\d+", a.id)
    ):
        p.error("Use --id FRONT_SESSION_REF for cancellation")
    return a


def wait(test, timeout):
    end = time.monotonic() + timeout
    while not test():
        if time.monotonic() >= end:
            raise TimeoutError
        time.sleep(0.1)


def show(td, a):
    cmd = a.command
    if cmd == "accounts":
        return [
            {"balance": r.balance, "available": r.available, **r.extra}
            for r in td.fresh(cmd).values()
        ]
    if cmd in td.queries:
        fields = [
            "InstrumentID",
            "UnderlyingInstrID",
            "ExchangeID",
            "Position",
            "TotalFrozen",
            "Volume",
            "FrozenVolume",
            "TodayVolume",
            "LockType",
            "LockStatus",
            "ExecResult",
            "OrderSubmitStatus",
            "RequestID",
        ]
        return [
            dict(id=str(k), **{f: r[f] for f in fields if f in r})
            for k, r in td.fresh(cmd).items()
        ]
    rows = {
        "contracts": td.gateway.contracts,
        "positions": td.snapshots["positions"],
        "orders": td.orders,
        "trades": td.fills,
    }[cmd]
    out = []
    for r in rows.values():
        if (
            a.exchange
            and r.exchange.value != a.exchange
            or a.symbol
            and r.symbol != a.symbol
        ):
            continue
        row = {"symbol": r.vt_symbol}
        for key in [
            "name",
            "option_type",
            "option_expiry",
            "option_strike",
            "option_underlying",
            "size",
            "pricetick",
            "direction",
            "offset",
            "price",
            "volume",
            "traded",
            "frozen",
            "status",
            "orderid",
            "tradeid",
        ]:
            if hasattr(r, key):
                v = getattr(r, key)
                row[key] = getattr(v, "name", str(v))
        if cmd in ("positions", "orders", "trades"):
            row["details"] = r.extra
        out.append(row)
    return out


def run(gw, a, timeout, log, meta):
    from vnpy.trader.constant import Direction, Exchange, Offset, OrderType, Status
    from vnpy.trader.object import OrderRequest, SubscribeRequest

    td = gw.td_api

    def ready():
        if td.failure:
            raise RuntimeError("Query failed")
        return (
            td.trades_ready
            and td.orders_ready
            and td.settled
            and gw.md_api.login_status
            and gw.account == td.userid
        )

    try:
        wait(ready, timeout)
    except (TimeoutError, RuntimeError):
        record(
            log,
            meta,
            "login",
            "failed" if td.failure in ("auth", "login") else "uncertain",
            stage=td.failure or td.pending,
            request=td.reqid,
            td=td.login_status,
            md=gw.md_api.login_status,
        )
        raise
    meta["day"] = td.day
    record(log, meta, "login", "passed", td=True, md=True, settled=True)

    def sync(*tables):
        gw.query_records(*tables)
        wait(
            lambda: (
                ready()
                and not td.refresh
                and not td.pending
                and all(t in td.updated for t in tables)
            ),
            timeout,
        )
        for t in tables:
            td.fresh(t)

    try:
        sync("accounts", "positions")
    except (TimeoutError, RuntimeError):
        record(
            log,
            meta,
            "sync",
            "uncertain",
            stage=td.failure or td.pending,
            request=td.reqid,
        )
        raise
    summary = {
        "contracts": len(gw.contracts),
        "orders": len(td.orders),
        "trades": len(td.fills),
        "positions": len(td.snapshots["positions"]),
        "accounts": len(td.snapshots["accounts"]),
    }
    record(log, meta, "sync", "passed", **summary)
    cmd = a.command
    if cmd == "status":
        return
    if cmd in td.queries:
        sync(cmd)
    if cmd in READS and cmd != "quote":
        with td.lock:
            data = show(td, a)
        print(json.dumps(data, ensure_ascii=False))
        record(log, meta, cmd, "passed", count=len(data), request=td.reqid)
        return
    ex = Exchange(a.exchange)
    c = gw.contracts.get(a.symbol)
    case = cmd
    if cmd not in ("lock", "unlock"):
        if not c or c.exchange != ex or not c.option_type:
            raise ValueError("Invalid option")
        typ = c.option_type.name.lower()
        if cmd in (*ORDERS, "cancel"):
            case = f"{a.exchange}-{typ}-{cmd}"
        elif cmd == "exercise":
            case += "-" + typ
    if cmd == "quote":
        ticks = []
        gw.on_tick = lambda tick: (
            ticks.append(tick) if tick.vt_symbol == c.vt_symbol else None
        )
        gw.subscribe(SubscribeRequest(a.symbol, ex))
        wait(lambda: bool(ticks), timeout)
        tick = ticks[-1]
        record(
            log,
            meta,
            cmd,
            "passed",
            symbol=tick.vt_symbol,
            price=tick.last_price,
            time_market=str(tick.datetime),
        )
        return
    extra = []
    if cmd in ("lock", "unlock", "covered-open", "covered-close"):
        if ex == Exchange.SSE:
            extra.append("locked")
        if cmd == "lock" or ex == Exchange.SZSE:
            extra.append("securities")
    if cmd in ("withdraw", "exercise"):
        extra.append("exercises")
        if cmd == "exercise" and typ == "put":
            extra.append("securities")
    if extra:
        sync(*extra)
    marker = log.with_suffix(".pending")
    owned = not marker.exists()
    if not owned and cmd not in ("cancel", "withdraw"):
        raise RuntimeError("Reconciliation required")
    params = vars(a)
    before = 0
    req = None
    if cmd in (*ORDERS, "covered-open", "covered-close"):
        opening = cmd.endswith("open")
        buy = cmd.startswith("buy") or cmd == "covered-close"
        req = OrderRequest(
            a.symbol,
            ex,
            Direction.LONG if buy else Direction.SHORT,
            OrderType.LIMIT,
            a.volume,
            a.price,
            Offset.OPEN if opening else Offset.CLOSE,
        )
        side = Direction.LONG if buy == opening else Direction.SHORT
        hedge = "4" if cmd.startswith("covered") else "1"
        before = td.holding(c, side, hedge)["volume"]

    def collateral():
        table = extra[0]
        row = td.fresh(table).get(
            (a.exchange, c.option_portfolio.removesuffix("_O")), {}
        )
        return row.get("FrozenVolume" if table == "locked" else "TotalConvertFrozen", 0)

    if cmd.startswith("covered"):
        frozen = collateral()
    if cmd == "cancel":
        order = td.orders[a.id]
        if (
            order.vt_symbol != c.vt_symbol
            or not order.is_active()
            or order.volume != a.volume
            or (order.extra or {}).get("hedge") != "1"
        ):
            raise ValueError("Invalid active ordinary order")
    if not ready():
        raise RuntimeError("Offline")
    if owned:
        marker.touch(exist_ok=False)
    record(log, meta, case, "uncertain", params=params)
    try:
        if req:
            (gw.send_covered if hedge == "4" else gw.send_order)(req)
        elif cmd == "cancel":
            gw.cancel_order(order.create_cancel_request())
        elif cmd in ("lock", "unlock"):
            key = (a.exchange, a.symbol)
            before = td.fresh("locked").get(key, {}).get("Volume", 0)
            gw.lock_security(ex, a.symbol, a.volume, unlock=cmd == "unlock")
        elif cmd == "exercise":
            gw.exercise(ex, a.symbol, a.volume)
        else:
            gw.withdraw_exercise(ex, a.symbol, a.volume, a.id)
    except Exception:
        if not td.action and owned:
            marker.unlink()
        record(
            log,
            meta,
            case,
            "uncertain" if td.action else "failed",
            action=td.action.copy(),
        )
        raise
    action = td.action
    record(log, meta, case, "uncertain", action=action.copy())

    def details():
        if not req and cmd != "cancel":
            return {}
        order = td.orders.get(action["id"])
        return (
            {"traded": order.traded, "order_status": order.status.name} if order else {}
        )

    def terminal():
        if action["status"] == "rejected":
            return True
        if req or cmd == "cancel":
            o = td.orders.get(action["id"])
            return (
                o
                and not o.is_active()
                and (
                    o.status != Status.ALLTRADED
                    or sum(
                        t.volume
                        for t in list(td.fills.values())
                        if t.orderid == o.orderid
                    )
                    == a.volume
                )
            )
        return action["status"] in ("confirmed", "withdrawn", "executed")

    try:
        wait(terminal, timeout)
    except TimeoutError:
        record(
            log,
            meta,
            case,
            "uncertain",
            action=action.copy(),
            reason="timeout",
            **details(),
        )
        return 1
    ok = False
    evidence = {}
    if action["status"] != "rejected":
        if req:
            sync("positions", *extra)
            after = td.holding(c, side, hedge)["volume"]
            evidence = {
                "before": before,
                "after": after,
                "fills": [
                    t.tradeid for t in td.fills.values() if t.orderid == action["id"]
                ],
            }
            ok = td.orders[
                action["id"]
            ].status == Status.ALLTRADED and after - before == (
                a.volume if opening else -a.volume
            )
            ok = ok and (td.orders[action["id"]].extra or {}).get("hedge") == hedge
            if cmd.startswith("covered"):
                end = collateral()
                evidence.update(frozen_before=frozen, frozen_after=end)
                ok = (
                    ok and end - frozen == (a.volume if opening else -a.volume) * c.size
                )
        elif cmd == "cancel":
            ok = td.orders[a.id].status == Status.CANCELLED
        elif cmd in ("lock", "unlock"):
            sync("locks", "locked")
            after = td.fresh("locked").get(key, {}).get("Volume", 0)
            evidence = {"before": before, "after": after}
            ok = td.fresh("locks").get(action["id"], {}).get(
                "LockStatus"
            ) == "b" and after - before == (a.volume if cmd == "lock" else -a.volume)
        else:
            sync("exercises")
            result = td.fresh("exercises").get(action["id"], {}).get("ExecResult")
            evidence = {"result": result}
            ok = result == ("c" if cmd == "withdraw" else "0")
            if (
                cmd == "exercise"
                and result in ("n", "0")
                and action["status"] in ("confirmed", "executed")
            ):
                record(
                    log,
                    meta,
                    "declaration-" + typ,
                    "passed",
                    action=action.copy(),
                    result=result,
                )
                if result == "n":
                    record(
                        log, meta, case, "pending", action=action.copy(), result=result
                    )
                    if owned:
                        marker.unlink()
                    return 0
    status = (
        "passed" if ok else "failed" if action["status"] == "rejected" else "uncertain"
    )
    record(log, meta, case, status, action=action.copy(), **details(), **evidence)
    if owned and status != "uncertain":
        marker.unlink()
    return 0 if ok else 1


def main():
    a = arguments()
    root = Path.cwd()
    log = None
    meta = {}
    try:
        if (
            platform.system() != "Windows"
            or sys.version_info[:2] != (3, 13)
            or version("vnpy") != "4.6.0"
        ):
            raise RuntimeError("Unsupported runtime")
        runtime = root / ".runtime"
        (runtime / ".vntrader").mkdir(parents=True, exist_ok=True)
        os.chdir(runtime)
        from vnpy.trader.setting import SETTINGS

        SETTINGS["log.file"] = SETTINGS["log.console"] = False
        from vnpy.event import EventEngine
        from vnpy_sopt import SoptGateway
        from vnpy_sopt.api import vnsoptmd, vnsopttd

        gateway = version("vnpy-sopt")
        verify(vnsoptmd, vnsopttd, gateway)
        print(
            f"Python {platform.python_version()} vnpy 4.6.0 Gateway {gateway} SDK {SDK}"
        )
        config = root / "config.toml"
        if not config.exists():
            print("Missing config.toml. See config.example.toml.", file=sys.stderr)
            return 2
        cfg = tomllib.loads(config.read_text(encoding="utf-8-sig"))
        for name in ("user", "password", "auth", "appid"):
            if not cfg.get("galaxy", {}).get(name):
                print("Missing galaxy." + name, file=sys.stderr)
                return 2
        try:
            setting = settings(cfg)
        except (ValueError, TypeError, KeyError):
            print(
                "Check Galaxy line, broker, user, password, appid, auth and limits.",
                file=sys.stderr,
            )
            return 2
        print("Galaxy 1010", setting["交易服务器"], setting["行情服务器"])
        account = hashlib.sha256(("1010:" + setting["用户名"]).encode()).hexdigest()[
            :16
        ]
        meta = {"account": account, "gateway": gateway, "sdk": SDK}
        log = runtime / (account + ".jsonl")
        if a.command == "check":
            return 0
        if a.command == "results":
            print(json.dumps(results(log), indent=2))
            return 0
        if platform.node().upper() != "CS64":
            raise RuntimeError("CS64 required")
        folder = runtime / account
        (folder / ".vntrader").mkdir(parents=True, exist_ok=True)
        os.chdir(folder)
        engine = EventEngine()
        gw = SoptGateway(engine, "CP" + account)
        td = gw.td_api
        td.require_md = True
        limits = cfg["limits"]
        td.query_interval = limits["query_interval"]
        td.trade_interval = limits["trade_interval"]
        td.max_age = limits["max_age"]
        td.rules = cfg.get("exercise", {})

        def gateway_error(message, error):
            code = error.get("ErrorID")
            record(
                log, meta, "gateway", "failed", code=code if type(code) is int else None
            )

        gw.write_error = gateway_error
        engine.start()
        try:
            gw.connect(setting)
            return run(gw, a, limits["timeout"], log, meta) or 0
        finally:
            try:
                gw.close()
            finally:
                engine.stop()
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - never echo native exceptions or credentials
        reason = type(exc).__name__
        if isinstance(
            exc, (ValueError, PermissionError, RuntimeError)
        ) and re.fullmatch("[A-Z_]{3,48}", str(exc)):
            reason = str(exc)
        if log:
            record(
                log,
                meta,
                "session",
                "uncertain" if a.submit else "failed",
                operation=a.command,
                error=reason,
            )
        print("Stopped:", reason, file=sys.stderr)
        return 1
    finally:
        os.chdir(root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
