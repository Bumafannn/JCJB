# JadeWatch 自动爬取 + iPhone 推送配置指南（免开浏览器）

本指南提供两种免开浏览器自动监控并推送到 iPhone（Bark）的方案：
- **方案一（首选）：GitHub Actions 免费云端 24 小时自动运行** —— 电脑关机、不用装 Python 也能持续爬取火脉并推送到 iPhone。
- **方案二（备选 / 记账搭配）：Windows 本机后台静默运行** —— 不弹浏览器、不占黑框窗口，重启自动记住 Bark 推送密钥。

---

## 第一步：iPhone 获取 Bark 推送 Key（约 1 分钟）

1. 在 iPhone 的 **App Store** 搜索并安装免费 App：**Bark - 给你的手机发推送**。
2. 打开 Bark，允许接收通知（建议在 iPhone 系统设置 → 通知 → Bark 中允许「时效性通知」，这样触发卖出/急跌信号时不易漏看）。
3. 在 Bark 首页复制你的专属链接（形如 `https://api.day.app/AbCdEf123456/`）或其中的设备 Key（`AbCdEf123456`）。
   - 本程序**同时兼容直接粘贴整条链接或纯 Key**。
   - 请勿把 Bark Key 分享给他人或直接写进公开代码文件。

---

## 方案一（推荐）：免费云端 24 小时运行（GitHub Actions）

### 为什么选公开仓库 + Secrets？
- GitHub Actions 对 **Public（公开）仓库完全免费且不限运行时长**（Private 私有仓库每月仅 2,000 分钟，每 5 分钟运行一次会超额）。
- 你的 **Bark Key 存放在 GitHub 加密 Secrets** 中，不会被任何人看到；本仓库的 `.gitignore` 也屏蔽了 `data/` 账本与密钥文件。
- 如果你连自己的目标价和费率都不想在公开仓库显示，也可以把自定义配置放进 Secret `JADE_CONFIG_JSON`（详见下方）。

### 配置步骤（约 3 分钟）

