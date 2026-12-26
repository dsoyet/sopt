import json
from datetime import datetime
from pathlib import Path

ORDERS = ("buy-open", "sell-open", "buy-close", "sell-close")
ACTIONS = (
    *ORDERS,
    "cancel",
    "lock",
    "unlock",
    "covered-open",
    "covered-close",
    "exercise",
    "withdraw",
)
CASES = [
    "login",
    "sync",
    "quote",
    "lock",
    "unlock",
    "locked",
    "covered-open",
    "covered-close",
    "withdraw",
    "exercises",
    "declaration-call",
    "declaration-put",
    "exercise-call",
    "exercise-put",
    "settlement",
    *(
        f"{m}-{t}-{a}"
        for m in ("SSE", "SZSE")
        for t in ("call", "put")
        for a in (*ORDERS, "cancel")
    ),
]


def record(path: Path, meta: dict, case: str, status: str, **evidence) -> None:
    row = dict(
        time=datetime.now().astimezone().isoformat(),
        **meta,
        case=case,
        status=status,
        **evidence,
    )
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(row, ensure_ascii=True, allow_nan=False) + "\n")
    print(json.dumps(row))


def results(path: Path) -> dict:
    state = {
        k: "pending" if k.startswith("exercise-") or k == "settlement" else "not-run"
        for k in CASES
    }
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            state[row["case"]] = row["status"]
    return state
