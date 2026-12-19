# jobintel · 招聘 JD 采集与分析工具

零依赖（只用 Python 标准库），一条命令采集、分析、出报告。

## 快速开始

```bash
cd scripts/jobintel

# 采集（默认腾讯 + 网易社招公开接口）
python jobintel.py collect --keywords Java,Python,数据开发 --pages 3

# 看看库里有多少
python jobintel.py stats

# 出报告
python jobintel.py report
```

岗位库和报告属于个人数据，默认放在技能目录下的 `workspace/jobintel/`（已被 `.gitignore` 排除）。
想放到别处，加 `--workspace <目录>`（写在子命令前后都行），或者设置环境变量 `JOBPREP_WORKSPACE`。

## 命令

| 命令 | 作用 |
|---|---|
| `collect --keywords A,B --sources tencent,netease --pages 3` | 采集并入库（按 source+job_id 去重） |
| `import --file raw.json` | 导入外部数据（招聘网站手动导出、你自己整理的 JD 都行） |
| `report [--out path]` | 生成 markdown 报告，默认 `<工作区>/jobintel/reports/report.md` |
| `stats` | 看库里有几条 |

## 「你是否有」这一列

报告里的「你是否有」和「技能缺口」两处，依据的是**工作区 `profile.json` 的 `skills`**——你确实掌握的技能。
（旧版本把这份清单放在 `config.json` 的 `my_skills`，现在仍然兼容，但推荐统一写进 `profile.json`。）

## 加数据源

在 `jobintel.py` 的 `COLLECTORS` 里加一个函数，返回统一字段：

```python
{
  "source": "...", "job_id": "...", "title": "...", "company": "...",
  "city": "...", "category": "...", "education": "...", "work_years": "...",
  "text": "岗位职责+任职要求全文", "url": "...", "updated_at": "...", "keyword": "..."
}
```

## 改技能词典

编辑 `skills.json`：`skills` 是识别词典（名称 + 别名 + 类别），可以增删。

## 它的局限（出报告前先读）

- **只内置两家大厂。** 招聘网站（BOSS / 猎聘 / 51job）都有验证码和登录墙，直接抓会失败。大厂的公开接口稳定，适合看「行业在要什么」的基准，但**偏向大厂**，不代表中小公司。
- **中小公司数据靠 `import`。** 把你在浏览器里复制的 JD 文本整理成 JSON 导入即可。
- **标题过滤是按技术岗写的。** 出报告时会用职位名过滤掉美术、运营、销售等非技术岗；目标不是技术岗的话，改 `jobintel.py` 里的 `TECH_OK` / `TECH_NO`，或者只用 `import` 导入你自己筛过的数据。
- 样本量小的时候只能看趋势，不要做统计推断。
