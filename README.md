# 小红书公开信号选题雷达

这是一个以 GitHub Actions 为运行中心的私有仓库模板：每天从正式搜索 API 收集公开搜索结果和人工提交链接，每周用可复现的本地算法生成带证据的选题周报。AI 只是在人工明确开启时润色已经达到门槛的选题，不参与基础计数、聚类或评分。

> 当前交付只是本地隔离 Git worktree，没有配置 remote，也不是用户的 GitHub 仓库；看到这些文件不代表已经部署、启用定时任务或产生真实业务效果。下面的 GitHub 操作必须在用户自己的私有 GitHub 仓库中完成。

## 先看边界

允许的输入只有：有正式接口与条款的正式搜索 API、人工提交的公开链接及非敏感观察、当前账号已明确授权的数据。当前代码实现的自动来源是 Brave Search API；采集器只消费搜索 API 返回值，不跟随结果链接。

硬性禁区：

- 不登录小红书，不保存或使用 Cookie、账号 token、设备标识或登录态。
- 不直接请求小红书搜索页或推荐页，不直接请求小红书笔记详情页。
- 不使用代理池、验证码识别、接口签名绕过、模拟 App 或浏览器自动化规避限制。
- 不采集完整正文、图片、视频、评论或作者个人资料；不采集站内点赞、收藏等互动指标。
- 不把他人内容改写成可冒充原创的成稿，不自动发布小红书内容。
- 公开搜索关注度不等于小红书站内真实热度或爆款概率，也不能据此承诺收入、招生或转化。

平台或 provider 条款一旦变化，先把 `config/compliance.yml` 中的 YAML 布尔值 `collection_enabled: false` 提交到默认分支，再调查；停止采集，不要改为直抓小红书页面。带引号的 `"false"` 会被拒绝，不会被误当作关闭开关。

## 1. 建立你自己的私有仓库

先在 GitHub 创建一个空的 **Private** repository，不要预先添加 README、`.gitignore` 或 license。然后在当前完整实现所在 worktree 检查 HEAD、工作区和 remote；以下占位符必须替换为你自己的账号和仓库：

```bash
git log -1 --oneline
git status --short --branch
git remote -v
git remote add origin git@github.com:YOUR_ACCOUNT/xhs-topic-radar.git
git push -u origin HEAD:main
```

先用 `git log -1 --oneline` 确认 HEAD 是刚刚审阅过的完整实现，用 `git status --short --branch` 确认当前分支和未提交改动都符合预期。`git remote -v` 如果已经显示别人的地址，立即停止，不要把代码或数据推到该地址。上述 push 明确把当前 HEAD 写到新远端的 `main`，不会修改本地分支名，也不依赖另一个 worktree 中可能存在且不完整的本地 `main`。确认 GitHub 页面显示 **Private**、默认分支为 `main`，并能看到 `.github/workflows/` 后，才进入下一步。本项目不会替你创建仓库、设置 remote 或 push。

## 2. GitHub 设置

### Secrets

在仓库的 **Settings → Secrets and variables → Actions** 新建 repository secret：

- `BRAVE_SEARCH_API_KEY`：日采集必需，只填 secret 值，不要写进 `.env`、YAML、Issue 或日志。
- `OPENAI_API_KEY`：可选，仅手动 AI 增强使用；默认和定时周报均不需要。

本地 shell 也只临时设置环境变量，例如 `export BRAVE_SEARCH_API_KEY=...`；不要提交真实值。`.env.example` 只有空变量名。

### Actions 权限与 labels

在 **Settings → Actions → General → Workflow permissions** 选择允许 `GITHUB_TOKEN` 写仓库的选项。两个 workflow 自己进一步收窄权限：

- `collect.yml`：`contents: write`、`issues: read`。
- `weekly-report.yml`：`contents: write`、`issues: write`。

启用前必须在仓库创建两个拼写完全一致的 label：`source-link` 和 `weekly-report`。可在 **Issues → Labels** 创建，也可在已经登录正确仓库的 GitHub CLI 中执行：

```bash
gh label create source-link --description "维护者审核通过、允许采集的公开来源链接"
gh label create weekly-report --description "自动生成的选题周报"
```

缺少任一 label 时，相应 workflow 会给出可操作错误并停止，不会静默漏采或无标签发布。先确认当前 `gh repo view` 指向你自己的 private repo，再运行以上命令。

