# Project Instructions

- SPEC.md 是本项目唯一权威设计规范。遵循最小化原则，设计变更须先获得用户授权并修改 SPEC；修复实现偏差不改变规范。
- sopt 仅负责编排测试、CLI 和结果记录。通用交易、风控和网关功能必须实现于 vnpy_sopt，不复制网关代码，不绕过网关直接申报交易。
- 使用 Python 3.13、uv 和最小充分的测试。优先验证接口契约、关键行为和不变量，不持久化非必要过程文档。

## Related Repositories

- vnpy_sopt: https://github.com/dsoyet/vnpy_sopt — 网关依赖、本任务允许修改的关联项目。
- vnpy_sopttest: https://github.com/vnpy/vnpy_sopttest — 官方评测版 SDK 和绑定参考，只读。
- vnpy_sopt upstream: https://github.com/vnpy/vnpy_sopt — 官方生产版参考，只读。
- bridge: https://github.com/dsoyet/bridge — 后续网关消费者，本次只读。

## Cross-repository Work

- 优先发现已有本地检出；需要时用 Git 或 GitHub CLI 获取相关仓库，读取各自当前 AGENTS.md、SPEC.md 和源码。对不需要长期检出的参考项目使用临时目录。
- 本任务已授权按 sopt SPEC 修订 vnpy_sopt SPEC，先修改规范再实现双版本构建及所需交易功能。其他设计变更另行确认。
- 各仓库变更分别维护，验证交叉兼容性，并经用户授权后分别提交、推送。不得修改 Bridge 或官方参考仓库。

## Test Boundary

- 仅使用明确的 CP 构建和银河评测环境；真实仿真操作需用户授权，默认离线或只读。禁止连接实盘、自动重发交易、泄露凭据或伪造认证结果。
- 如实际柜台、SDK 或测试要求与 SPEC 不一致，暂停相关操作并说明差异。
