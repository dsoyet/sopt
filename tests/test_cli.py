import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from sopt.cases import CASES, record, results
from sopt.cli import SDK, arguments, settings, verify


def test_cp_only():
    cp = SimpleNamespace(target="CP", sdk=SDK)
    pro = SimpleNamespace(target="PRO", sdk=SDK)
    verify(cp, cp, "3.7.5.2+cp")
    with pytest.raises(RuntimeError):
        verify(cp, pro, "3.7.5.2+cp")
    with pytest.raises(RuntimeError):
        verify(cp, SimpleNamespace(target="CP", sdk="old"), "3.7.5.2+cp")
    with pytest.raises(RuntimeError):
        verify(cp, cp, "3.7.5.2+pro")


def test_environment():
    cfg = tomllib.loads(Path("config.example.toml").read_text())
    with pytest.raises(ValueError):
        settings(cfg)
    g = cfg["galaxy"]
    g.update(user="1234", password="test", auth="code", appid="appid")
    assert settings(cfg)["交易服务器"] == "101.230.119.217:53205"
    g.update(line="127.0.0.1")
    with pytest.raises(KeyError):
        settings(cfg)


@pytest.mark.parametrize(
    "cmd",
    [
        "buy-open --exchange SSE --symbol 10004829 --price .5 --volume 1",
        "lock --submit",
        "status --submit",
        "sell-open --submit --exchange SZSE --symbol 910000001 --volume 1 --price nan",
    ],
)
def test_explicit(cmd):
    with pytest.raises(SystemExit):
        arguments(cmd.split())


def test_cases(tmp_path):
    path = tmp_path / "cases"
    assert sum(k.startswith(("SSE-", "SZSE-")) for k in CASES) == 20
    assert "passed" not in results(path).values()
    record(path, {"account": "masked"}, "lock", "uncertain", request=1)
    assert results(path)["lock"] == "uncertain"


@pytest.mark.parametrize("filled", [False, True])
def test_evidence(tmp_path, monkeypatch, capsys, filled):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".vntrader").mkdir()
    from threading import RLock

    from vnpy.trader.constant import Exchange, OptionType, Status

    from sopt.cli import run

    contract = SimpleNamespace(exchange=Exchange.SSE, option_type=OptionType.CALL)
    td = SimpleNamespace(
        failure="",
        orders_ready=True,
        trades_ready=True,
        settled=True,
        userid="SECRET-TEST-ACCOUNT",
        day="20261201",
        refresh=[],
        pending="",
        updated={},
        orders={},
        fills={},
        queries={},
        action={},
        lock=RLock(),
    )
    td.snapshots = {"positions": {}, "accounts": {td.userid: object()}}
    td.fresh = td.snapshots.__getitem__
    td.holding = lambda *_: {"volume": len(td.fills)}
    gw = SimpleNamespace(
        td_api=td,
        md_api=SimpleNamespace(login_status=True),
        account=td.userid,
        contracts={"10004829": contract},
    )
    gw.query_records = lambda *tables: td.updated.update(dict.fromkeys(tables, 1))

    def send(req):
        td.action.update(id="1_2_3", request=77, status="alltraded")
        td.orders["1_2_3"] = SimpleNamespace(
            orderid="1_2_3",
            status=Status.ALLTRADED,
            is_active=lambda: False,
            extra={"hedge": "1"},
            traded=1,
        )
        if filled:
            td.fills["1"] = SimpleNamespace(tradeid="1", orderid="1_2_3", volume=1)

    gw.send_order = send
    a = arguments(
        [
            "buy-open",
            "--submit",
            "--exchange",
            "SSE",
            "--symbol",
            "10004829",
            "--price",
            ".05",
            "--volume",
            "1",
        ]
    )
    log = tmp_path / "test.jsonl"
    run(gw, a, 0, log, {"account": "masked"})
    assert results(log)["SSE-call-buy-open"] == ("passed" if filled else "uncertain")
    assert log.with_suffix(".pending").exists() == (not filled)
    assert td.userid not in log.read_text() + capsys.readouterr().out