## 3. 调整保守示例配置

- `config/keywords.yml`：`topics` 是公开搜索主题，`exclude_terms` 当前只会被配置加载器读取，尚未接入查询构造或结果过滤；`max_queries_per_day` 限制每天的查询组合数，当前示例为 12。需要排除词生效时先补实现与 fixture 测试，不要把配置存在误认为已经过滤。
- `config/audience.yml`：只写受众类别和合规转化承接，不写姓名、联系方式、客户名单或承诺效果的话术。v1 的所有确定性选题卡只使用 `audiences` 列表第一项，也只使用 `conversion_paths` 列表第一项；后续项暂不参与生成，修改或重排第一项才会改变当前输出。
- `config/compliance.yml`：允许域名、标题/摘要长度、90 天保留期和真实停止开关。`collection_enabled` 的实际位置就在这个文件，不在 Actions Variables。

改动后先跑：

```bash
python -m pytest tests/test_config.py tests/test_compliance.py -v
```

## 4. 本地安装与运行

要求 Python 3.12。开发、测试和可选 AI 依赖按 Actions 审阅过的约束一次安装：

```bash
python -m pip install -c .github/workflows/constraints.txt -e '.[dev,ai]'
```

只运行基础功能可用 `python -m pip install -e .`；默认路径不调用 OpenAI。

### 日采集

```bash
export BRAVE_SEARCH_API_KEY=YOUR_LOCAL_SECRET
xhs-radar collect --root .
```

成功输出 `queries=... seen=... added=...`，并写入 `data/raw/YYYY-MM-DD.jsonl`。分区日期使用 Asia/Shanghai 日历日期。未设置 key 时状态码为 2；关闭开关时输出 `collection_disabled=true`，不构造或调用 provider。

一次采集返回内部 `CollectionSummary`，包含 `queries_run`、`records_seen`、`records_added`、`expired_partitions_removed` 和 `provider_failures`。它不提供 API 用量；不要从这些字段编造缺失指标。

### 周报

```bash
xhs-radar weekly-report --root . --as-of YYYY-MM-DD --no-ai
```

把 `YYYY-MM-DD` 换成有效日期，例如 `2026-07-20`。默认、不写 AI 参数以及显式 `--no-ai` 都走确定性路径；若确需本地 AI 增强，先设置 `OPENAI_API_KEY`，再显式使用 `--ai`。AI 失败或输出不合格时保守回退到确定性模板，不降低证据门槛。

输入与输出：

| 路径 | 用途 |
|---|---|
| `config/*.yml` | 关键词、受众和合规策略 |
| `data/manual/links.csv` | 可选人工 CSV 输入 |
| `data/manual/issues.json` | workflow 临时导出的 Issue JSON；已被 gitignore |
| `data/raw/YYYY-MM-DD.jsonl` | 按观察日分区的最小原始记录；90 天保留 |
| `data/deletions/url-tombstones.jsonl` | 只保存规范 URL 的 SHA-256、删除时间与范围，不保存被删 URL 明文；阻止未来重新导入 |
| `data/processed/YYYY-MM-DD-topics.json` | 某分析日的派生主题快照 |
| `reports/latest.md` | 最新报告 |
| `reports/weekly/YYYY-Www.md` | ISO 周历史报告，例如 `2026-W30.md` |

processed、latest、weekly 三个产物会先全部准备，再逐文件原子替换；这是逐文件原子替换，不是跨三个文件的事务。若替换阶段中断，文件可能短暂属于不同批次；修复权限/空间后，重新运行同一条 `weekly-report` 命令即可幂等恢复一致。

## 5. 人工公开链接

仓库已经包含 `.github/ISSUE_TEMPLATE/submit-link.yml`。在 **Issues → New issue → 提交公开内容链接** 中填写公开链接、关键词和可选备注。Issue Form 不会自动添加 `source-link`；它只是待审核队列。维护者审核通过后，才人工添加 `source-link`，日 workflow 才会导入。只提交 `https://www.xiaohongshu.com/...` 公开链接，不粘贴全文、个人信息或登录材料。

如仓库策略不显示 Issue Form，可创建标准 issue，正文格式必须保持标题行；同样要由维护者审核通过后再添加 `source-link`：

