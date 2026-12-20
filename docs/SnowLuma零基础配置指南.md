# SnowLuma 零基础配置指南

> **写给谁看**：平时不太接触端口、JSON、WebSocket 的同学。
> **要干什么**：把桌面 QQ 里登录的机器人账号，通过 SnowLuma 接到 AstrBot 上，让 HD2 Web 控制台能顺畅地往指定群里发消息。

---

## 一、先搞懂这几个程序谁干啥

别被一堆英文吓到，整套东西其实就是一个**传话链**：

```text
手机或电脑 QQ
     │  机器人号在这里扫码登录
     ▼
桌面 QQ ＋ SnowLuma
     │  把 QQ 消息翻译成 OneBot 格式，再把 AstrBot 的回复转回 QQ
     ▼
AstrBot
     │  挂着 HD2 插件，负责响应 /战报、/roll 这些指令
     ▼
HD2 Web 控制台（浏览器 8630）
        你平时点按钮、发推送的操作面板
```

简单记一下各自的分工：

- **桌面 QQ**：真正挂着机器人账号的地方。SnowLuma 最后用哪个 QQ 号说话，完全看这里登的是谁。
- **SnowLuma**：夹在 QQ 和 AstrBot 中间的“翻译官”。它自己不生成内容，只管收发和转译。
- **AstrBot**：真正干活的机器人大脑。`6185` 是它的管理后台网页，`6199` 是它专门留给 SnowLuma 连进来的“后门”。
- **HD2 Web 控制台**：你自己的操作台，浏览器打开 `http://127.0.0.1:8630` 就能用。它只是遥控器，不是 QQ，也不是 AstrBot 本身。

---

## 二、动手前先记牢这 6 条避坑铁律

1. **先看桌面 QQ 登的是谁。** 光在配置文件里改 QQ 号没用，SnowLuma 不会因为你改了数字就自己切换账号。
2. **同一时间只能挂一个机器人号。** 如果旧号和新号同时开着，俩人会抢 `3000` 和 `3001` 这两个端口，结果就是其中一个直接哑火。
3. **token 必须用当前新号的。** 每个 QQ 号都有自己独立的一串 `token`（相当于通行证密码），从旧号配置或者默认模板里抄过来肯定连不上。
4. **两条线的“消息格式”不一样，别改混了：**
   - **HTTP 服务端**（给 HD2 控制台主动发消息用）：选 `string`。
   - **反向 WebSocket 客户端**（给 AstrBot 收 QQ 消息用）：选 `array`。
5. **群白名单有两把锁，少开一把都不行：**
   - 第一把在 **项目 `bot.groups`**：决定 HD2 插件认哪些群、控制台能往哪些群推消息。
   - 第二把在 **AstrBot 访问控制白名单**：决定 AstrBot 愿不愿意把群消息放给插件。
   - 两边都加上群，机器人才会搭理你。
6. **测试消息会真发到群里！** 控制台里的“仅测试”，意思是“发完之后控制台不再二次转发回复”，但命令一旦注进去，机器人还是可能直接在群里回复。**千万别拿陌生群或没打过招呼的群做实验**，只用明确同意测试的群。

---

## 三、改之前，先顺手备份

动配置前先把下面三个文件复制一份（文件名后面加个日期就行，比如 `config.json.backup-20261219`）：

- **程序主配置**：`<你的 HD2-Bot-Release 程序目录>\config.json`（就是你平时启动程序那个文件夹里的 `config.json`）
- **AstrBot 配置**：`C:\Users\<你的用户名>\.astrbot\data\cmd_config.json`
- **SnowLuma 当前账号配置**：`C:\SnowLuma\config\onebot_<机器人QQ号>.json`（如果你把 SnowLuma 装在别的路径，去对应文件夹找）

**顺便记住四件不能干的事：**
- 别把 `token`、密码、机器人 Secret、群号清单随便发到公开群、贴吧或截图发给别人。
- 别图省事直接删掉 `config.json` 指望它“自动重置”，群列表和 `token` 全在里面。
- 忘了 SnowLuma 登录密码时，走它自带的重置流程，别直接去改 `passwordHash` 和 `passwordSalt`。
- 别同时开着两个都在监听 `3000/3001` 的 SnowLuma 账号会话。

---

## 四、第一步：在桌面 QQ 登对机器人号

1. 打开桌面 QQ，确认现在挂着的昵称和 QQ 号，就是你打算用来发消息的那个机器人号。
2. 如果上面还登着旧号，先退掉或切号，再把目标机器人号登上去。
3. **别去 SnowLuma 网页里找扫码入口**——QQ 扫码就是在**桌面 QQ 窗口**里扫。
4. 登完先别急着往下配，盯一眼 SnowLuma 日志，确认它认出了新号再说。正常的话会看到这两行：

