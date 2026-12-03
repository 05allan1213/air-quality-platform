# 公共基础层

`config/settings.py`、`accounts/{api,profile,research_session,session_generation}.py` 是 Session、CSRF、具名动作、资料和二次核权入口。`observations/{selection,policy,s04_http}.py` 负责用途/字段决策、时刻与签名游标。BG-009 的 `detail.v3` 和首页游标分开绑定同账号的具体会话。BG-023/024 的原生 Admin 和用户工作区按 PD-01/02 核验。运行收据见 [验证](07_VERIFICATION.md)。

普通明细页绑定账号、Session 和当前获权的完整投影。先判目标域的读取权，再判游标签名和可见版本。`test_s04_selection.py` 覆盖同账号换 Session、非锚点修订、隐藏行变化和失权。`test_s04_accounts.py`、`test_s06_accounts.py` 与 `test_s08_capabilities.py` 分别通过 HTTP 检查登录后 CSRF、改密、当前具名能力、被管账号停用和旧会话失效。