```markdown
### URL
https://www.xiaohongshu.com/explore/EXAMPLE

### Keyword
内容选题方法

### Note
人工观察到的简短非敏感主题，不粘贴正文。
```

日 workflow 只导出 open 且带 `source-link` 的 issue 到 JSON 文件，再交给严格 parser；不会执行标题、正文或 URL。也可写 CSV：

```csv
url,keyword,note,observed_at
https://www.xiaohongshu.com/explore/EXAMPLE,内容选题方法,简短公开观察,2026-07-18T08:30:00+08:00
```

两种人工入口都只记录提交内容，不自动打开 URL 补详情。

## 6. GitHub Actions 运行方式

- 日 collect：每天 08:30（Asia/Shanghai），也可在 **Actions → Collect public signals → Run workflow** 手动运行。
- 周 weekly-report：每周一 09:00（Asia/Shanghai），也可手动填写 `as_of`。
- 定时周报始终使用 `--no-ai`。只有手动 `workflow_dispatch` 明确把 `use_ai` 设为 true，才安装 AI 依赖并读取 `OPENAI_API_KEY`。
- 两个 workflow 共享默认分支并发锁，不互相覆盖；提交前 fetch/rebase，最多尝试 push 三次，不 force-push。冲突时停止，人工处理后重跑。

首次启用建议依次手动运行 collect 和 weekly-report，检查 Actions 日志、提交的 `data/raw`/`data/processed`/`reports` 以及当周 `weekly-report` issue，再依赖定时调度。界面显示 workflow 被禁用时先恢复 Actions，再手动补跑；不要假设 GitHub 会自动补齐错过的计划运行。

## 7. 评分、置信度与证据

分析入口先按 `record_id` 去重，再把时间转换为 Asia/Shanghai 日期，只保留含分析日在内的最近 35 个 Asia/Shanghai 日历日期。最近 7 天与前 28 天互不重叠。同一观察身份按首次写入保留；身份由来源类型、规范 provider、规范 URL、上海日期和 query 组成，不同规范 URL或不同来源不会因同日同词互相覆盖。

环比公式严格为 `(近7天 - 前28天周均) / max(前28天周均, 1)`，结果 clamp 到 `[-1, 5]`。前 28 天周均为 0 时标记为 `new`（报告中归入“首次出现”），不把除零结果包装成精确增长率。

公开关注度分数由频次、环比、查询覆盖、平均排名和来源多样性在当周主题内归一化后加权得到。来源多样性按独立公开来源文档（规范 URL）计数，provider 多样性是单独的修正维度；只有一个 provider 时多样性得分封顶。主题 ID 使用稳定语义指纹，不随同一主题正常新增或移出一条观察记录而改变。它衡量搜索索引中的相对公开信号，不能外推站内互动或内容表现。

证据门槛：

- high：至少 2 个独立规范 URL、3 个查询、3 个观察日、10 条记录。
- medium：至少 2 个查询、2 个观察日、5 条记录。
- low：其余情况；低置信度主题只进入观察列表，不生成选题卡，不调用 AI。
- 卡片还必须有与主题一致、可安全发布的证据 URL；无证据、主题关联缺失或 AI 改动受保护事实时丢弃或回退。报告会中和外部文本里的 GitHub mention，避免 `@user` 或 `@org/team` 触发通知。

聚类最多接收 1,000 条唯一记录，同时限制为 700,000 个字符、2,100,000 个 UTF-8 字节、16,384 维和 2,100,000 个非零项；超过任一边界会给出可操作错误并停止，而不是尝试耗尽 Actions 内存。这个保守边界是安全阀，不是吞吐量或时限保证。

## 8. 删除与保留

`retention_days: 90` 在日采集完成时保留“含今天在内”的 90 个 Asia/Shanghai 日历日期，并先把旧 UTC 命名分区安全重分区。它不是每晚独立清理任务；如果长期关闭采集，过期分区会留到下一次成功 collect，或由维护者人工审核处理。

删除必须从人工输入一直闭环到全部历史派生产物。先把目标设置为系统实际保存的规范化 URL（绝对 HTTPS、没有 query 或 fragment），所有变量引用都保留双引号：

```bash
URL='https://www.xiaohongshu.com/explore/EXAMPLE'
rg --line-number --fixed-strings -- "$URL" data/manual data/raw data/processed reports || true
```

第一步，先阻止再次导入：