1. **创建 GitHub 仓库**
   - 登录 [GitHub](https://github.com/)，点击右上角 `+` → `New repository`。
   - 仓库名随便填（如 `jadewatch-monitor`），选择 **Public**，点击 `Create repository`。

2. **上传 JadeWatch 代码文件**
   - 如果电脑安装了 Git，可直接在 JadeWatch 文件夹执行初始化并推送；
   - **如果电脑没装 Git，直接用网页上传**：
     1. 点击仓库页面的 `uploading an existing file`，把 JadeWatch 文件夹里的所有代码文件拖进去（注意不要上传 `data/` 文件夹）并提交。
     2. **关键检查**：浏览器拖拽有时会忽略隐藏文件夹 `.github`。上传后检查仓库里是否有 `.github/workflows/jadewatch.yml`；如果没有，点击 `Add file` → `Create new file`，文件名直接输入 `.github/workflows/jadewatch.yml`，把本地同名文件内容复制粘贴进去保存即可。

3. **填入 Bark 推送密钥（Secrets）**
   - 打开仓库的 `Settings` → 左侧 `Secrets and variables` → `Actions` → 点击 `New repository secret`。
   - `Name` 填：`BARK_KEY`
   - `Secret` 填：第一步在 iPhone Bark 里复制的 Key 或链接。
   - 点击 `Add secret` 保存。

4. **立即测试（验证云端爬取 + iPhone 推送）**
   - 点击仓库顶部的 `Actions` 标签页（如果提示启用 Workflows，点击 `I understand my workflows, go ahead and enable them`）。
   - 左侧点 `JadeWatch Cloud Monitor` → 右侧点 `Run workflow`。
   - 勾选 **`立即抓取最新行情并发送一条 Bark 测试推送到 iPhone`** → 点击绿色 `Run workflow` 按钮。
   - 等待约 15~25 秒，iPhone 就会收到一条标题为 **`璞玉监控 · 云端测试推送`** 的通知，里面带有**悠悠有品 / ECO / 网易 BUFF / C5GAME** 的最新求购、在售和扣费后每把净得！点开通知还能直接跳转火脉页面核价。

5. **之后就完全自动运行了**
   - 工作流默认每 5 分钟自动抓取一次火脉公开页，通过 GitHub Actions Cache 自动保留近 26 小时报价走势和提醒去重状态。
   - 当满足以下任一条件时自动推送到 iPhone（附四平台实时报价与净得）：
     - **首档 / 第二档达标**（同一平台连续两次不同更新时间净得达标）
     - **持续走弱备用滚仓信号**（多数平台 15~45 分钟连跌 3 次且跌幅 ≥ 1%）
     - **多平台急跌复核**（30 分钟跌 ≥ 3% 且 2 小时跌 ≥ 6%）
     - **低于净回款底线风险预警**（默认每 4 小时最多复核一次，避免整夜刷屏）
     - **期初库存预计到期解锁提醒**
     - **连续 3 次抓取失败告警**

### 可选进阶：彻底解决 GitHub Actions 定时延迟
GitHub 免费 `cron` 在高峰期偶尔会延迟 10~25 分钟，且仓库 60 天无提交会自动暂停定时任务。如果你希望**精准每 5 分钟准点跑且永不暂停**：
1. 在 GitHub 右上角头像 → `Settings` → `Developer settings` → `Personal access tokens` → `Fine-grained tokens` 生成一个仅对该仓库有 `Actions: Read and write` 权限的 Token。
2. 注册免费的 [cron-job.org](https://cron-job.org/)，新建一个每 5 分钟执行的任务：
   - URL：`https://api.github.com/repos/你的用户名/你的仓库名/actions/workflows/jadewatch.yml/dispatches`
   - Request Method：`POST`
   - Headers：
     - `Authorization`: `Bearer 你的Token`
     - `Accept`: `application/vnd.github+json`
     - `Content-Type`: `application/json`
   - Body：`{"ref":"main"}`

---

## 自定义目标价、费率与免打扰时段

打开 [cloud_config.json](cloud_config.json) 即可修改（金额单位为元，费率单位为百分数）：
- `exit_net_yuan`: 首档净卖出提醒线（默认 `378.0` 元）
- `sell_net_yuan`: 第二档净卖出提醒线（默认 `398.0` 元）
- `danger_yuan`: 风险预警底线（默认 `368.0` 元）
- `cashout`: `true` 按提现后净得计算，`false` 按留在平台余额计算
- `risk_cooldown_minutes`: 持续低于风险线时的提醒间隔（默认 `240` 分钟，即 4 小时）
- `quiet_hours`: 夜间免打扰时段（如 `"01:00-08:00"`，配合 `timezone_offset_hours`：日本时间填 `9`，北京时间填 `8`；仅延缓风险/异常提示，达标卖出/急跌信号仍会第一时间送达）
- `fees`: 四家平台的卖出费、提现费和最低提现费（请按本人平台结算页核实后调整）

> **隐私保护提示**：如果你不想在公开仓库暴露修改后的目标价或费率，可以不改 `cloud_config.json`，而是把修改后的 JSON 内容直接存到 GitHub Secret `JADE_CONFIG_JSON` 中，程序运行时会自动优先使用 Secret 里的配置。

---

## 方案二（备选）：Windows 本机无浏览器后台静默运行

如果云端不方便，或者你在电脑上同时使用完整账本功能：

1. **安装 Python 3.10+**（若电脑尚未安装）：前往 [python.org/downloads/windows](https://www.python.org/downloads/windows/) 安装，安装界面务必勾选 **`Add python.exe to PATH`**。
2. **保存 Bark Key（只需一次，重启不丢失）**：
   - 方法 A：在 JadeWatch 文件夹下新建 `data` 文件夹，在里面新建文本文件 `bark.key`，粘贴你的 Bark Key 或链接并保存。
   - 方法 B：运行一次 `Start.cmd`，在网页「设置」→「推送到 iPhone（Bark）」填入 Key 并保存（同时核对四家费率并勾选「已核对」）。
3. **无浏览器后台启动**：
   - 双击 **`Start-Background.vbs`**：完全静默后台运行（不弹浏览器、不显示命令行黑框）。
   - 想看终端日志但不开浏览器：双击 **`Start-Headless.cmd`**。
   - 停止后台运行：双击 **`Stop-Background.cmd`**。
   - 平时需要记账或查走势图时，先停止后台再双击原来的 `Start.cmd` 打开网页即可（账本数据共用 `data/jade.sqlite3`）。
