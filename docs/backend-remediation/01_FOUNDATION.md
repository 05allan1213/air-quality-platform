# 公共基础层

`config/settings.py`、`accounts/{api,profile,research_session,session_generation}.py` 是 Session、CSRF、具名动作、资料和二次核权入口。`observations/{selection,policy,s04_http}.py` 负责用途/字段决策、时刻与签名游标。BG-009 的 `detail.v3` 和首页游标分开绑定同账号的具体会话。BG-023/024 的原生 Admin 和用户工作区按 PD-01/02 核验。运行收据见 [验证](07_VERIFICATION.md)。
