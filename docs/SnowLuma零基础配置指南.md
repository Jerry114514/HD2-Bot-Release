# SnowLuma 零基础配置指南

> 适用对象：不熟悉端口、JSON、WebSocket 的维护者。
> 目标：让桌面 QQ 中登录的机器人账号，通过 SnowLuma 连接 AstrBot，并能由 HD2 Web 控制台向正确的群发送消息。

## 一、先用大白话认识三个程序

可以把它想成一条传话链：

```text
手机或电脑 QQ
     │  机器人账号在这里登录
     ▼
桌面 QQ ＋ SnowLuma
     │  把 QQ 消息翻译成 OneBot 语言，再把 AstrBot 的回复交给 QQ
     ▼
AstrBot
     │  加载 HD2 插件，执行 /战报、/roll 等指令
     ▼
HD2 Web 控制台（浏览器 8630）
        点按钮生成内容并发送
```

记住每个角色负责什么：

- **桌面 QQ**：真正登录机器人 QQ 号的地方。SnowLuma 最终用哪个 QQ 号发言，由这里登录的账号决定。
- **SnowLuma**：QQ 和 AstrBot 之间的翻译器。它不提供内容，只负责连接和收发。
- **AstrBot**：运行机器人的程序。它在 6185 提供管理网页，在 6199 等 SnowLuma 连进来。
- **HD2 Web 控制台**：你自己的操作面板，地址是 `http://127.0.0.1:8630`。它不是 QQ，也不是 AstrBot 本体。

## 二、开始前必须记住的六条规则

1. **先看桌面 QQ 登录的是谁。** 只改配置文件里的 QQ 号，不会自动把另一个 QQ 账号登录到 SnowLuma。
2. **同一时间只让目标机器人账号接管 OneBot 端口。** 旧账号和新账号同时在线，可能抢占 3000、3001，导致其中一个连接没声音。
3. **项目里的 token 必须是当前目标账号的 token。** 从旧账号配置复制，或者从默认模板复制，都会连不上。
4. **HTTP 和反向 WebSocket 的消息格式不同。**
   - SnowLuma 的 HTTP 服务端用 `string`，供 HD2 控制台主动发消息。
   - SnowLuma 连入 AstrBot 的反向 WebSocket 客户端用 `array`，供 AstrBot 正常接收 QQ 事件。
5. **“项目群列表”和“AstrBot 白名单”是两把锁。**
   - 项目 `bot.groups` 决定 HD2 插件处理哪些群、控制台向哪些群推送。
   - AstrBot 的访问控制白名单决定框架愿不愿意把消息交给插件。
   - 两处都放行，群内机器人才会正常工作。
6. **测试消息也会真的出现在群聊里。** 当前“仅测试”只表示控制台不把回复再转发一次；注入的命令仍可能由机器人回复到目标群。只能选择明确同意测试的群，绝不能拿陌生群或未授权群做实验。

## 三、先备份，再动手

开始修改前备份下面文件：

- 项目运行配置：`<C盘运行工作区>\config.json`
- AstrBot 配置：`C:\Users\<你的用户名>\.astrbot\data\cmd_config.json`
- SnowLuma 当前账号配置：`C:\SnowLuma\config\onebot_<机器人QQ号>.json`

备份文件名后面加日期即可，例如 `config.json.backup-20261219`。

不要做这些事：

- 不要把 token、密码、机器人 Secret、群号清单发到公开聊天或仓库。
- 不要删除 `config.json` 让程序“自动重来”；里面保存着群列表和 token。
- 不要直接改 SnowLuma 的 `passwordHash`、`passwordSalt`。登录密码忘记时走 SnowLuma 自己的密码重置流程。
- 不要同时保留两个正在监听 3000/3001 的 SnowLuma 账号会话。

## 四、第一步：在桌面 QQ 登录正确的机器人号

1. 打开桌面 QQ，确认当前登录的昵称和 QQ 号就是准备用来发信的机器人账号。
2. 如果还登录着旧机器人号，先在桌面 QQ 中退出或切换账号，再登录目标机器人号。
3. 不要在 SnowLuma 网页里找 QQ 扫码入口。扫码登录发生在**桌面 QQ 窗口**。
4. 登录后不要立刻继续，先看 SnowLuma 日志是否会写出目标 QQ 号。正确时应出现：