- 如果来源是 GitHub Issue，人工核对 issue 编号后，关闭对应的 open `source-link` Issue，或移除 `source-link` label。二选一即可；不要把可能敏感的删除说明贴到公开正文。

  ```bash
  ISSUE_NUMBER='123'
  gh issue close "$ISSUE_NUMBER" --reason "not planned"
  # 或者保持 Issue open，但让 collect 不再导出它：
  gh issue edit "$ISSUE_NUMBER" --remove-label source-link
  ```

- 如果来源是 CSV，用编辑器从 `data/manual/links.csv` 删除匹配 URL 的精确行，不要按模糊文本批量删行。若两个入口都有记录，两处都要处理。
- `data/manual/issues.json` 只是忽略提交的临时导出；编辑它不能关闭源头。关闭 Issue 或移除 label 后可重新执行下面的导出刷新本地文件；`data/manual/issues.json` 会在下次 collect workflow 被重新导出覆盖。

  ```bash
  gh issue list --label source-link --state open --json number,title,body,createdAt > data/manual/issues.json
  ```

第二步，从所有 raw 日期分区删除规范化 URL，并写入只含 URL 哈希的耐久墓碑：

```bash
xhs-radar delete-url --root . --url "$URL"
```

URL 哈希墓碑位于 `data/deletions/url-tombstones.jsonl`。后续正式搜索 API、CSV 或 Issue 即使再次返回同一规范 URL，也会在写入前被过滤；墓碑不保存被删 URL 明文。仍应移除 Issue/CSV 源头，便于审计并减少无效输入。

第三步，识别每一个仍包含该 URL 的 processed snapshot 和历史周报；单次重跑不能清理全部历史制品：

```bash
rg --files-with-matches --fixed-strings -- "$URL" data/processed reports/weekly reports/latest.md || true
```

对输出的每一个文件逐个处理。`data/processed/YYYY-MM-DD-topics.json` 的文件名给出 `as-of`；历史周报首行也写有报告日期。需要保留历史时，逐个按对应 `as-of` 重建，并把希望成为 latest 的最近日期放在最后运行：

```bash
AS_OF='YYYY-MM-DD'
xhs-radar weekly-report --root . --as-of "$AS_OF" --no-ai
```

如果政策要求不再保留某个派生产物，可以删除一个已明确核对、无需保留的派生文件；一次只设置一个精确路径，路径必须来自上一条 `rg` 的人工核对结果，不使用 glob：

```bash
DERIVED_FILE='data/processed/YYYY-MM-DD-topics.json'
git rm -- "$DERIVED_FILE"
```

重复“查找—逐个重建或删除”，直到 processed、所有历史周报和 latest 都不再包含 URL。先对本地输入、raw 和派生路径做硬检查；下面命令必须没有输出且进入 `else`：

```bash
if rg --fixed-strings -- "$URL" data/manual data/raw data/processed reports; then
  echo "仍有 URL 残留；继续逐个处理，不要提交。" >&2
  exit 1
else
  echo "本地 URL 检查已通过。"
fi
```

第四步，同步已发布的 GitHub `weekly-report` Issue。先确认 `gh repo view` 指向正确的私有仓库；以下流程把 Issue 元数据当 JSON 数据处理，不把标题或正文插入 shell：

