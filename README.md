# sopt

Use Windows x64, Python 3.13, uv and the Visual Studio x64 developer shell.
Check out [vnpy_sopt](https://github.com/dsoyet/vnpy_sopt/tree/7231848cec93159d642f63139a1e09475d653d23)
at that revision alongside this repository. Place the original
`traderAPI_3.7.5_P2_CP_20260625.zip` in `../vnpy_sopt/sdk/`.

Run from the sopt repository after each local CP rebuild. The wheel filename
is fixed, but its SHA-256 can change between builds. Refresh only after
building from the verified SDK and trusted gateway source.

```powershell
uv run --no-project --python 3.13 python ../vnpy_sopt/build_wheel.py CP
uv lock --upgrade-package vnpy-sopt --refresh-package vnpy-sopt
uv sync --locked --reinstall-package vnpy-sopt
uv run --locked pytest -q
```

Offline tests need no account or configuration. Keep real settings in the
ignored `config.toml`. Only the CP build is accepted.