```text
[Bridge] self info: UIN=<目标机器人QQ号> nickname=<昵称>
[OneBot] session started: UIN=<目标机器人QQ号>
```

如果这里还是旧 QQ 号，后面的配置全部不要改。先解决“桌面 QQ 到底登录了哪个号”。

## 五、第二步：启动 SnowLuma

优先在 HD2 Web 控制台进入「群组与运行」，点击「启动全部服务」或只启动 SnowLuma。

从套件 `v1.0.30` 起，项目会优先使用 `C:\SnowLuma\node.exe` 启动 SnowLuma，不再受系统 PATH 中旧版 Node 影响。SnowLuma 2.4.0 自己要求的新 Node 已随安装包提供。

如果启动后一直没反应，看两处：

1. `C:\SnowLuma\logs\snowluma-<日期>.log` 是否出现 `SnowLuma starting`。
2. 是否停在 `SnowLuma requires Node.js ... found ...`。看到这句说明调用到了旧 Node；更新到套件 `v1.0.30` 或更高版本后重新启动。

正确启动后，以下三个端口应打开：

| 端口 | 所在程序 | 用途 |
| --- | --- | --- |
| 3000 | SnowLuma | HD2 控制台通过 HTTP 主动发消息 |
| 3001 | SnowLuma | SnowLuma 自带 WS 服务，本流程可不用它 |
| 5099 | SnowLuma | SnowLuma 管理网页 |

浏览器打开 `http://127.0.0.1:5099`。第一次登录所需凭据在 SnowLuma 启动日志中提示，登录后按 SnowLuma 页面要求修改密码。

## 六、第三步：在 SnowLuma 配好两个方向

### 6.1 主动发送方向：OneBot HTTP 服务端

在 SnowLuma WebUI 的 OneBot 网络配置中，找到默认 HTTP 服务端（通常名为 `http-default`）：

| 设置 | 应填内容 | 为什么 |
| --- | --- | --- |
| 启用 | 开 | 否则 3000 不监听 |
| 主机 | `127.0.0.1` | 只允许本机程序连接 |
| 端口 | `3000` | HD2 控制台默认向这里发送 |
| Access Token | 保持 SnowLuma 随机生成的当前值 | 项目配置必须复制同一个值 |
| 消息格式 | `string` | HD2 的 `onebot_send_msg.py` 发送文本字符串 |
| 上报自身消息 | 关 | 避免机器人处理自己刚发的消息 |

这里最容易错：不要因为后面反向 WS 要 `array`，就把 HTTP 也改成 `array`。

### 6.2 接收消息与回复方向：新建反向 WebSocket 客户端

在 SnowLuma WebUI 里新增一个 **WebSocket 客户端**，不是 WebSocket 服务端：

| 设置 | 应填内容 | 为什么 |
| --- | --- | --- |
| 名称 | `astrbot-reverse`（名称可改） | 方便识别 |
| 启用 | 开 | 让 SnowLuma 主动去连接 AstrBot |
| URL | `ws://127.0.0.1:6199/ws` | AstrBot 的 OneBot 反向 WS 入口 |
| Role | `Universal` | 同时收发事件和调用 |
| 消息格式 | `array` | AstrBot 的 `aiocqhttp` 按消息段数组解析群消息 |
| 上报自身消息 | 关 | 避免机器人自己触发自己 |
| 重连间隔 | `5000` 毫秒左右 | AstrBot 重启后自动重连 |
| Access Token | 通常留空；若 AstrBot 配了 token，则两边完全相同 | token 只需要双方一致 |

保存或重启 SnowLuma 后，日志应出现：

```text
[OneBot.WS-Client] [astrbot-reverse] connected ws://127.0.0.1:6199/ws
```

如果日志出现“无法识别的消息类型”，说明反向 WS 客户端误用了 `string`；把客户端改为 `array`，HTTP 服务端继续保留 `string`。

## 七、第四步：确认 AstrBot 的 OneBot 入口

打开 AstrBot 管理页 `http://127.0.0.1:6185`，进入平台适配器配置。HD2 使用的是名为 `aiocqhttp` 的 OneBot 适配器，典型 ID 为 `hd2_bot_private`：

