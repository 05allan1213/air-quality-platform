# 09.4-ACC：账户与个人资源的实际 HTTP 见证

复核会话 `/root/runtime_baseline`。依据 `s06-81803c735fb2/pytest.json` 的 `http_contract` 和具体断言，不计 resolver/schema 检查。26 个操作都有隔离环境的成功见证；下表不把一次成功当成所有分支通过。真实浏览器另见 [09.1](../01_RUNTIME_ENVIRONMENT.md) 与[流程 B](../06_E2E_WORKFLOWS.md)。

用例来源：[H，用户 HTTP 契约](../../../../tests/test_s07_contract_user_http.py)、[S，会话](../../../../tests/test_s04_accounts.py)、[F，关注](../../../../tests/test_s04_favorites.py)、[P，方案及导出](../../../../tests/test_s05_private.py)、[A，受控账号](../../../../tests/test_s06_accounts.py)、[R，并发](../../../../tests/test_s05_races.py)、[K，能力](../../../../tests/test_s08_capabilities.py)。

**12 月 5 日 17:30 补验。** 隔离 PostgreSQL `s06-777101403b13`，P、A 两文件 32 PASS。注册与账号管理走回环 HTTP，私人研究走启用 CSRF 的 Django 测试客户端，未改动业务库或产品实现。`pytest.json` 逐例记录，源码快照 `e285d8f8…`，退出 0、清理通过。

|operationId|成功及拒绝见证|未覆盖或边界|
|---|---|---|
|`issueCsrf`|H：公开 GET 200、SameSite=Lax，错误方法 405|不证明有写权限|
|`registerAccount`|H/A：201、缺 CSRF 403；两个回环连接同名注册仅一条账号、一份 201 和一份 400；一分钟 8 次后返回 429|正式注册验证 201；不对业务库人为制造限流|
|`loginSession`|H/S/A：200、HttpOnly、CSRF 轮换，旧密码/停用 403，缺密码 400，限频 429；真实表单 200|异常输入用隔离账号|
|`logoutSession`|H/S：204、原会话失效而其他会话保留，旧 CSRF 403；M07 专用账号确认退出 204、保护页回登录、原会话 403|[真实回执](live-profile.json)|
|`changePassword`|S/A：204 后旧密码与两个旧会话失效，新密码可登录；403/400/429。M07 实际改密、旧会话 403、新密码重登保持资料|真实运行未人为制造限流|
|`readCapabilities`|K：200 核直接与组权限、未知参数 400、中途撤销 403|不以 staff 身份代替具名权限|
|`readProfile`|H/S/A：本人 200、他人路径 404、停用/旧会话 403；09.1 真实刷新|注入的数据库故障非业务库故障|
|`editProfile`|H/S：PATCH 200，仅本人姓名变化；伪造字段 400、CSRF 403、媒体 415。M07 真实抽屉保存后，刷新及重登可读回|仅操作本次新建的专用普通账号|
|`listFavorites`|F/H：本人 200、双页不重漏、跨用户游标 400、旧游标 409；正式刷新有城站两条，清理后为空|[正式 M07](../05_FRONTEND_ACCEPTANCE.md)|
|`createFavorite`|F：城市/站点 201、重放 200、并发只留一行，伪造 owner/错 CSRF 拒绝；正式城站各 POST 201|原 1/2 不重建|
|`readFavorite`|F/H/A：本人 200、错域/他人/管理者 404；正式本人按 ID 查看、第二账号各 404|[正式回执](live-favorites.json)|
|`patchFavorite`|F/H：首选产品 200、两用户独立，伪造 owner 400、越权 404；正式 C → T，刷新后的同城 T GET 200|限目标城市|
|`deleteFavorite`|F/H：本人 204、越权 404，另一用户保留；正式本人删除本轮城、站收藏各 204，分别重读 404|未删除他人资源|
|`listSavedQueries`|H/P：本人 200、匿名 403；两用户交错建方案后独立分页，游标换账号或域返回 400；正式 H 第二账号列表不含本人的方案|未人为等待签名自然过期|
|`createSavedQuery`|H/P：201、非法方法 400、匿名 403；正式 H 真实保存|错误分支证据为隔离 HTTP|
|`readSavedQuery`|H/P/A：本人 200、错域/越权/删除后 404；正式 H 他人 404|限已列分支|
|`patchSavedQuery`|H/P/R：200 且版本增一，旧版 409，改与重跑不混版本；正式 UI 改名、更新条件 1→2→3，刷新重跑版本吻合|隔离跨账号 PATCH 404；[正式 M07](../05_FRONTEND_ACCEPTANCE.md)|
|`deleteSavedQuery`|H/P/R：204、无 CSRF 403、删后 404，并发不读半版本；正式 UI 删除本人方案后复读 404|隔离跨账号 DELETE 404，本人资源仍在|
|`runSavedQuery`|P/R：200/current、变更、目标消失、失效反馈；基线清理后仍有当期结果，状态 `baseline_unavailable`；另一账号重跑 404|正式 H 重跑版本一致|
|`listExportTickets`|H/P：本人 200、匿名 403。两用户交错出票，本人两页、另一人一页，各自仅本人 ID，跨账号或域复用游标 400|正式 H 的本人记录可见|
|`createExportTicket`|H/P：201、空数据不落票，混域/重复 400、无权 403、不兼容 422；正式 H 发票|隔离：一分钟五票后的第六张与持有 12 张有效票的下一张分别返回 429；其他账号仍可出票，过期一张后可恢复签发|
|`readExportTicket`|H/P：本人 200、到期未清理仍可读元数据而下载 410，清理后元数据和附件均 404；正式 H 本人打开详情、第二账号 404|到期使用隔离数据库时钟条件|
|`deleteExportTicket`|H/P：本人 204、再读 404、匿名 403；正式 UI 仅删除本轮本人票据，元数据与附件 404|隔离跨账号 DELETE 404，本人票据仍在|
|`downloadExport`|H/P/A：200 CSV 字节，404/403/409/410/422；正式 H 96 行与数据库和原数据匹配|不代替其他产品的导出边界|
|`readManagedAccount`|A/H：具名且在管辖范围内 200、匿名 403；同一具名管理账号 GET 超出管辖范围的超级用户返回 403；`s07-b-0a7c59c4a811/V12/admin.json`：具名 GET 不存在账号 404 `not_found`|未对正式库制造管理员或调整权限|
|`changeManagedAccount`|A：启停及授撤 200，缺 CSRF/越界 403、无效 400、旧版本 409；并发只一条审计，PG 回滚无残留|受控 REST，不虚构 SPA 管理入口|
