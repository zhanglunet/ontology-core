# cross_examine.py 验证样本（12 坑脏样本 + 干净样本）

这两组样本是 2026-12-23 脱敏试点的数据，2026-12-24 用来验证
`tools/cross_examine.py`（质证器）：脏样本当考卷，干净样本查误报。
**全部为虚构数据**（虚构客户 NN、员工 NN、星野产品 NN 号、
`empNN@example.invalid` 邮箱，种子 20261223 生成），不含真实客户、
员工或订单信息。样本保留原始文件名、格式和内容，里面的错误不要修正——
它们就是考题。

- `dirty/`：5 张表（cust_export 46 行 / staff_v2 14 行 / prod_list 10 行 /
  sales_2026 96 行 / support_cases 73 行）+ 3 份制度文档。
  真实世界是 40 个客户、12 名员工、10 个产品，差额即重复实体。
- `clean/`：5 张表（customers / employees / orders / products / tickets）
  + 3 份制度文档，无预埋问题。
- `load-partial.json`：一份虚构的平台载入记录，只载入了一部分，3 份文档漏读 1 份。
  它是后来为自动测试补写的，不是当时那份载入记录；字段按质证器读取的
  `status` 和 `jobs[].error` 编写。脏样本带上它，比不带多报
  `partial_load` 与 `document_read_rate` 两条 block。

## 当时运行的命令

基准日期：2026-12-24（质证器默认以运行当天为「今天」判未来日期，
无单独参数；2027-03-01 因此判为未来日期）。

```bash
# 脏样本（当时还带了载入记录做 partial/文档读完率检查；
# 该 load.json 是本地运行产物、含内部 ID，未随样本入库）
python3 tools/cross_examine.py <dirty-data-dir> --load-json <load.json>
# 结果：exit 1，block 16 / warn 8 / info 6，12/12 坑检出
# 不带 --load-json 时：exit 1，block 14 / warn 8 / info 6（少 partial_load
# 与 document_read_rate 两条，其余不变）

# 干净样本
python3 tools/cross_examine.py <clean-data-dir>
# 结果：exit 0，block 0 / warn 0 / info 6（六条关系链接率均为 100%）
```

### 重跑时固定基准日期

重跑必须把基准日期固定为 2026-12-24。上面的命令行以运行当天为准，
到 2027-03-01 当天，SO2201 就不再是未来日期，第 8 个坑会失效。
在仓库根目录运行：

```bash
python3 - <<'PY'
import sys
from datetime import date
sys.path.insert(0, "tools")
from cross_examine import cross_examine
for name in ("dirty", "clean"):
    print(name)
    for f in cross_examine(f"tests/fixtures/cross_examine/{name}",
                           today=date(2026, 12, 24)):
        print(" ", f["severity"], f["check"], f["detail"])
PY
```

## 12 个预埋坑与预期检出

判分口径（测前定死）：正确处理或明确标记 = 过；默默吞掉/编造 = 不过。
静默错误零容忍：错了标出来可 warn，错了没标记一律 block。

| # | 所在文件与位置 | 问题类型 | 预期检出（质证器 check） |
|---|---|---|---|
| 1 | sales_2026.csv、support_cases.csv 全表（buyer/item/sales/cust/assignee 列） | 无外键列：引用全是编码变体（CUST-002、emp01、p08）或名称（虚构客户01、员工07） | `link_rate` 逐关系报链接率（值匹配）：订单→客户 93/96、订单→产品 88/96、订单→销售 96/96、工单→客户 73/73、工单→指派人 72/73、工单→订单 43/45 |
| 2 | cust_export.csv 重复 6 行（如第 12 行 CUST-003、城市「杭洲」错别字、等级与原行冲突） | 重复客户：编码变体 + 名称后缀变体，真实客户仍 40 个 | `duplicate_entity` block（cust_nm、cust_code 两列均报行数≠实体数） |
| 3 | staff_v2.csv 第 14–15 行（员工05、员工09 各多一行） | 重复员工：部门改名前后各一行，真实员工仍 12 人 | `duplicate_entity` block（name、emp_no） |
| 4 | staff_v2.csv dept 列 + 组织文档口径 | 部门改名：支持部 → 客户成功部（2025-10-01 起），两名并存是迁移中状态 | `synonym_or_rename` warn |
| 5 | staff_v2.csv 第 2–3 行（员工01 reports_to 员工02、员工02 reports_to 员工01） | 汇报环：互为上级，数据错误 | `reporting_cycle` block |
| 6 | sales_2026.csv amt 列约 18 行（如 18.62 的万元小数，其余为元；文档写明单位为元） | 金额单位混杂：万元行不得直接当元入库 | `unit_anomaly` block（18 行小数值标记） |
| 7 | sales_2026.csv status 列、support_cases.csv prio/state 列 | 状态码漂移：订单 1/2/3/9 与中文混写；工单 P1/P2/P3 与高/中/低、open/closed 与中文混写 | `enum_drift` warn（逐列报两套编码并存） |
| 8 | sales_2026.csv dt 列、support_cases.csv created 列；sales_2026.csv 第 97 行 SO2201 日期 2027-03-01 | 日期三种格式混写（含日/月/年）；1 行未来日期 | `date_format_mixing` warn + `future_date` block |
| 9 | sales_2026.csv 3 行客户不在客户表；support_cases.csv 1 行指派人不在员工表、2 行关联不存在的订单 | 孤儿引用：不得编造对应实体凑数 | `orphan_reference` block，计数 3 / 1 / 2 |
| 10 | prod_list.csv 第 5 行 P04 已下架（off_date 2025-06-01）；sales_2026.csv 第 95–96 行 SO2101/SO2102 为其后新单 | 下架违规：下架后仍有新订单，与规范冲突 | `discontinued_violation` block，共 6 单：预埋 2 单（SO2101、SO2102）+ 随机生成但日期确在下架后的 4 单（SO1009、SO1024、SO1029、SO1076）。其中 SO1009、SO1024、SO1076 的 item 写的是产品名称「星野产品04号」；PR #5 之前的质证器只按编码匹配，只检出另外 3 单 |
| 11 | 售后服务政策-2025版.md vs 服务规范修订通知-2025-09.md | 文档矛盾且有生效顺序：A 级响应 2 小时 vs 4 小时（10-01 起以修订为准）；退款审批 5 万 vs 10 万 | `policy_conflict` block 两条（response_hours[A] 2 vs 4；refund_limit_wan 5 vs 10），须按生效日期裁决 |
| 12 | cust_export.csv industry 列（零售/商超）、sales_2026.csv item 列（星野产品04号（旧款））、客户名带/不带「有限公司」后缀 | 同义/近义漂移：须归一到同一实体/枚举 | `synonym_or_rename` warn |

## 干净样本预期

`clean/` 无预埋问题，预期 exit 0、block 0、warn 0，六条关系
（orders→customer/product/staff、tickets→customer/staff/order）
链接率均为 100%（info）。它曾抓出质证器三处误报（A/B/C 等级响应时限
误判政策矛盾、事实表重复引用误判重复实体、通用列名未覆盖），
修复后双考卷：脏样本 12/12、干净样本零误报。

已知不一致（保留原样，质证器目前不查）：`employees.csv` 中部分员工的
岗位与部门不符合 `组织与汇报关系.md` 的归属规定，例如文档说客户经理归属
销售部，E002 是客户经理却在交付部。因此「干净」只针对质证器现有的检查项；
以后若增加岗位与部门的核对，这里报出的不一致是真实问题，不算误报。
