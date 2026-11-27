# 示例：数字登记表（numbers.csv）——以下数据全部为虚构，仅示形式

```csv
number_id,metric_name,value,unit,definition,denominator,base_year,as_of,level,source_kind,source_file,source_locator,sha256,frozen_version,owner,status,notes,updated_at
N-0001,人均年收入,2.84,万元,家庭总收入/常住人口,NA,NA,2024-06,scenario,scenario,manuscript/paper.md,L123,0000…,v1,analyst,active,情景设定值；弹性 0.4,2026-01-01T09:00:00
N-0002,有效回收率,87.5,%,有效问卷/发放问卷,542,NA,2024-06,measured,measured,survey/recap.xlsx,Sheet1!B2,0000…,v1,analyst,active,,2026-01-01T09:00:00
N-0003,处理率,82,%,处理量/产生量,NA,2024,2024-12,official_stat,official_stat,stats/yearbook2025.pdf,p42,0000…,v1,analyst,active,,2026-01-01T09:00:00
```

要点：

- 同一 `metric_name + definition + base_year + frozen_version` 只允许一个 active 值；
- 替换值时旧行标 `superseded` 并新增行，禁止原地改值；
- 区间写法：`value` 列用 `low..high`（如 `10.2..12.8`）；
- `level` 必须是 profile 证据等级 id。
