# TUNE-001 BigQuery 慢查询诊断与改写
- 难度：L2
- 适用级别：中级 / 高级
- 适用方言：BigQuery
- 考察点：列式引擎扫描成本模型、分区裁剪、JOIN 前过滤、成本量化意识
- 预计用时：25 分钟

**场景与题干**

背景（真实案例改编）：某业务看板每天定时执行 15 次，单次成本约 $4。监控显示该看板查询的**执行耗时分布**为：P75（75 分位）约 60 秒，P99（99 分位）约 84 分钟——即大多数执行一分钟内完成，但每 100 次中约有 1 次需要近一个半小时。表 `transactions` 按独立分区列 `dt`（DATE 类型，按天分区，由事件时间落库时生成）、按 `merchant_id` 聚簇；事件时间字段为 `created_at`（TIMESTAMP）。日增约 2000 万行（约 7GB），已积累多年历史（全表 TB 级）。以下是看板背后的查询：

```sql
SELECT
  t.merchant_id,
  m.merchant_name,
  m.country,
  COUNT(*) AS txn_cnt,
  SUM(t.amount) AS total_amount
FROM transactions t
JOIN merchants m
  ON t.merchant_id = m.merchant_id
WHERE t.status = 'SUCCESS'
  AND t.created_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 90 DAY)
  AND LOWER(m.merchant_name) LIKE '%global%'
GROUP BY t.merchant_id, m.merchant_name, m.country;
```

问题：1) 找出这个查询的所有性能/成本问题；2) 给出改写后的 SQL；3) 估算改写后的扫描量变化。

**参考答案**

问题清单（至少应答出前 4 条）：

1. **分区裁剪失效**：过滤条件打在 `created_at` 上，而分区列是 `dt`——对非分区列的过滤完全无法触发分区裁剪，全表（多年 TB 级）被扫描。修复：改用分区列过滤 `dt >= DATE_SUB(CURRENT_DATE(), INTERVAL 90 DAY)`。长尾现象（P75 60s vs P99 84 分钟）由此解释：每次执行都扫描远超所需的数据量，查询对 slot 资源争抢高度敏感，高峰期时延被成倍放大——长尾是症状，扫描量失控是病根。
2. **JOIN 前未过滤**：`status='SUCCESS'` 的过滤、90 天窗口应在 JOIN 前完成，减少 shuffle 数据量。
3. **维度表过滤发生在 JOIN 之后**：`LOWER(m.merchant_name) LIKE '%global%'` 前置通配符无法利用任何索引/聚簇，且应先对 `merchants` 做小表过滤再 JOIN（小表过滤后大概率可走 broadcast join）。
4. **扫描量与查询意图不匹配**：从单次成本反推实际计费扫描量——$3.95 ÷ $6.25/TiB ≈ 0.63 TiB（约 650GB）；而一个 90 天窗口、只取少数几列的查询，合理扫描量应远小于此（90 天 × 7GB ≈ 630GB 全行，列裁剪后仅数十 GB）。实际扫描量比列裁剪后的合理值高出一个数量级，说明裁剪未生效；应引导业务方使用聚合表（DWS 层）而非直接查询明细表。
5. 加分项：`GROUP BY t.merchant_id, m.merchant_name, m.country` 中后两列函数依赖于 merchant_id，可先按 merchant_id 聚合再 JOIN 维度表获取名称，进一步减少 JOIN 输入。

改写参考：

```sql
WITH succ AS (
  SELECT merchant_id, amount
  FROM transactions
  WHERE dt >= DATE_SUB(CURRENT_DATE(), INTERVAL 90 DAY)  -- 用分区列过滤，触发分区裁剪
    AND status = 'SUCCESS'
),
agg AS (
  SELECT merchant_id, COUNT(*) AS txn_cnt, SUM(amount) AS total_amount
  FROM succ
  GROUP BY merchant_id
),
m_filtered AS (
  SELECT merchant_id, merchant_name, country
  FROM merchants
  WHERE LOWER(merchant_name) LIKE '%global%'
)
SELECT a.merchant_id, m.merchant_name, m.country, a.txn_cnt, a.total_amount
FROM agg a
JOIN m_filtered m USING (merchant_id);
```

扫描量估算：改写前按案例实际扣费反推约 650GB/次（分区裁剪失效扫全表，靠列裁剪计费）；改写后分区裁剪生效，90 天窗口加列裁剪约数十 GB/次，成本下降约一个数量级；若进一步沉淀为 DWS 日聚合表，看板查询扫描量可降至 MB 级，成本再降 2-3 个数量级。

**评分细则**

- 4 分：发现分区裁剪失效（本题核心考点）+ JOIN 前过滤 + 能给出量化扫描量估算 + 主动提出"此类看板查询不应直接查询明细表，应有 DWS 聚合层"
- 3 分：发现 2-3 个问题并改写正确，但没有量化意识
- 2 分：仅泛泛提及"加过滤条件""减少 JOIN 数据量"，未发现分区问题
- 1 分：建议"加索引"或"升级 slot"，说明不理解列式 MPP 引擎

**追问线索**

1. BigQuery 里如何验证分区裁剪是否生效？（dry run 看 bytes processed / execution details）
2. 聚簇（clustering）在这个查询里起什么作用？什么情况下聚簇无效？（小分区、高基数列过滤之外的场景）
3. 如果业务坚持要查明细，如何控制成本？（自定义配额、billed bytes 上限、物化聚合 + 下钻分离）

**典型错误**

- 认为"WHERE 中包含时间条件即一定会发生裁剪" → 未注意到过滤的列（created_at）并不是分区列（dt）
- 把 LIKE 前置通配符当成主要瓶颈（它是问题但不是成本主因）

---