| 设置 | 应填内容 |
| --- | --- |
| 类型 | `aiocqhttp` |
| 启用 | 开 |
| 反向 WS 主机 | `0.0.0.0` 或本机可绑定地址 |
| 反向 WS 端口 | `6199` |
| 反向 WS Token | 通常留空；若填写，SnowLuma 客户端必须填相同值 |

AstrBot 6185 是管理页，不是消息入口；6199 才是 SnowLuma 要连接的入口。

连接成功的判断不是“6185 能打开”，而是：

- AstrBot 正在监听 6199；
- SnowLuma 日志显示 `[astrbot-reverse] connected`；
- 系统连接列表里 6199 有一条 `ESTABLISHED` 双向连接；
- AstrBot 日志能看到来自 `hd2_bot_private(aiocqhttp)` 的群消息，而不是 `ApiNotAvailable`。

## 八、第五步：把目标账号写入项目运行配置

修改 C 盘实际运行工作区的 `config.json`，不要只改 E 盘源码副本。Windows 当前布局通常是：

```text
E:\GitLoadWareHouse\HD2-Bot-Release          源码开发与发布
C:\Users\<用户名>\lobsterai\project\HD2-Bot-Release   实际运行工作区
```

### 8.1 必须核对的字段

| 字段 | 应填内容 |
| --- | --- |
| `bot.platform` | `napcat`（兼容写法，实际使用 SnowLuma） |
| `bot.self_id` | 当前桌面 QQ 登录的目标机器人号 |
| `snowluma.dir` | `C:/SnowLuma` |
| `snowluma.onebot_http` | `http://127.0.0.1:3000` |
| `snowluma.webui_url` | `http://127.0.0.1:5099` |
| `snowluma.ws_url` | `ws://127.0.0.1:6199/ws` |
| `snowluma.access_token` | **当前目标账号** `onebot_<机器人QQ号>.json` 里 HTTP 3000 的同一个 accessToken |
| `bot.groups` | 目标机器人账号实际已经加入、允许推送的群 |
| `bot.default_group` | 必须包含在 `bot.groups` 中 |

### 8.2 为什么不能复制旧账号的配置

SnowLuma 会按 QQ 号分别生成：

```text
C:\SnowLuma\config\onebot_<机器人QQ号>.json
```

每个账号文件里的 token 是独立的。切换机器人号时，一定要从**新号码同名文件**读取 token。使用旧号码的 token，程序虽然都显示“配置存在”，OneBot HTTP 仍会拒绝请求。

同样，群列表也必须以新账号实际加入的群为准。旧号在 5 个群、新号只加入 2 个群时，旧列表里没加入的群一定发不出去。

## 九、第六步：不要漏掉两层群白名单

### 9.1 项目群列表

在 HD2 Web 控制台「群组与运行」里维护 `bot.groups`：

- 只放入目标机器人已经加入的群；
- 选择其中一个作为 `default_group`；
- 这里保存后，HD2 指令守卫与推送列表会即时读取新值。

### 9.2 AstrBot 框架白名单

如果 AstrBot 开启了 ID 白名单，还要在 AstrBot WebUI → 配置 → 访问控制里加入当前 OneBot 适配器的完整会话 ID。格式类似：

```text
<适配器ID>:GroupMessage:<群号或群OpenID>
```

例如适配器 ID 为 `hd2_bot_private` 时，一条记录形如：

```text
hd2_bot_private:GroupMessage:<群标识>
```

最可靠的办法是：观察 AstrBot 日志里某条消息后的提示，原样复制其中 `Session ID` 冒号后的完整值，再加入白名单。

看到下面的日志，就说明这里还没配好：

```text
Session ID ... is not in the session allowlist, so event propagation was stopped
```

注意：官方 QQ 机器人与 SnowLuma 不是同一条通道。`qq_official` 的群 OpenID 不能拿来当 SnowLuma 的群号，两者的白名单条目也不能混写。

## 十、第七步：用“不制造假消息”的方式验收

先做下面这些检查。它们只查询状态，不向群里发消息。

### 10.1 看账号

- SnowLuma 日志的最新 `session started: UIN=` 是目标机器人号；
- SnowLuma 日志不再出现旧账号随后接管 3000/3001；
- OneBot HTTP 的 `get_login_info` 返回同一个目标号码。

