中文 | [English](README.en.md)

# wechat-cua  （适用 Mac 微信 4.1.8）

### 欢迎指出bug，欢迎pull requests

这是一个 Agent Skill：装上后，Claude Code、Codex、Cursor 等 agent 会用 [Cua Driver](https://github.com/trycua/cua) 在**宿主机后台**操控 Mac 微信：读最新消息、点开会话、翻聊天记录、起草并在你确认后发送，不抢前台、不动鼠标、不用虚拟机。

**Cua Driver 下载**：
[点击前往](https://github.com/trycua/cua)

**文档**：
[实验记录](docs/FINDINGS.md) |
[English README](README.en.md)

|  环境  | 版本 |
| :----: | :--: |
|   OS   | [![macOS](https://img.shields.io/badge/macOS-27-white?logo=apple&logoColor=white)](https://www.apple.com/macos/) |
|  微信  | [![Wechat](https://img.shields.io/badge/%E5%BE%AE%E4%BF%A1-4.1.8-07c160?logo=wechat&logoColor=white)](https://mac.weixin.qq.com/) |
| Cua Driver | [![Cua Driver](https://img.shields.io/badge/Cua%20Driver-MCP-black)](https://github.com/trycua/cua) |

## 安装

前置条件：Mac 上装好 [Cua Driver](https://github.com/trycua/cua)，并给它「辅助功能」和「屏幕录制」权限；agent 里能调用 Cua Driver 的工具（MCP 或 CLI）。

用 [skills CLI](https://github.com/vercel-labs/skills)（需要 Node.js）：
```shell
npx skills add wousp112/wechat-cua        # 装到当前项目
npx skills add wousp112/wechat-cua -g     # 装到用户目录，所有项目可用
```

手动安装：把 `skills/wechat-cua` 整个目录复制到 agent 的 skills 目录。
```shell
git clone https://github.com/wousp112/wechat-cua.git
cp -R wechat-cua/skills/wechat-cua ~/.claude/skills/    # Claude Code
cp -R wechat-cua/skills/wechat-cua ~/.agents/skills/    # Codex 等读 ~/.agents/skills 的 agent
```

装好后对 agent 说「在微信里打开文件传输助手」这类话即可触发。操作手册在 [SKILL.md](skills/wechat-cua/SKILL.md)。

## 能做什么

| 能力 | 条件 | 依据 |
| :--- | :--- | :--- |
| 读消息 | ✅ 后台 | 窗口露出一条边（最少 4 点）再截图，和前台截图逐像素一致，只差输入光标 |
| 点开会话 | ✅ 后台 | 真鼠标停在 A 行，后台点 B 行，打开的是 B：微信认事件坐标，不认真鼠标 |
| 翻聊天记录、翻会话列表 | ✅ 后台 | 两种方式：1）`wx_scroll.py` 用 CoreGraphics + `CGEventPostToPid` 附带窗口号与窗口内坐标纯后台滚动（需宿主有辅助功能权限；在微信 4.1.8 完全被遮挡后台实测：聊天区与左侧列表均往返滚动成功且未抢前台）；2）回退 Cua `scroll`（后台滚动后露边截图，前台核对一致） |
| 往当前会话打字、粘贴 | ✅ 后台 | `type_text` 和粘贴都进了当前会话的输入框 |
| 发送 | ✅ 后台，你确认后 | 在文件传输助手发了一条测试消息：回车一次，气泡出现，前台核对一致 |
| 发文件、图片 | ⚠️ 只测到输入框 | 图片和 zip 文件都粘进了输入框；没有发出 |
| 按名字找人并打开 | ✅ 后台 | `wx_find.py`：后台滚左侧列表 + OCR，名字完全一致才点。找文件传输助手 3 次都打开了，前台没有切到微信 |
| 微信自带搜索 | ⚠️ 只能前台 | 后台打的字能进搜索框，但结果弹窗只在微信是前台程序时出现 |

## 读消息：为什么截图会是旧的，怎么拿到新画面

微信是 Qt 程序。窗口被别的窗口**完全挡住**时，它不再绘制，截图停在上一次的画面。

| 做法 | 结果 |
| :--- | :--- |
| 直接后台截图 | 旧画面 |
| 窗口尺寸 +1 再还原 | 旧画面 |
| 横移窗口，但仍完全被挡住 | 旧画面 |
| 挪动窗口，露出一条边（4 点就够） | 新画面，之后持续重绘 |

所以 skill 的做法是：用 `wx_uncover.py` 算出最小的挪动，露边、截图、挪回原处，约 1 秒，不抢前台。截图再交给 macOS 自带的 Vision 做 OCR（`wx_ocr.sh`），原始分辨率下逐字正确。找不到能露边的位置时，退回「微信到前台一下」。

```shell
$ python3 skills/wechat-cua/scripts/wx_uncover.py --shot /tmp/wx.png
{"covered": true, "original": {"x": 529, "y": 131, ...}, "peek": {"x": 529, "y": 267, ...}, "fresh": true, ...}
$ sh skills/wechat-cua/scripts/wx_ocr.sh /tmp/wx.png 730 0 1828 1276
37 760  文件传输助手
758 1148  wechat-cua skill 测试消息 2026-12-02
```

辅助功能树里只有窗口按钮和菜单栏，读不到聊天内容，所以只能截图。

## 工作流

[SKILL.md](skills/wechat-cua/SKILL.md) 里每个工作流都写了步骤、Cua Driver 调用和核对方法：

1. 确认当前会话
2. 按名字找到某人或某群并打开（后台滚列表 + OCR；联系人先切到通讯录）
3. 检查有没有新消息（只看列表，不点开，免得清掉未读）
4. 读最近 N 条并总结（滚一屏、OCR 一屏、去重）
5. 起草回复，你确认后发送（回车只按一次，发完核对）
6. 发文件或图片（剪贴板粘贴，完整保存并还原你的剪贴板）
7. 多个会话的批量操作（逐个确认，出错即停）

另有一张出错恢复表：旧画面、字进错会话、点击没生效、没找到或同名、弹出窗口、掉线。

## 大家遇到的问题，这里怎么处理

来自 GitHub 上 wxauto、pywechat、WeChatFerry、WeChat-MCP 的 issue，以及 X、V2EX、linux.do 上的讨论。

| 问题 | 这里的做法 |
| :--- | :--- |
| 被踢下线、封号 | 只用后台点击、滚动、粘贴和少量打字；每步前后查微信 pid 和崩溃文件，变了就停 |
| 发错人 | 打字前用新画面读出会话标题，逐字对上才打；发送前给你看标题和内容 |
| 看不到新消息、截图是旧的 | 露边截图，见上一节 |
| Mac 微信 4.x 读不到界面结构 | 不依赖辅助功能树，用截图 + 系统 OCR |
| 抢鼠标、抢前台 | 全部在后台，真鼠标不动；只有用微信自带搜索才要前台，默认不用 |
| 同名联系人 | 列表里有两行同名就停下问你 |
| 弹窗挡住 | `list_windows` 找出弹出窗口单独处理 |
| 中文输入法吞字 | `type_text` 直接打出中文（实测整句无错字）；长文本用剪贴板粘贴 |

## 状态检查
每次操作前后看一眼状态（skill 会自动跑）：
```shell
$ sh skills/wechat-cua/scripts/wx_state.sh
20:25:14 pid=4242 dumps=6 front=Terminal
```
四项依次是时间、微信 pid、崩溃文件数、前台程序。pid 变了或崩溃文件变多，立刻停下。

## 示例
> [!NOTE]
> 需要先装好 Cua Driver，并给它「辅助功能」和「屏幕录制」权限。下面是 Agent 里的 MCP 调用，CLI 参数相同。x、y 是上一张截图里的像素坐标。

**请先登录 Mac 微信客户端**

```js
// 找到微信主窗口，记下 pid 和 window_id
list_windows({app: "WeChat"})

// 露边（坐标来自 wx_uncover.py），之后的截图都是新画面
set_window_frame({pid: 4242, window_id: 12345, x: 529, y: 267, width: 914, height: 638})
get_window_state({pid: 4242, window_id: 12345, include_accessibility_tree: false})

// 后台点开一个会话；翻聊天记录推荐使用连续触控板滚动（纯后台，不依赖窗口焦点）
run_steps({pid: 4242, window_id: 12345, delivery_mode: "background",
  steps: [{tool: "click", args: {x: 300, y: 387}}]})
// 终端执行：python3 skills/wechat-cua/scripts/wx_scroll.py up --pane chat --pixels 480
// 若宿主缺少辅助功能权限，可回退 Cua scroll：
scroll({pid: 4242, window_id: 12345, x: 750, y: 460, direction: "up", amount: 10})

// 后台往当前会话打字；你确认标题和内容后，才按一次回车
type_text({pid: 4242, window_id: 12345, text: "你好"})
press_key({pid: 4242, window_id: 12345, key: "return"})

// 挪回原处
set_window_frame({pid: 4242, window_id: 12345, x: 529, y: 131, width: 914, height: 638})
```

**按名字找到并打开一个会话**（后台，不用搜索框）：

```shell
python3 skills/wechat-cua/scripts/wx_find.py "文件传输助手" --open
# {"found": true, "matches": [{"text": "文件传输助手", "x": 274, "y": 781}], "screens": 4, "title": "文件传输助手", "title_ok": true}
```

微信自带的搜索框为什么不用：后台打的字能进搜索框，但结果弹窗只在微信是前台程序时出现，后台按方向键、回车都打不开结果。

## 原理

**微信怎么发现自动化。** 微信主程序库导入了 `CGEventTapCreateForPid`、`CGEventGetIntegerValueField`、`proc_pidpath`：它能监听发给自己的输入事件，读出事件的来源进程，再查出来源程序的路径。社区反馈里，电脑操控 Agent 被微信强制退出重登，多发生在打字那一下。本仓库的测试里，后台点击、滚动、打字、粘贴和一次回车发送都没有触发掉线。

**后台点击怎么做到。** Cua Driver 的后台点击分两步：
1. 让微信「以为自己是活动窗口」，但不把窗口提到最前（左上角红黄绿按钮从灰变彩色）。
2. 把鼠标事件直接投给微信进程（`SLEventPostToPid`），不经过真鼠标，所以你的鼠标不动。

**纯后台触控板滚动怎么做到（`wx_scroll.py`）。** 参考 [@unixzii](https://x.com/unixzii/status/2132849057978818857) 的思路，`wx_scroll.py` 用 CoreGraphics 的 `CGEventCreateScrollWheelEvent2`（`kCGScrollEventUnitPixel`）配合 `CGEventPostToPid` 在纯后台滚动新版微信：`--mode auto` 对聊天区构造约 0.55s、~40 个事件的连续触控板手势序列（`kCGScrollWheelEventIsContinuous=1`、`CGScrollPhase` `Began → Changed* → Ended` 与可选 `CGMomentumScrollPhase`），对左侧会话列表自动使用 `ScrollPhase=0` 连续像素事件（实测微信 4.1.8 左侧列表不响应非零 `ScrollPhase`）。同时为事件写入目标窗口号（`field 51`）与窗口内坐标（`CGEventSetWindowLocation`），即使微信主窗口被完全遮挡或存在隐藏辅助窗口也能准确命中滚动区域。微信全程保持在后台，真鼠标不动；读取变化后的内容需配合 `wx_uncover.py` 露边拿新画面。前提是运行脚本的终端或宿主进程已获得 macOS「辅助功能」权限（否则退出码 6，自动回退 Cua `scroll`）。

**打字为什么进当前会话。** 推测：`type_text` 按进程投递按键时，只要有会话打开，微信就把按键交给这个会话的输入框，不管搜索框里有没有光标。在「通讯录」页（右边没有聊天输入框），后台打的字进了搜索框。前台键盘事件走系统的正常路径，交给真正有焦点的控件，所以能进搜索框。

## 对标 WorkBuddy

腾讯 WorkBuddy 的电脑操控插件（MIT 协议）也能在后台操作微信。下表左列来自对它 1.1.416 版的静态分析（读符号、导入表和反汇编，没有运行它，只列已确认的），右列是本仓库的实测。没有复制它的代码或提示词。

| 能力 | WorkBuddy（静态分析） | 本 skill（实测） |
| :--- | :--- | :--- |
| 拿新画面 | 按窗口号截图（`CGWindowListCreateImage`）；先按 pid 发「App 已激活」和窗口焦点事件，再反复截图等重绘。对被挡住的微信是否有效，没有实测 | 露边截图，与前台逐像素一致。用 Cua 做同类的「不升窗激活」（后台点一下标题栏空白处，红黄绿变彩色），被完全挡住的窗口仍是旧画面 |
| 读文字 | 没有 OCR（不链接 Vision 框架）；默认模式下截图只交给云端模型，主 agent 拿不到图 | macOS 自带 Vision OCR，截图不出本机 |
| 点击 | 按 pid 投递，带目标窗口号，不动鼠标；点击前后比对截图 | Cua 后台点击，同一类做法；点完用新画面核对 |
| 滚动 | 微信走普通像素滚轮按 pid 投递，先发一次鼠标移动（不是触控板式分阶段滚动） | `wx_scroll.py` 直接构造连续触控板事件序列（含 `ScrollPhase` / `MomentumPhase` 与目标坐标）按 pid 投递，不动真鼠标；无 PostEvent 权限时自动回退 Cua 后台 `scroll` |
| 打字 | AX 写值或按 pid 投递 Unicode 按键；后台不走剪贴板 | Cua `type_text`，同一类做法；长文本用剪贴板，用完完整还原 |
| 回车发送 | 回车被单独标为「无法校验」，走另一条投递路径 | 后台按一次回车，发出了，新画面核对 |
| 找联系人 | 没有专门工具，云端模型看图指挥「点搜索框、打字、点结果」 | 工作流 2：后台滚列表 + OCR，名字完全一致才后台点开 |
| 发送前确认 | 只写在提示词里，代码不强制 | 同样是 skill 里的规则，靠 agent 遵守；每条消息单独确认 |

## 为什么不需要虚拟机

另一种做法是把微信放进 macOS 虚拟机（Tart），Agent 通过 VNC 截图、点击、滚动、粘贴来操作（[原文](https://github.com/lycfyi/yskills/blob/main/docs/vnc-agent-desktop.md)）。

| | 宿主机（本仓库） | 虚拟机 + VNC |
| :--- | :--- | :--- |
| 资源 | 不额外占用 | 一台虚拟机（原文 4 核 / 8 GB） |
| 打扰 | 读、找人、点击、滚动、打字都在后台 | 完全隔离，宿主机不受影响 |
| 登录 | 用你平时那个微信 | 同一个号只能一处桌面登录，虚拟机里登录会把宿主机上的挤下线 |
| 滚动 | 后台，一次 10 格 | 能滚但慢：原文说一格约 1 像素 |
| 打字 | 后台进当前会话 | 剪贴板粘贴中文 |

日常用：宿主机更轻，不另开虚拟机，不换登录设备。要和日常微信完全隔离，用虚拟机。

## 常见问题

**Q：后台滚动 / 打字之后截图没变？**
A：多半已经生效，只是微信被完全挡住、没有重绘。用 `wx_uncover.py --shot` 露边再截图。

**Q：能自动回复、群发吗？**
A：不做。skill 每条消息都要你看过标题和内容、明确说「发」才按回车。

**Q：Windows 微信能用吗？**
A：不能。本仓库只针对 Mac 微信 4.1.8。

## 注意事项
- **打字前确认当前会话。** 后台打字进的是当前打开的会话，不是你刚点的搜索框。
- **发送前确认。** Agent 只在你看过会话标题和输入框内容、明确同意后按一次回车。
- **只信新画面。** 被完全挡住的微信窗口截图是旧的，核对标题前先露边或切前台。
- **截图里是你的聊天内容。** 发给云端模型前想清楚。
- 只在 Mac 微信 4.1.8 上测过，微信更新后可能失效。

## 交流

有问题或新发现，欢迎提 [Issue](https://github.com/wousp112/wechat-cua/issues)。

## 最后
如果对您有帮助，希望可以帮忙点个Star，如果您正在研究同样的问题，可以将右上角的 Unwatch 点为 Watching，以便在我更新实验结论后及时收到通知，感谢您的支持！

## 免责声明
代码仅用于对 macOS 后台输入技术的交流学习使用，禁止用于实际生产项目，请勿用于非法用途和商业用途！自动化操作个人微信可能违反微信服务条款，导致账号被限制或封禁，风险由使用者自行承担。如因此产生任何法律纠纷，均与作者无关！
