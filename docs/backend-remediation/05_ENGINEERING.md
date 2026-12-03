# 工程、可靠性与启动

验证使用 `verify_s06.py` / `verify_s07_host.py` 的隔离实例，无需复用开发库密码或向外部来源发送请求。Web、Redis、Worker、单 Beat、PG 的状态分别通过就绪 HTTP、订阅与心跳、PG 台账确认。源码和锁文件以当前 checkout 为准，历史 S07 镜像不证明当前版本。修复仅限经证实的缺陷，不改变生产配置与历史数据。
