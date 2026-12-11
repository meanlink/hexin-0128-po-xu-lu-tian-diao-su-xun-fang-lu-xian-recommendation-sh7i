# 泊序 · 露天雕塑巡访路线推荐

虚构的星泊河堤雕塑廊管理几件露天雕塑，教育组给游客发零散步行指路单。来自入口、园艺队封线条和作品围合时间共同左右可达期限。泊序将坡度、路面和每次停留写进路线查询，带上停留与边道的具体版本，由路口志愿者给来访者选择。

查询围绕雕塑群的巡访路段，交付纳入开放与驻留时间的轮椅巡访顺路单。临时封路和超时停留触发路线降级。

## 启动和复盘

需要 Python 3.11.2。以下命令在仓库根目录运行。

```sh
python3 -m app seed
python3 -m app seed-slots
python3 -m app demo
python3 -m app call preview-profile-edge --role viewer --body '{"profile":"PROFILE-A","edge":"E-ARUN"}'
python3 -m unittest
docker compose up -d --build --wait
curl http://127.0.0.1:19837/health
```

服务 HTTP 的 `POST /session` 接受 `role` 和 `password` 并发放短期令牌。以 `Authorization: Bearer` 提交到 `POST /commands/<命令>`。`GET /commands` 列出当前权限范围。演示账号为 `admin`、`operator`、`viewer`，默认密码分别为 `admin-demo`、`operator-demo`、`viewer-demo`。

## 业务命令

| 模块 | 命令 | 用途 |
|---|---|---|
| 作品驻足点 | `sculpture-dwell` | 按作品允许的停靠方式估算驻足时间。 |
| 步道邻接和坡度 | `accessible-segment` | 计算通行条件下的分段分钟数，不把台阶和过窄路面算进轮椅连通性。 |
| 作品围合时段 | `next-open-stop` | 为每个停靠检查最早开放时刻，保证完整驻足在关闭前结束。 |
| 巡访偏好卡 | `preview-profile-edge` | 解释路径为何落在当前轮椅间距、坡度和等候参数之内。 |
| 个性巡访路线 | `recommend-sculpture-route` | 根据实时封路、轮椅可达和停靠窗，用最早完成时间搜索个性化路线。 |
| 近看场班级登记 | `register-slot-class` / `get-slot-class` / `browse-slot-class` | 登记班级（班名即老师回查凭据）并查询。 |
| 近看场停靠查询 | `earliest-viewing-slot` | 按当天值班与交班边界，答出某时刻到场最早能完整驻足的进场时刻。 |
| 近看场约场 | `book-viewing-slot` | 两班同场约看时按“替代日少者优先、人数少者优先”定场，其余候补。 |
| 约场回查与验票 | `query-viewing-booking` / `verify-viewing-confirmation` | 老师凭班名回查定场/候补结果；旧确认在空岗失效后验票被拒。 |
| 值班与交班 | `register-roster-day` / `record-handover-gap` | 维护每天 24 条值班登记与当面交班；接班人迟到的空岗分钟使受影响定场失效。 |

在线算法采用有时段约束的无障碍最早到达图搜索。有效记录、修订证据和操作回执经 SQLite WAL 持久化；命令执行和审计提交在同一事务。接口可用相应 `get-*`、`browse-*` 和 `revisions-*` 命令复核旧值与修订来源。

`fixtures/day.json` 包含虚构业务样例、操作和预期响应。第二次运行 `seed` 保留在线修订。`demo` 使用独立临时数据库并逐步输出 JSON。

近看场（河光铸片）的值班段、停靠查询、定场/候补、交班空岗失效与毫秒级读路径见 [近看场预约说明](docs/viewing-slots.md)。

容器包含 API、HTTP 网关、后台检查、SQLite 一致性备份与审计处理。默认数据库为 `data/service.sqlite3`。本地操作与容器的配置方法见 [运行手册](docs/operating.md)。项目采用 [MIT License](LICENSE)。
