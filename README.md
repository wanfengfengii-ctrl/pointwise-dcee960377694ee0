# 社区配音工坊

录音师从上游取得有序的整数底声。工坊保留每次校样的原坐标，区分排练偏移与现场实送，支持补交漏采样点。剪辑员在录音台清退回读后，仍能凭固定封条换底试听并签出确定成片。学员凭原号复领，录音师用交班册核对实交。

## 运行

使用 Python 3.11 标准库。平台提供的 `check_project.py` 从项目根运行完整原回归。演示使用临时 SQLite 文件，从 `samples/workday.json` 提交正常业务请求，打印独立预期、HTTP 实测和重开后实交的核对结果。

```sh
python3 -B check_project.py
python3 -B -m release.closeout demo
python3 -B -m release.closeout serve --database workshop.sqlite --port 8765
```

服务只监听 `127.0.0.1`。重复启动保留草稿修改、固定版本、封条、成片与首执。公开 Python 业务函数接收 `workshop.connect_database` 创建的连接。直接调用写函数的调用者需在同一写事务中办理一笔业务并负责提交或回滚，HTTP 入口自动办理。

## 一天的请求链路

1. 录音师登记草稿，例如坐标 5、6 的样本分别为 2、4。草稿可修订。
2. 校样 `[5,7)` 得到 `[2,4]`。以校样的草稿修订冻结底声，取得固定版号。
3. 开班并分配台位。排练偏移为 0，当次生效偏移为 2，台端按固定版实际送出 `[4,6]`，录音师可按任次回读。
4. 学员以 `[1,2]` 模拟人声获得 `[5,8]` 的表头。台端提交首段，按覆盖报告补交缺点。
5. 录音师核对完整覆盖和同次回读，固定实录封条。采样有缺点时，原试录保持可补交。
6. 收班时清退该封条对应的临时实送回读。封条内容和其他任次保持稳定。
7. 剪辑员选用 `[3,5]` 的冻结底声，按原坐标对齐得到 `[4,7]` 的确定试听。
8. 用请求号签发试听。一次提交保存整段成片和首次成功签发回执。
9. 之后另发底声并重开，学员仍凭原成片号取得 `[4,7]` 和原首执，交班册保留一次实交。

## HTTP 接口

写入使用 UTF-8 `application/json` 对象，表中列出完整字段。`GET` 接收表中指定的单个查询参数。成功返回 HTTP 200 和 JSON。数字身份为服务生成的正整数。

| 接口 | 请求参数 | 返回 |
| --- | --- | --- |
| `POST /drafts` | `name, start, samples` | 草稿 `id, revision, start, stop, samples` 及名称 |
| `PATCH /drafts` | `draft_id, expected_revision, start, samples` | 更新后的草稿 |
| `GET /drafts` | `draft_id` | 当前草稿 |
| `POST /previews` | `draft_id, start, stop` | 草稿修订、范围和预听样本 |
| `POST /programs` | `draft_id, revision, start, stop` | 固定版及草稿出处 |
| `GET /programs` | `program_id` | 固定版 |
| `POST /stations` | `shift, position` | 班次与台位身份，同班同位返回原身份 |
| `POST /plans` | `station_id, offset` | 当前计划偏移 |
| `GET /plans` | `station_id` | 当前计划，未设置的台位取 0 |
| `POST /runs` | `station_id, program_id, start, stop, effective_offset` | `run` 和 `readback` |
| `GET /runs` | `run_id` | 固定版、班次、台位、范围及当时计划 |
| `GET /readbacks` | `run_id` | 临时实送范围与样本 |
| `POST /meter-simulations` | `run_id, start, voice` | 用实送计算出的表头范围和样本 |
| `POST /takes` | `run_id, start, stop, sample_start, samples` | 一次提交试录及首段，返回 `take` 和 `coverage` |
| `PATCH /takes` | `take_id, run_id, start, samples` | 追加后的覆盖 `count, missing` 及范围 |
| `GET /takes` | `take_id` | 试录状态及覆盖 |
| `POST /seals` | `take_id` | 固定封条，含表头、实送和出处；重试返回原封条 |
| `GET /seals` | `seal_id` | 固定封条 |
| `POST /retirements` | `take_id` | `take_id, run_id, retired`，成功清退可原号重试 |
| `GET /retirements` | `take_id` | 清退状态 |
| `POST /auditions` | `seal_id, program_id, start, stop` | 试听及固定出处，或带试听身份的无法确定响应 |
| `GET /auditions` | `audition_id` | 原试听判定和出处 |
| `POST /films` | `request_id, audition_id` | `film` 与 `receipt` |
| `GET /films` | `film_id` | 原成片与原首执 |
| `GET /closeout` | `shift` | 本班成功实交首执，按签发次序排列 |

`start` 和 `stop` 是同一时间轴上的有符号整数坐标。区间为 `[start,stop)`，样本按坐标从小到大排列，一次片段提交连续占用对应数量的坐标。草稿、表头、模拟人声、偏移均要求整数，拒绝空数组、`null` 样本及布尔值。一次实送任次最多登记一份试录，试录范围可在实送范围内取非空子段。同值重叠只计一次；冲突或任次不符时整次拒绝。

样本使用同一模型单位。人声取 −12 至 12，表头为人声加实际返听后截到 −10 至 10。换底把与原表头及实送相容的人声分别加新底后截到同一范围。整段每一坐标都必须确定，才返回可签样本。两份同长度但坐标错开的固定资料，仍须同时覆盖要求的坐标。

错误体有 `error.code` 和 `error.message`，并在需要时附坐标或当前修订。请求结构错误为 400，未知身份或已清退回读为 404，取段及样本输入错误为 422。缺样、任次冲突、未封先清、草稿修订过期、无法确定和签发号冲突均为 409。无法确定的试听响应另有 `audition`，其 `samples` 为 `null` 并列出 `uncertain_positions`。它可按编号查看和提交签发，签发请求会被拒绝，且不产生成功首执。已知班次没有实交时返回空交班册。同一签发请求号重提同一试听返回原首执，改提另一试听拒绝。
