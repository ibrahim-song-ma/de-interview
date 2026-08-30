# TUNE-002 Hive/Spark 数据倾斜排查与治理
- 难度：L3
- 适用级别：高级 / Staff
- 适用方言：Hive / Spark SQL
- 考察点：倾斜的识别、成因分析、多种治理手段及适用边界
- 预计用时：25 分钟

**场景与题干**

大促期间，一个 Hive 销售汇总任务平时 40 分钟跑完，大促当天跑了 6 小时未完成。YARN UI 显示：200 个 reducer 中 199 个已完成，最后 1 个 reducer 已处理数据量是其他 reducer 平均值的 300 倍，且还在持续增长。任务核心 SQL 如下（`orders` 大促当天 50 亿行，`dim_shop` 百万级）：

```sql
SELECT s.shop_name, o.channel, SUM(o.amount) AS gmv
FROM orders o
JOIN dim_shop s ON o.shop_id = s.shop_id
WHERE o.dt = '2026-08-18'
GROUP BY s.shop_name, o.channel;
```

问题：1) 根因是什么？2) 给出至少两种解决方案并说明各自适用条件与代价；3) 如何在上线前预判此类倾斜？

**参考答案**

根因：JOIN key 或 GROUP BY key 倾斜——大促当天头部商家（或 NULL/异常 shop_id）单 key 数据量占比极高，按 key hash 分发后单个 reducer 承担海量数据。YARN UI 的"199/200 完成 + 单 reducer 数据量 300 倍"是典型倾斜指纹。答题时还需区分倾斜发生在 JOIN 阶段还是 GROUP BY 阶段（观察 DAG 中停滞在哪个 stage），因为二者治理手段不同。对本题而言：`dim_shop` 仅百万级、可整体广播，即使 JOIN 侧有倾斜也能被 map join 彻底消除；真正无法靠广播解决、构成长尾瓶颈的是 GROUP BY 阶段头部商家的热点 key。

解决方案（至少答出 2 种，4 分要求答出 3 种以上并讲清代价）：

1. **Map-side 聚合 + 两阶段聚合**（治 GROUP BY 倾斜）：开启 `hive.map.aggr=true`，或手动两阶段——第一阶段 `GROUP BY shop_id, channel, salt` 预聚合，第二阶段去 salt 聚合。代价：多一轮 shuffle，但倾斜 key 被 salt 打散。
2. **Salting（加盐）**：给热点 key 拼随机后缀 `CONCAT(shop_id, '_', CAST(RAND()*N AS INT))`，打散到 N 个 reducer 聚合后再二次聚合。适用：少数极端热点 key。代价：需要知道热点 key 或全量加盐（全量加盐增加二次聚合成本）。
3. **Map join / Broadcast join**（治 JOIN 倾斜）：`dim_shop` 百万级可广播，`/*+ MAPJOIN(s) */` 或 Spark `broadcast(s)`，消除 reducer 端 JOIN 倾斜。代价：小表内存占用；对本题 GROUP BY 阶段倾斜无效——能区分这一点是关键。
4. **热点 key 分离处理**：把热点 key（如 shop_id IS NULL 或 Top10 商家）拆出来单独处理再 UNION ALL。代价：代码复杂、需维护热点名单。
5. **Spark 自适应**：`spark.sql.adaptive.skewJoin.enabled=true` 自动拆分倾斜分区。代价：依赖 AQE 版本，且只对 join 倾斜生效。

预判手段：上线前对小样本 `GROUP BY key` 统计 key 分布（如 `SELECT shop_id, COUNT(*) ... ORDER BY 2 DESC LIMIT 100` 看 Top key 占比）；数据画像常态化监控；大促等特殊日期提前做压测。

**评分细则**

- 4 分：准确区分 JOIN 倾斜与 GROUP BY 倾斜（能指出 map join 治不了本题 GROUP BY 倾斜）；给出 ≥3 种方案并讲清代价；预判手段具体可落地
- 3 分：给出 salting + map join 两种正确方案，但未区分阶段
- 2 分：只知道"加 reducer 数量"（错误认知：加 reducer 不解决单 key 倾斜）或只说出一种方案
- 1 分：认为"加内存/加资源"能解决倾斜

**追问线索**

1. 为什么增加 reducer 数量不能解决单 key 倾斜？（同一 key 永远 hash 到同一 reducer）
2. salt 的 N 怎么选？（热点 key 数据量 / 单 reducer 可处理量；过大增加二次聚合开销）
3. 如果倾斜 key 是 NULL（脏数据），最优解是什么？（过滤或随机化 NULL key，从源头治理优先于事后调优手段）

**典型错误**

- 把 `dim_shop` 广播当作通用解决方案 —— 本题瓶颈在 GROUP BY 阶段
- 建议 `set hive.exec.reducers.max` 调大 —— 对单 key 倾斜无效

---