```bash
ISSUES_JSON="${TMPDIR:-/tmp}/xhs-radar-weekly-issues-$$.json"
AFFECTED_TSV="${TMPDIR:-/tmp}/xhs-radar-affected-weekly-$$.tsv"
RETRACTION_BODY="${TMPDIR:-/tmp}/xhs-radar-retraction-$$.md"
trap 'rm -f -- "$ISSUES_JSON" "$AFFECTED_TSV" "$RETRACTION_BODY"' EXIT

gh issue list --label weekly-report --state all --limit 1000 --json number,title,body > "$ISSUES_JSON"
URL="$URL" ISSUES_JSON="$ISSUES_JSON" python - <<'PY' > "$AFFECTED_TSV"
import json
import os
import re

with open(os.environ["ISSUES_JSON"], encoding="utf-8") as handle:
    issues = json.load(handle)
if not isinstance(issues, list):
    raise SystemExit("weekly issue export must be a JSON list")
pattern = re.compile(r"选题周报 ([0-9]{4}-W[0-9]{2})")
for issue in issues:
    if not isinstance(issue, dict):
        raise SystemExit("weekly issue entry must be an object")
    number, title, body = issue.get("number"), issue.get("title"), issue.get("body")
    match = pattern.fullmatch(title) if isinstance(title, str) else None
    if (
        isinstance(number, int)
        and not isinstance(number, bool)
        and number > 0
        and match
        and isinstance(body, str)
        and os.environ["URL"] in body
    ):
        print(f"{number}\t{match.group(1)}")
PY

while IFS=$'\t' read -r ISSUE_NUMBER WEEK_KEY; do
  [[ "$ISSUE_NUMBER" =~ ^[1-9][0-9]*$ ]] || exit 1
  [[ "$WEEK_KEY" =~ ^[0-9]{4}-W[0-9]{2}$ ]] || exit 1
  REPORT_PATH="reports/weekly/${WEEK_KEY}.md"
  if [[ -f "$REPORT_PATH" ]]; then
    gh issue edit "$ISSUE_NUMBER" --body-file "$REPORT_PATH"
  else
    printf '# 历史周报已撤回\n\n该周报因来源删除请求已撤回。\n' > "$RETRACTION_BODY"
    gh issue edit "$ISSUE_NUMBER" --body-file "$RETRACTION_BODY"
    gh issue close "$ISSUE_NUMBER" --reason "not planned"
  fi
done < "$AFFECTED_TSV"

gh issue list --label weekly-report --state all --limit 1000 --json number,title,body > "$ISSUES_JSON"
URL="$URL" ISSUES_JSON="$ISSUES_JSON" python - <<'PY'
import json
import os

with open(os.environ["ISSUES_JSON"], encoding="utf-8") as handle:
    issues = json.load(handle)
if not isinstance(issues, list):
    raise SystemExit("weekly issue export must be a JSON list")
remaining = [
    issue.get("number")
    for issue in issues
    if isinstance(issue, dict)
    and isinstance(issue.get("body"), str)
    and os.environ["URL"] in issue["body"]
]
if remaining:
    raise SystemExit("GitHub weekly issues still contain the requested URL")
print("GitHub 侧零残留检查已通过。")
PY
```

只有本地与 GitHub 侧零残留都通过后，才检查并提交精确变更：

```bash
git status --short
git diff -- data/manual data/raw data/deletions data/processed reports
git add -- data/raw data/deletions data/processed reports
# 仅当 CSV 确实存在并已修改时：git add -- data/manual/links.csv
git commit -m "data: remove requested source and regenerate all affected reports"
git push
```

`delete-url` 会事务性修改 raw 和 URL 哈希墓碑，但不会自动修改外部 GitHub Issue 或全部历史派生文件；Issue/CSV、全部历史派生文件、本地与 GitHub 侧零残留检查缺一不可。无效 URL 会返回状态码 2 和简洁错误，不会输出 traceback。

## 9. 故障处理矩阵

| 情况 | 判断与动作 | 禁止的替代方案 |
|---|---|---|
| 缺少 `BRAVE_SEARCH_API_KEY` | collect 返回 2。停止采集，在 Actions Secrets 添加/更正 key 后手动重跑。 | 不要把 key 写进仓库，也不要改为直抓小红书页面。 |
| HTTP 401 | key 无效、权限或订阅不匹配。停止采集，去 provider 控制台核对凭据与套餐；确认后重跑。 | 不换用 Cookie、登录态或非官方接口。 |
| HTTP 429 | 最多三次总尝试后失败。等待配额窗口恢复或降低配置查询量，再手动重跑。 | 不使用代理池或网页抓取绕过限额。 |
| 响应结构错误 | 当前 adapter 对缺失/错误类型的结果容器返回空列表。停止采集，保留原数据，先用脱敏 fixture 更新 adapter/tests。 | 不记录完整响应，不直抓结果详情。 |
| 空结果 | 不写假数据、不降低门槛；检查关键词、allowlist 和 provider 状态，等待下一窗口复核。 | 不为了凑周报补抓正文。 |
| AI 不可用 | 定时任务不受影响；手动 AI 路径保留确定性卡片，检查 secret/配额后可重跑。 | 不让 AI 生成没有本地统计和证据的新事实。 |
| 定时任务未运行 | 检查 Actions 是否被禁用、默认分支是否含 workflow、两个 label 与权限是否就绪；恢复后用 workflow_dispatch 手动补跑。 | 不假设自动补跑，不并行手改同一批数据。 |
| 删除请求 | 按上节完整闭环：先停用 Issue/CSV 输入，再写墓碑并删 raw，逐个重建或删除本地历史派生文件，再更新已发布的远端周报 Issue；本地与 GitHub 侧零残留后才提交。 | 不只删报告或只关链接，也不要误以为一次周报重跑会清完历史。 |

