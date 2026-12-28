# GCP OAuth 一键授权配置指南（从零到自动登录）

本指南帮助你在无需公网域名或第三方中转的前提下，使用自己的 Google Cloud（GCP）免费项目导入**一次** `client_secret.json`，之后在 Drawing Studio 中无论是 **Google Drive（存储账号）** 还是多个 **Google Colab（算力账号）**，都只需**点开一个授权链接并点击「允许」即可自动完成登录**（全程免填 Redirect URI、免复制粘贴回调地址）。

> **核心亮点**：
> 1. **全局仅需导入一次**：上传一次 `client_secret_*.json`（或将文件直接放在 `config/private/` 或 `data/` 数据目录自动发现），Drive 与所有 Colab 槽位自动共用。
> 2. **点开链接自动完成登录**：内置 `127.0.0.1` 临时回环监听（及同源 HTTPS Web 回调支持），浏览器点「允许」后自动回传并保存 `0600` 私有凭据，无需手动复制粘贴破损跳转链接。
> 3. **远程无域名 VPS 与免 7 天过期支持**：内置远程剪贴板一键绑定、免回调设备码（Device Flow），以及可免审核发布正式版消除 7 天 Token 过期的 `drive.file` 权限模式。

---

## 第一步：创建或选择 Google Cloud 项目（仅首次需要）

