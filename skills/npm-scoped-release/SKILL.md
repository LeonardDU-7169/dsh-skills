---
name: npm-scoped-release
description: "Publish or update npm packages / DSH plugins to the npm registry (scoped-first, staged publishing flow): token safety, content audit, stage publish + web approval, EOTP web-auth fallback, unpublish and rename migration, DSH update-detection source requirements. Use when the user asks to publish an npm package or DSH plugin, hit npm publish errors (EOTP/E403/E_STAGE_REQUIRED/ERESOLVE/404), or unpublish/migrate an npm package."
argument-hint: "[package-dir] [--unpublish]"
license: MIT
metadata:
  version: "1.0.1"
  category: publishing
  scope: npm, dsh-plugins
---

# npm 包发布流程（作用域优先 · 分级发布）

> 本 skill 沉淀自 2026-11 的真实发布实战（含一次 ERESOLVE、EOTP、作用域改名迁移与撤销全程）。
> 所有账户信息由调用时提供，**绝不硬编码**账户名与令牌。

## 输入参数（开始前必须向使用者索取）

| 参数 | 说明 |
|---|---|
| npm token | granular 类型（Packages and scopes: Read and write）即可覆盖暂存与直发——**staging 对任意可写 token 开放**，无需为分级发布另取 token |
| npm 用户名 | 用于 `npm whoami` 核验 |
| 包名 | **默认作用域形式** `@<scope>/<name>`（scope = npm 用户名或组织名） |
| 包目录路径 | 待发布项目根目录 |
| 可选 | 是否撤销旧版本/旧包（unpublish 政策见「版本更新与改名迁移」一节） |

## 硬性规范（默认行为，除非使用者明确推翻）

1. **包名优先作用域形式** `@<scope>/<name>`。npm 用户名自动成为个人 scope，他人无法在其下发布。注意：npm 免费套餐下作用域包**仍是公开的**（公开发布需显式 `--access public`，私有需作用域 + npm Pro 订阅）。
2. **README 默认只写英文版**（单一 `README.md`），除非使用者明确要求双语。
3. **凭据安全**：token 经环境变量注入、只落盘到 `/tmp` 下临时 `.npmrc`（0600，内容仅含 `${NPM_TOKEN}` 引用）；任务结束**立即删除**全部临时凭据文件并 `unset`；绝不写入项目 `.npmrc`、绝不进 git、绝不硬编码在脚本或文档中。

## 阶段 0：发布前检查

```bash
# token 经环境变量注入：不进 .npmrc 文件、不进子进程 argv（export 为内建命令）
umask 077
NPMRC=$(mktemp /tmp/npmrc-release.XXXXXX)
printf '//registry.npmjs.org/:_authToken=${NPM_TOKEN}\n' > "$NPMRC"
export NPM_TOKEN='<使用者提供的 token>'
npm whoami --userconfig "$NPMRC"        # 核验身份与使用者提供的用户名一致
```

交互终端场景可用 `read -rs -p "npm token: " NPM_TOKEN` 代替明文 export。

- `npm pack --dry-run` 审计发布内容：**不得含**源码目录（src/）、测试、`.env`、凭据文件、node_modules；只应有构建产物、README、LICENSE、CHANGELOG、清单文件。
- `package.json` 检查：`name`（作用域形式）、`version`、`files` 白名单、`engines`、`repository.url`（若计划配 trusted publishing，必须与 GitHub 仓库一致）、`peerDependencies` 与 devDependencies 图**可解析**（见下 ERESOLVE）。

## 阶段 1：发布（分级发布优先）

```bash
npm stage publish --access public --userconfig "$NPMRC"
# 成功输出：+ @scope/name@x.y.z (staged with id ...)
```

随后**由使用者（维护者）在网页批准**：npmjs.com → 头像 → Packages → Staged 状态的包 → Approve。批准即上线（staging 对任意可写 token 开放；批准动作本身需 2FA，无 2FA 的账号在网页上点 Approve 即可）。

验证（新包 CDN 传播需数分钟，**轮询而非立即报错**；上限约 10 次 / 5 分钟，仍 404 则报告使用者核查批准状态，不要无限等）：

```bash
npm view @scope/name version dist-tags --userconfig "$NPMRC"
```

直发 fallback：`npm publish --access public`（需要具备直发权限的 token；常见 EOTP 见下）。

### 批准页异常时的 CLI 通道

网页上找不到 Staged 条目或页面无响应时，用 token 确认暂存状态：

```bash
npm stage list --userconfig "$NPMRC"
npm stage view <stage-id> --userconfig "$NPMRC"
npm stage approve <stage-id> --userconfig "$NPMRC"   # 审批动作需 2FA；无 2FA 账号请回到网页 Approve
```

## 阶段 2：EOTP / 网页授权回退

无 TTY 环境下 `npm publish` / `npm unpublish` 遇 EOTP 会**打印打码链接后直接退出**。用伪终端拿到真实链接交由使用者在浏览器确认（该浏览器须已登录对应 npm 账号）：