```text
[Bridge] self info: UIN=<目标机器人QQ号> nickname=<昵称>
[OneBot] session started: UIN=<目标机器人QQ号>
```

> 如果这里打印的还是旧 QQ 号，后面的步骤全停下来，先把“桌面 QQ 到底登的谁”搞定。

---

## 五、第二步：把 SnowLuma 跑起来

最省心的启动方式：打开 HD2 Web 控制台 → 进「群组与运行」→ 点「启动全部服务」（或者单独启动 SnowLuma）。

> 如果你用的是 `v1.0.30` 或更新版本的程序包，启动时会优先用自带的 `C:\SnowLuma\node.exe`（SnowLuma `2.4.0` 需要新版 Node，安装包里已经配好了），不会受电脑里原本装的旧版 Node 影响。

如果点了启动半天没动静，去 `C:\SnowLuma\logs\snowluma-<日期>.log`（或你实际安装目录下的 `logs` 文件夹）看两眼：
1. 有没有出现 `SnowLuma starting`；
2. 有没有卡在 `SnowLuma requires Node.js ... found ...`。如果卡在这句，说明还是调到了旧 Node，把程序更新到 `v1.0.30` 或更新版本再重启就行。

正常跑起来后，电脑上会多出三个开放的端口：

| 端口 | 谁开的 | 干嘛用的 |
| --- | --- | --- |
| `3000` | SnowLuma | 给 HD2 控制台通过 HTTP 主动发消息用 |
| `3001` | SnowLuma | SnowLuma 自带的 WS 服务，这套流程里用不上 |
| `5099` | SnowLuma | SnowLuma 自己的管理网页 |

浏览器打开 `http://127.0.0.1:5099` 就能进后台。第一次登录的账号密码在 SnowLuma 启动日志里有写，登进去后按提示把密码改掉就行。

---

## 六、第三步：在 SnowLuma 里配好“一发一收”

SnowLuma 需要配两条线：一条负责往外发（HTTP），一条负责往里收并回复（反向 WS）。

### 6.1 往外发消息：OneBot HTTP 服务端

在 SnowLuma WebUI 的 OneBot 网络配置里，找到默认的 HTTP 服务端（一般叫 `http-default`），照着下面填：

| 设置项 | 填什么 | 为什么要这样填 |
| --- | --- | --- |
| 启用 | 开 | 不开的话 `3000` 端口根本不会监听 |
| 主机 | `127.0.0.1` | 只让本机程序连，安全 |
| 端口 | `3000` | HD2 控制台默认往这个端口发请求 |
| Access Token | 保留 SnowLuma 自己生成的随机值 | 别乱改，一会儿原样抄到项目配置里 |
| 消息格式 | `string` | HD2 控制台发消息用的是纯文本格式 |
| 上报自身消息 | 关 | 免得机器人自己回复自己 |

> **最容易踩的坑**：千万别看下面反向 WS 选了 `array`，就顺手把这里也改成 `array`！HTTP 这边必须留 `string`。

### 6.2 收消息和回复：新建一个反向 WebSocket 客户端

还是在 SnowLuma WebUI 里，点新建，注意选的是 **WebSocket 客户端**（不是服务端）：

| 设置项 | 填什么 | 为什么要这样填 |
| --- | --- | --- |
| 名称 | `astrbot-reverse`（随便起，自己认得就行） | 方便在日志里找 |
| 启用 | 开 | 让 SnowLuma 主动去连 AstrBot |
| URL | `ws://127.0.0.1:6199/ws` | AstrBot 用来收 OneBot 消息的入口 |
| Role | `Universal` | 既能收事件也能调接口 |
| 消息格式 | `array` | AstrBot 底层的 `aiocqhttp` 按消息段数组来解析群消息 |
| 上报自身消息 | 关 | 避免机器人自己触发自己 |
| 重连间隔 | `5000` 毫秒左右 | 万一 AstrBot 重启了，过几秒自己能连回去 |
| Access Token | 一般留空；如果 AstrBot 那边设了 token，两边填一模一样的 | 只要两头对得上就行 |

保存或者重启一下 SnowLuma，日志里应该能看到连上的提示：

```text
[OneBot.WS-Client] [astrbot-reverse] connected ws://127.0.0.1:6199/ws
```

> 如果日志里报“无法识别的消息类型”，多半就是这里误填成了 `string`。把反向 WS 客户端改回 `array`，HTTP 服务端继续保持 `string` 即可。

---

## 七、第四步：去 AstrBot 看一眼入口开了没

浏览器打开 AstrBot 管理页 `http://127.0.0.1:6185`，找到平台适配器配置。HD2 用的是 `aiocqhttp` 适配器（常见 ID 如 `hd2_bot_private`，具体以你配置里的名字为准），核对下面几项：

