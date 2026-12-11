# 河光铸片近看场预约

近看区一次只容一个班，作品登记的驻足时长（`sculptures.dwell`，河光铸片为 8 分钟）是一场近看需要的连续值守长度。本模块把“当天值班登记 + 当面交班 + 班级约场”落成可回查、可验票、可失效的持久状态。

## 时间模型

所有时刻都用“当天分钟数”表示（0..1440），例如 10:00=600、10:08=608、10:16=616。

- `slot_roster` 保存每件作品每天 24 条值班登记（每小时一条）。`staffed=1` 的小时可用 `effective_start/effective_end` 收窄成不足一小时的有效值守区间（默认整点到整点）。相邻值守小时首尾相接时合并成一段。
- `slot_handovers` 记录当天的当面交班时刻 `handover_at`。交班点是硬边界：一场近看必须完整落在一段连续值守内，不能跨过交班点。
- `gap_minutes>0` 表示接班人迟到，交班点后空出相应分钟，第二段值守起点顺延，容纳不下完整驻足的旧定场随即失效。

交接当天（播种为 `D100`）只有 10:00-10:16 有人，10:08 当面交班，因此切成 `(600,608)`、`(608,616)` 两段，各容纳一个完整的 8 分钟近看场。播种写入 365 天 × 24 条值班登记（`python3 -m app seed-slots`，重复执行不覆盖在线修订）。

## 停靠查询 `earliest-viewing-slot`

入参 `artwork`、`day_code`、`arrive`，可选 `dwell`（默认取作品登记值）。返回不早于 `arrive`、能完整容纳一次驻足的最早 `starts_at`，以及 `wait_minutes`、`ends_at`；没有任何完整窗口时返回 `status=no_slot` 与当天值守段。

例：10:01（601）到场，第一段只剩 7 分钟不够 8 分钟，最早进场为 10:08（608），等待 7 分钟。

只读命令复用线程级自动提交连接，值守段、作品驻足时长、已定场窗口都走进程缓存；任何值班/交班/约场写事务提交后通过存储提交钩子整体失效，因此读路径在毫秒级 SLA 下仍读到已提交的最新状态。交接当天 600..608 九个时刻轮流查十遍（90 次），实测中位约 0.01ms，全部在 3ms 内答出。

## 约场定场与候补 `book-viewing-slot`

入参含 `class_name`、`headcount`、`alternative_days`（还能来的天数）、`requested_at`。班级必须先用 `register-slot-class` 登记，班名就是老师回查凭据。

两个前台可能同时为各自的班约同一场。写事务以 `BEGIN IMMEDIATE` 串行化，加上 `slot_bookings` 上“同一作品/天/起始时刻仅一条 confirmed”的部分唯一索引兜底，保证一个窗口至多定给一个班。

每次约场都对当天全部有效候选（定场 + 候补）做一次确定性全局重算，按优先级

1. `alternative_days` 升序（今天看不成即错过展期、没有替代日的班优先）；
2. `headcount` 升序（人数少者优先）；
3. `class_name` 字典序；

贪心分配最早且互不重叠的窗口。题目里三人班（无替代日）因此胜过九人班（明天还能来）拿到 10:08 的场，九人班落候补。结果只取决于候选集合本身，与提交先后、增量状态无关。

## 回查、验票与失效

- `query-viewing-booking`：老师凭 `artwork`、`day_code`、`class_name` 回查自己的 `confirmed`/`waitlisted`/`invalidated` 状态与场次。
- 定场成功会签发 HMAC 确认号 `confirmation`。`verify-viewing-confirmation` 在定场仍有效时返回 `admit`。
- `record-handover-gap` 一旦登记 `gap_minutes>0`，容纳不下完整驻足的定场置 `invalidated`（`handover_gap_unstaffed`）并清空确认号；若全天再无完整窗口，候补也置 `invalidated`（`handover_gap_no_slot`）。此后两班回查都显示无法接待，老师手里的旧确认验票返回 `rejected`，不能用来进场。

## 重试不重复占场

约场是写命令，可用 HTTP 头 `Idempotency-Key` 兜住“回音丢失后重试”：同一键 + 同一体回放同一份结果，不新增占场；同班当天重复约场也直接返回既有记录。约场的状态变更与审计、幂等留档在同一个 SQLite 事务内提交。