```bash
pkill -f "script -qec" 2>/dev/null   # 先清掉上次遗留的后台进程，避免多进程抢同一命令
script -qec "<原命令>" /dev/null > /tmp/npm-webauth.log 2>&1 &
# 每隔数秒重试读取（链接通常 10s 内出现；持续 30s 未出现则检查原命令是否提前报错退出）
grep -o "https://www.npmjs.com/auth/cli/[a-zA-Z0-9._-]\{8,\}" /tmp/npm-webauth.log | head -1
```

- 把真实 URL 交给使用者，浏览器打开 → 登录/确认 → npm 进程自动继续完成。
- 链接几分钟内过期，过期就重新生成一个（低成本，不要慌）。
- 正则用 `{8,}` 下限而不用 `*`，避免匹配到无 TTY 模式打印的打码占位 `***`。

## 常见错误与对策（全部实测）

| 错误 | 原因 | 对策 |
|---|---|---|
| `EOTP`（发布） | 账号 2FA 开启，token 未豁免 | **不要建议关 2FA**（见下行）；改用分级发布（staging 对任意可写 token 开放），或用 Classic **Automation** 类型 token（对发布豁免 OTP） |
| `E403 Two-factor authentication or granular access token with bypass 2fa enabled is required` | npm 现行政策：发布必须有 2FA 或 bypass token；**关闭 2FA 反而不满足** | 重开 2FA，走分级发布或带 OTP 重试 |
| `E_STAGE_REQUIRED ... does not exist yet` | token 是 stage-only，且新包不能由该 token 直发 | 这正是分级发布：改用 `npm stage publish` + 网页批准 |
| `ERESOLVE`（npm install） | peerDependencies 自动安装选中了带冲突 peer 的版本 | 检查 peer 范围与 devDependencies 图；宿主兼容门只读 engines 时，peer 范围保持可解析优先 |
| 发布后查询 404 | registry CDN 对新包传播需数分钟 | 按上面的轮询策略重试 `npm view`，不要当失败处理 |
| `EOTP`（unpublish） | 近期发布的包撤销必须网页验证，与 token 类型无关 | 用阶段 2 的网页授权回退 |
| 通行密钥（passkey）弹窗出错 | 密钥绑定创建时的浏览器/设备，跨浏览器验证失败 | 点取消，改用密码登录或无痕窗口；让使用者事后在账号设置清理残留 passkey |

## 版本更新与改名迁移

- **常规更新**：`npm version patch|minor|major`（自动改 package.json 并 commit + 打 tag，**要求干净的 git 工作区**）→ 补 CHANGELOG → stage publish → 批准。
- **改名迁移**（例：迁到作用域名）：npm 包名 + 代码内全部自引用标识同步改（DSH 插件：bundle patch `name:`、Typert `TYPERT_PACKAGE`、客户端模块 id、RPC 贡献 id、CSS/dataset 标记；`package` 字段与 TYPERT_PACKAGE 必须与 npm 包名**精确一致**）。配置入口 id 与用户配置层不动即可保留用户配置。GitHub 仓库名与 npm 包名**可以不同**（trusted publishing 校验的是 repository.url 与仓库一致）。
- **unpublish 政策**：发布后 72h 内无条件撤销；超过 72h 仍可撤但需满足官方条件（无依赖者、周下载 < 300、单一维护者）。`name@version` **永不可复用**；整包撤销后 24h 内禁止为该包发布新版本。撤销后 registry 侧实测表现为 `npm view` 返回占位版本 `0.0.0-stage`、网站显示 unpublished（墓碑行为，属正常）。撤销前确认新渠道已生效，避免渠道空档。

## DSH 插件特有要求

- **只有 npm registry 安装才受 DSH 更新检测支持**：本地 `link:`、`file:`、GitHub `git:` 来源均被 DSH 的 `updateRefusal` 拒绝 → 发布到 npm 才能让插件页出现一键更新。
- 安装切换顺序：**先让新包在 registry 生效，再移除旧安装、装新名**，避免渠道空档；切换后更新 profile 补丁行的 `name:` 指向（入口 id 不变保配置）。
- **Trusted Publishing（OIDC）**：包存在后才可配置（配置后 2 天内必须完成一次成功发布否则过期）；GitHub Actions 需 `permissions: id-token: write`，npm CLI ≥ 11.5.1（Node ≥ 22.14 即可，工作流常用 Node 24）；推 `v*` tag 自动发布，无 token 无 OTP。私有仓库不生成 provenance（无碍发布）。
- 免费账号发布作用域包：`--access public` 必须显式给出。

## 收尾

1. 删除全部临时凭据文件（`rm -f "$NPMRC"`）、`unset NPM_TOKEN`、清理 token 文件与日志。
2. 提醒使用者：**撤销/轮换本 token**（对话中传输过的 token 视为已暴露）。
3. 若为 DSH 插件：提醒切换后刷新插件页确认更新检测状态。