| 设置项 | 填什么 |
| --- | --- |
| 类型 | `aiocqhttp` |
| 启用 | 开 |
| 反向 WS 主机 | `0.0.0.0`（或本机可绑定的地址） |
| 反向 WS 端口 | `6199` |
| 反向 WS Token | 一般留空；如果填了，SnowLuma 客户端那边必须填完全一样的值 |

记住：**`6185` 是给你看网页的，`6199` 才是给 SnowLuma 连的。**

所以“6185 网页能打开”不算连上了，要同时满足下面几条才算真通了：
- AstrBot 正在监听 `6199` 端口；
- SnowLuma 日志打出了 `[astrbot-reverse] connected`；
- 电脑网络连接列表里，`6199` 端口有一条状态为 `ESTABLISHED`（已建立连接）的双向连接；
- AstrBot 日志里能看到来自你配的适配器（如 `hd2_bot_private(aiocqhttp)`）的群消息，而不是报错 `ApiNotAvailable`。

---

## 八、第五步：把新账号写进程序的 `config.json`

打开你**当前实际在用**的 `HD2-Bot-Release` 程序文件夹，找到里面的 `config.json`（如果你电脑上同时留了好几个版本或者解压备份，注意别改错文件夹了）。

### 8.1 对照核查这些字段

| 字段 | 填什么 |
| --- | --- |
| `bot.platform` | `napcat`（历史兼容写法，实际背后跑的是 SnowLuma） |
| `bot.self_id` | 桌面 QQ 当前登录的目标机器人 QQ 号 |
| `snowluma.dir` | `C:/SnowLuma`（按你实际安装 SnowLuma 的路径填，默认是这里） |
| `snowluma.onebot_http` | `http://127.0.0.1:3000` |
| `snowluma.webui_url` | `http://127.0.0.1:5099` |
| `snowluma.ws_url` | `ws://127.0.0.1:6199/ws` |
| `snowluma.access_token` | **当前目标号** `onebot_<机器人QQ号>.json` 里 HTTP 3000 对应的那个 `accessToken` |
| `bot.groups` | 目标机器人**真的在里面**、且允许推送的群号列表 |
| `bot.default_group` | 默认群号（必须包含在上面的 `bot.groups` 里） |

### 8.2 为什么不能直接抄旧号的配置文件？

SnowLuma 会按 QQ 号单独建配置文件，放在：

```text
C:\SnowLuma\config\onebot_<机器人QQ号>.json
```

每个号的 `token` 都是独立生成的。换号时，必须打开**新 QQ 号对应的那个 json 文件**去抄 `token`。如果偷懒用旧号的 `token`，程序启动时看着好像“有配置”，真到发消息时 OneBot HTTP 会直接拒收。

群列表也是一样的道理：旧号加了 5 个群，新号只加了 2 个群，那旧列表里另外 3 个群肯定发不出去，必须按新号实际在的群来填。

---

## 九、第六步：把两层“群白名单”都放行

### 9.1 第一层：项目里的群列表

去 HD2 Web 控制台的「群组与运行」页面，把 `bot.groups` 整理好：
- 只放目标机器人已经加进去的群；
- 挑一个作为 `default_group`；
- 点保存后，HD2 的指令守卫和推送列表会立刻生效。

### 9.2 第二层：AstrBot 自己的白名单

如果 AstrBot 开着 ID 白名单，还得去 **AstrBot WebUI → 配置 → 访问控制**，把当前 OneBot 适配器的完整会话 ID 加进去。格式长这样：

```text
<适配器ID>:GroupMessage:<群号或群OpenID>
```

比如适配器 ID 是 `hd2_bot_private`，加进去的格式就是：

```text
hd2_bot_private:GroupMessage:<群标识>
```

**最省事且不会写错的办法**：让测试群里先随便发一条消息，然后看 AstrBot 日志，直接把提示里 `Session ID` 冒号后面那一整串原封不动复制出来，贴进白名单。

如果你在日志里看到这句，就说明白名单还没放行：

```text
Session ID ... is not in the session allowlist, so event propagation was stopped
```

> **顺带提醒**：官方 QQ 机器人（`qq_official`）和 SnowLuma 走的是两条完全不同的路。`qq_official` 的群 OpenID 不能当成 SnowLuma 的群号用，两边的白名单也不能混着写。

---

## 十、第七步：先“只看不发”做验收，最后再测发消息

在往任何群里发消息之前，先做一遍“只查状态、不制造群消息”的检查。

### 10.1 查账号
- SnowLuma 最新日志里的 `session started: UIN=` 是不是目标机器人号？
- 后面有没有冒出旧号又把 `3000/3001` 抢回去的日志？
- 通过控制台或接口检查登录信息（`get_login_info`）时，返回的 QQ 号对不对？