1. 打开 Google Cloud 新建项目页面（直跳链接）：
   - 👉 [创建 Google Cloud 项目](https://console.cloud.google.com/projectcreate)
2. 项目名称可填例如 `drawing-studio-oauth`，组织保持默认 **无组织 (No organization)** 即可，点击 **创建 (Create)**。
3. 创建完成后确认页面左上角已选中你新建的项目。

---

## 第二步：启用 Google Drive API

不开启此 API 的话，后续扫描模型、内置下载器落盘与归档原图会报 `Access Not Configured / 403`：

1. 打开 Drive API 页面（直跳链接）：
   - 👉 [启用 Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com)
2. 确认左上角仍为你刚创建的项目，点击蓝色 **启用 (Enable)** 按钮。

---

## 第三步：配置 OAuth 同意屏幕（附消除 7 天过期秘籍）

1. 打开 Google Auth Platform「目标对象 / Audience」页面（直跳链接）：
   - 👉 [OAuth 目标对象 / 测试用户](https://console.cloud.google.com/auth/audience)
   - （经典控制台入口：[OAuth consent screen](https://console.cloud.google.com/apis/credentials/consent)）
2. 若尚未配置同意屏幕（首次进入会跳转到 Branding / Overview）：
   - 应用名称填写 `Drawing Studio`；
   - 用户支持邮箱 & 开发者联系邮箱填写你自己的 Gmail；
   - 目标对象（Audience / User Type）选择 **外部 (External)**。
3. **如果你保持默认的「测试中 (Testing)」模式**：
   - 在 **目标对象 (Audience)** 页面下方的 **测试用户 (Test users)** 点击 **+ Add users（添加用户）**；
   - **把你要用于 Colab 的所有 Gmail 邮箱（主号、备用号）和用于 Google Drive 存储的 Gmail 邮箱全部添加进去并保存！**
   - 否则登录授权时会遇到 **`403: access_denied`（「应用未完成 Google 验证」）**。

> **💡 进阶技巧：如何彻底告别 Testing 模式 7 天 `refresh_token` 过期？**
> - GCP 处于「Testing」状态时，签发的 `refresh_token` 默认有效期约为 **7 天**（到期后现在只需在设置里点一下 **「重新授权 / 换号 → 一键打开授权登录」**，3 秒即可自动续期，不影响网盘任何文件）。
> - 如果你希望**永久免 7 天过期、免加测试用户白名单、且免提交 Google 人工安全审核**：
>   1. 在 Drawing Studio 的 **Google Drive（存储账号） → 更多方式 / 高级设置** 中，将权限模式切换为 **「仅应用文件 `drive.file`」**；
>   2. 在 GCP [OAuth 目标对象页](https://console.cloud.google.com/auth/audience) 点击 **发布应用 (Publish App)** 切换到 **正式版 (In production)**。
>   - 因为 `drive.file` 属于 Google 非敏感权限范围（仅访问由 Drawing Studio 创建或归档的目录与文件），个人项目切换到正式版**无需审核即可长期有效**！搭配 Drawing Studio 内置模型下载器与自动图库归档体验极佳。（注：如果你经常在 Google Drive 网页端手动拖入外部模型文件让系统扫描，建议保留默认的「完整网盘协同」模式。）

---

## 第四步：创建「桌面应用（Desktop app）」客户端并下载 JSON

1. 打开创建客户端页面（直跳链接）：
   - 👉 [创建 OAuth 客户端 ID](https://console.cloud.google.com/auth/clients/create)
   - （查看已有凭证列表：[API 与服务 → 凭据](https://console.cloud.google.com/apis/credentials)）
2. **应用类型 (Application type)** 选择：**桌面应用 (Desktop app)**。
   - *注：桌面应用天生支持本机任意端口 `127.0.0.1` 自动回环监听，无需配置任何重定向 URI。若你部署在带公网 HTTPS 域名的服务器上并希望使用同源 Web 回调，也可选择「Web 应用」并将面板高级设置里的 `/api/oauth/colab/callback` 与 `/api/oauth/drive/callback` 加入重定向 URI。*
3. 名称保持默认或填 `Drawing Studio Desktop`，点击 **创建 (Create)**。
4. 在弹出窗口点击 **下载 JSON (Download JSON)**，保存 `client_secret_*.json` 文件。

---

## 第五步：在 Drawing Studio 一键点开链接完成登录

1. 打开 Drawing Studio 网页端，点击右上角 **设置（齿轮） → 账号授权**。
2. **首次导入一次客户端**：
   - 在顶部提示框点击 **「上传 client_secret.json」**，选中刚下载的 JSON 文件（导入后顶部会折叠为「全局客户端已就绪」，Drive 与所有 Colab 账号自动共用）。
3. **一键授权 Google Colab 与 Google Drive**：
   - 直接点击卡片上的 **「一键打开授权登录」**（自动在新标签页拉起 Google 授权页），或点击 **「生成授权链接」**（在卡片内直接显示可点击、可复制的授权链接，方便复制到任意已登录指定 Gmail 的浏览器中打开）；
   - 在 Google 页面选择对应账号并点击 **「继续 / 允许」**；
   - **自动完成登录**：本机访问时，浏览器会自动收到「授权已完成」提示，Drawing Studio 面板在 1～2 秒内自动刷新为 **「已授权」** 并显示绑定邮箱，全程无需复制任何 URL 或授权码！

---

## 远程无域名 VPS / 跨手机授权方案（智能授权引导）

当 Drawing Studio 运行在远程纯 IP 云服务器（非本机 `127.0.0.1`，且未配置 HTTPS 域名）时，**设置 → 账号授权** 会自动识别当前远程访问节点并置顶展示 **「当前为远程访问环境 · 智能授权引导」**（本机调试时也可点击右上角「远程访问引导」手动展开），提供两条零门槛路径：

1. **路径 A：2 步粘贴回调链接完成绑定（Colab 算力 & 完整网盘通用，推荐）**
   - 照常点击卡片上的 **「一键打开授权登录」** 或 **「生成授权链接」**，在本地电脑或手机浏览器完成 Google 授权；
   - 浏览器跳转到 `http://127.0.0.1:...` 显示**无法访问属正常现象**（授权码 `code` 已包含在浏览器地址栏内），直接复制地址栏整串 `http://127.0.0.1...` 链接；
   - 远程访问下，面板下方回调粘贴框会**自动展开并聚焦**：HTTPS 环境下可直接点击 **「从剪贴板一键读取并完成绑定」**；纯 HTTP（非安全上下文）环境下直接在已聚焦框内按 `Ctrl+V` / `⌘+V`（或手机长按粘贴），再按回车或点击 **「确认绑定」**，即刻完成 Token 交换与 `0600` 落盘。
2. **路径 B：免回调设备码登录（Device Flow，适用于 Google Drive `drive.file` 隔离模式）**
   - 在 GCP 新建一个应用类型为 **「电视和输入受限设备 (TVs and Limited Input devices)」** 的 OAuth 客户端（可作为全局客户端导入，或在 Google Drive 卡片「更多方式 / 高级设置」中单独填入该客户端）；
   - 直接点击顶部远程引导卡片中的 **「开始设备码授权」**（或在 Google Drive 卡片高级设置点击 **「免回调设备码链接登录」**）；
   - 面板会直接展示 `https://www.google.com/device` 链接与大号验证码，在手机或任意电脑浏览器输入验证码并点击允许，后台自动轮询即可完成绑定（完全不依赖 `127.0.0.1` 回调跳转，且 GCP 可直接发布正式版长期免过期）。

---

## 常见报错速查表

| 报错现象 | 原因 | 解决方法 |
| :--- | :--- | :--- |
| `403: access_denied` / 应用未完成验证 | 项目处于 Testing 模式且当前登录的 Gmail 未加入测试用户 | 打开 [OAuth 目标对象页](https://console.cloud.google.com/auth/audience)，把该 Gmail（Colab 号 & Drive 号都要）加入 Test users；或 Drive 改用 `drive.file` 并发布正式版 |
| 远程服务器上点允许后停在 `127.0.0.1` 无法访问 | 浏览器回环指向了你本地电脑而非远程服务器（属正常现象） | 复制浏览器地址栏完整 `http://127.0.0.1...` 链接，粘贴到远程模式下已自动展开聚焦的回调框并点「确认绑定」（HTTPS 下可直接点「从剪贴板一键读取并完成绑定」） |
| `redirect_uri_mismatch` | 客户端类型错选成了未配置回调白名单的「Web 应用」 | 新建一个 **桌面应用 (Desktop app)** 客户端并点击面板顶部「更换客户端」重新导入 JSON |
| `invalid_grant` / `Token has been expired or revoked` | Testing 模式下 `refresh_token` 满 7 天过期或手动撤销了权限 | 点击对应卡片 **「重新授权 / 换号 → 一键打开授权登录」** 重新点一次允许即可（Drive 也可切换 `drive.file` + 正式版永久免过期） |
| 生成设备码或换取 Token 超时 | 服务器/本机访问 `oauth2.googleapis.com` 需要代理 | 在运行环境配置 `HTTP_PROXY` / `HTTPS_PROXY`（Windows 详见 `ops\start-windows.bat` 说明） |