### 10.2 看连接

- 3000 正在监听：控制台可以向 SnowLuma 发 HTTP 请求；
- 5099 正在监听：SnowLuma 管理页可打开；
- 6199 正在监听且有 ESTABLISHED 连接：AstrBot 与 SnowLuma 已连上。

### 10.3 看日志关键词

| 日志 | 含义 | 怎么办 |
| --- | --- | --- |
| `session started: UIN=<目标号>` | SnowLuma 已识别目标 QQ | 正常 |
| `[astrbot-reverse] connected` | SnowLuma 已连上 AstrBot | 正常 |
| `ApiNotAvailable` | AstrBot 想回复，但没有 OneBot 客户端连着 | 检查反向 WS 是否连接 6199 |
| `无法识别的消息类型` | AstrBot 收到的消息格式错误 | 反向 WS 客户端改 `array` |
| `EADDRINUSE` | 3000/3001 已被旧账号或另一份 SnowLuma 占用 | 退出旧号会话，完全停止 SnowLuma 后只启动目标号 |
| `not in the session allowlist` | AstrBot 框架白名单没有这个群 | 把完整 Session ID 加进框架白名单 |
| `snowluma.access_token` 为空或 HTTP 401 | 项目没填 token，或复制了旧账号 token | 从当前目标的 HTTP 3000 配置重新复制 |
| “群主动消息需要群主打开…” | 这是 `qq_official` 官方接口的权限错误 | 不要拿它判断 SnowLuma；这是另一条通道 |

### 10.4 最后才决定是否发真实测试消息

只有在**明确同意接收测试的群**里，才可以做一次真实发送测试。测试前在 Web 控制台再次确认“当前发送目标”是这个测试群。

- 不要向未列入白名单的群注入命令。
- 不要把“仅测试”理解为“只在屏幕显示，群里完全没消息”。
- 不要连续点发送按钮。看到超时或结果不明时，先看日志和群消息，不要盲目重发。
- 测试完成后检查群里发信人的 QQ 号确实是目标机器人号，而不是旧机器人或你的个人号。

## 十一、切换机器人 QQ 号的最短清单

以后再次换号，照这个顺序做：

1. 在桌面 QQ 退出旧机器人号，登录新机器人号。
2. 让 SnowLuma 识别到新 UIN，生成 `onebot_<新QQ号>.json`。
3. 完全停止 SnowLuma，确认旧账号的 OneBot 会话已关闭，避免抢 3000/3001。
4. 只配置新账号的 JSON：HTTP 3000 用 `string`，反向 WS 客户端用 `array` 并连接 6199。
5. 把新账号 HTTP 3000 的 token 复制到项目 `snowluma.access_token`。
6. 把项目 `bot.self_id` 改为新机器人 QQ 号。
7. 把 `bot.groups` 改为新号实际加入的群，`default_group` 必须属于其中。
8. 把新号所在群的完整 Session ID 加入 AstrBot 框架白名单。
9. 先只检查登录账号、监听端口和 ESTABLISHED 连接。
10. 最后才在一个明确批准的测试群中发送一次测试消息。

## 十二、遇到问题时的最短判断顺序

不要一开始就同时改 token、插件和白名单。按这条顺序看，最快：

1. **桌面 QQ 登录的是目标号吗？** 不是就停在这里。
2. **SnowLuma 日志显示目标 UIN 的 session started 吗？** 没有就先解决启动和登录。
3. **3000 和 5099 在监听吗？** 没有就检查 Node 版本与端口占用。
4. **6199 有 ESTABLISHED 吗？** 没有就检查反向 WS 客户端。
5. **HTTP 能返回目标 QQ 的 get_login_info 吗？** 不能就检查当前账号的 token。
6. **群里事件有没有被 `session allowlist` 拦住？** 有就处理 AstrBot 白名单。
7. **目标群真的包含机器人在内吗？** 不在群里，任何配置都不能让它发进去。
8. 以上都正常，再在一个批准过的测试群里做一次真实测试。

把这八个问题依次答完，基本就能分清是“账号登错”“SnowLuma 没启动”“连接没建”“token 不对”“白名单没放行”还是“机器人根本不在那个群”。