### 10.2 查连接
- `3000` 在监听：说明控制台能给 SnowLuma 发 HTTP 请求了；
- `5099` 在监听：说明 SnowLuma 网页能打开了；
- `6199` 在监听，且有一条 `ESTABLISHED` 连接：说明 AstrBot 和 SnowLuma 已经接上头了。

### 10.3 对照日志关键词排错

| 日志里看到什么 | 啥意思 | 怎么处理 |
| --- | --- | --- |
| `session started: UIN=<目标号>` | SnowLuma 认出目标 QQ 了 | 正常，继续 |
| `[astrbot-reverse] connected` | SnowLuma 连上 AstrBot 了 | 正常，继续 |
| `ApiNotAvailable` | AstrBot 想回消息，但没连上 OneBot 客户端 | 去查反向 WS 有没有连上 `6199` |
| `无法识别的消息类型` | AstrBot 收到的消息格式不对 | 把反向 WS 客户端的格式改成 `array` |
| `EADDRINUSE` | 端口被占了（多半是旧号或另一个 SnowLuma 没关干净） | 退掉旧号会话，彻底关掉 SnowLuma 后只启动目标号 |
| `not in the session allowlist` | 被 AstrBot 白名单拦住了 | 把完整 `Session ID` 加进 AstrBot 访问控制白名单 |
| `snowluma.access_token` 为空或报 `HTTP 401` | 没填 token，或者抄了旧号的 token | 去当前目标号的 HTTP 3000 配置里重新复制一份 |
| “群主动消息需要群主打开…” | 这是 `qq_official` 官方接口的权限提示 | 别拿它来判断 SnowLuma，那是另一条通道的事 |

### 10.4 都绿了，再去测试群发一条

前面全确认没问题了，再挑一个**明确同意测试的群**发一条真实的测试消息。动手前，在 Web 控制台再瞄一眼“当前发送目标”是不是这个测试群。

- 没加进白名单的群，别硬往里注命令。
- 别把“仅测试”当成“只在自己屏幕上预览”，群里是真的会出消息的。
- 点了一次发送如果转圈或者超时，**千万别连着猛点**，先去翻日志和群聊记录，确认到底发没发出去。
- 发完去群里看一眼，确认说话的头像是目标机器人号，而不是旧号或者你自己的大号。

---

## 十一、以后再换机器人 QQ 号，照这 10 步走

1. 桌面 QQ 退掉旧号，登新号。
2. 让 SnowLuma 认出新 UIN，生成 `onebot_<新QQ号>.json`。
3. 彻底关掉 SnowLuma，确认旧号的 OneBot 会话已经退干净，别跟新号抢 `3000/3001`。
4. 只配新号对应的 JSON：HTTP 3000 选 `string`，反向 WS 客户端选 `array` 并连向 `6199`。
5. 把新号 HTTP 3000 里的 `token` 复制到项目 `snowluma.access_token`。
6. 把项目 `bot.self_id` 改成新机器人 QQ 号。
7. 把 `bot.groups` 改成新号实际加了的群，`default_group` 从里面挑一个。
8. 把新号所在群的完整 `Session ID` 加进 AstrBot 框架白名单。
9. 先只检查登录账号、监听端口和 `ESTABLISHED` 连接。
10. 全都正常后，再在批准过的测试群里发一条真消息收尾。

---

## 十二、还是不通？按这 8 步从头捋一遍

遇到问题千万别同时乱改 token、插件和白名单，从上往下逐条排除最快：

1. **桌面 QQ 登的是目标号吗？** 不是就先别往下看了，先把号切对。
2. **SnowLuma 日志里打出目标 UIN 的 `session started` 了吗？** 没有就先查启动和 QQ 登录。
3. **`3000` 和 `5099` 端口在监听吗？** 没有就去查 Node 版本是不是太老、端口是不是被占了。
4. **`6199` 有没有 `ESTABLISHED` 连接？** 没有就回去查 SnowLuma 的反向 WS 客户端配置。
5. **HTTP 能正常返回目标 QQ 的登录信息（`get_login_info`）吗？** 不能就是 `token` 没填对。
6. **群消息有没有被 `session allowlist` 拦下来？** 有就去补 AstrBot 白名单。
7. **目标机器人真的在这个群里吗？** 它都不在群里，神仙配置也发不进去。
8. **上面 7 条全没问题？** 那就可以去批准的测试群发一条验证了。

把这 8 个问题顺着过一遍，基本上“账号登错”“SnowLuma 没跑起来”“线没接上”“token 抄错了”“白名单没放行”还是“机器人根本没进群”，一眼就能分清。