所有 provider 失败都遵循 stop/wait：停止或等待，保留上一批已提交产物，查明原因后重跑；不推荐直抓。

## 10. 四周验证，不做效果保证

在增加第二 provider、看板或授权数据服务前，连续 4 周按固定配置运行。每周人工记录：

- 是否产出每周至少 3 个达到 medium/high、证据可追溯且与受众匹配的待测试选题；不足也如实记 0。
- 证据可追溯率：抽查卡片能否从 URL 回到公开来源，目标 100%。
- 定时成功率、provider/AI/推送失败次数，以及从失败到安全恢复的时间。
- 人工采用率：建议中有多少进入人工创作测试；只记录选择，不把采用当成效果。
- 发布后由人工回填的浏览、收藏、咨询等结果；这些不是自动采集的站内数据，也不反向伪造“爆款概率”。
- 误导性表述、无证据卡、删除后残留引用和合规事故数量，目标均为 0。

停止条件：出现条款冲突、未授权数据、secret 泄露、删除无法闭环、持续误导性表述，或成本/失败率超过团队预先接受范围时，立即关闭 `collection_enabled` 并暂停。四周后若不能稳定产生可测试且可追溯的选题，就停止扩容并复盘关键词、受众与数据来源。本项目不保证爆款、收入、招生量或转化效果。

## 11. 测试与离线 smoke

完整验证：

```bash
python -m pytest --cov=xhs_radar --cov-report=term-missing -v
python -m compileall -q src
```

测试必须只用 fixtures，不连接外部服务。`tests/conftest.py` 会自动阻断 IPv4/IPv6 DNS 与连接；新增测试若意外联网应立即失败。离线 smoke：

```bash
smoke_root="$(mktemp -d)"
mkdir -p "$smoke_root/config" "$smoke_root/data/raw" "$smoke_root/data/processed" "$smoke_root/reports/weekly"
cp config/*.yml "$smoke_root/config/"
cp tests/fixtures/sample_records.jsonl "$smoke_root/data/raw/2026-07-18.jsonl"
xhs-radar weekly-report --root "$smoke_root" --as-of 2026-07-20 --no-ai
test -s "$smoke_root/reports/latest.md"
test -s "$smoke_root/reports/weekly/2026-W30.md"
```

这个 smoke 只读仓库 fixture，并且 `--no-ai`；不要为 smoke 设置 API key。

## 12. 当前已知残余限制

这些是仍需后续测试或产品决策的事实，不能写成已完成：

- `exclude_terms` 尚未参与查询或结果过滤；当前只能通过保守 topics 和人工审核控制范围。
- URL admission 只验证 HTTPS、主机 allowlist、凭据和端口；尚未把小红书路径收窄到特定公开笔记路径。系统不会跟随链接，但维护者仍应在加 `source-link` 前审核。
- 聚类最多接收 1,000 条唯一记录，并有 700,000 个字符、2,100,000 个 UTF-8 字节、16,384 维和 2,100,000 个非零项的硬上限。这些边界用于安全失败，不代表大规模性能承诺。
- AI 在线请求未在测试中执行；离线测试验证关闭、失败、受保护字段、结构和一组有界的无证据断言回退，但不能把词法/语法防线宣称为自然语言事实证明。疑似断言优先回退到确定性卡片。
- raw 多分区写入/删除有 prepare、fsync、回滚和临时文件清理；但进程在极端崩溃或回滚本身失败时仍可能需要显式恢复。不要在错误状态下提交数据。
- processed、latest、weekly 会全部准备后再逐文件替换，但不是跨三个周报产物的强事务；替换阶段中断后需要按同一 `as-of` 重跑恢复。
- 已发布 GitHub Issue 是外部派生物，不会随本地 `git push` 自动更新；删除请求必须执行上文 GitHub 侧步骤并复核。

这些限制不放宽合规边界。遇到不确定情况，优先停止采集、保留已有可审计数据，并通过 fixture 重现后再修改代码。
