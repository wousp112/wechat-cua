[中文](README.md) | English

# wechat-cua  (for WeChat for Mac 4.1.8)

### Bug reports and pull requests are welcome

This is an Agent Skill: once installed, agents such as Claude Code, Codex and Cursor drive WeChat for Mac **in the background on the host** with [Cua Driver](https://github.com/trycua/cua): read the latest messages, open chats, scroll history, and draft a message that is sent only after you confirm, without taking the foreground, moving your mouse, or running a VM.

**Cua Driver**:
[Get it here](https://github.com/trycua/cua)

**Docs**:
[Experiment log](docs/FINDINGS.md) |
[中文 README](README.md)

| Environment | Version |
| :----: | :--: |
|   OS   | [![macOS](https://img.shields.io/badge/macOS-27-white?logo=apple&logoColor=white)](https://www.apple.com/macos/) |
| WeChat | [![Wechat](https://img.shields.io/badge/WeChat-4.1.8-07c160?logo=wechat&logoColor=white)](https://mac.weixin.qq.com/) |
| Cua Driver | [![Cua Driver](https://img.shields.io/badge/Cua%20Driver-MCP-black)](https://github.com/trycua/cua) |

## Install

Prerequisite: [Cua Driver](https://github.com/trycua/cua) installed on the Mac with Accessibility and Screen Recording granted, and its tools (MCP or CLI) available to your agent.

With the [skills CLI](https://github.com/vercel-labs/skills) (needs Node.js):
```shell
npx skills add wousp112/wechat-cua        # into the current project
npx skills add wousp112/wechat-cua -g     # into your user directory, for all projects
```

Manual: copy the whole `skills/wechat-cua` folder into your agent's skills folder.
```shell
git clone https://github.com/wousp112/wechat-cua.git
cp -R wechat-cua/skills/wechat-cua ~/.claude/skills/    # Claude Code
cp -R wechat-cua/skills/wechat-cua ~/.agents/skills/    # Codex and other agents that read ~/.agents/skills
```

Then ask your agent something like "open File Transfer in WeChat". The playbook is [SKILL.md](skills/wechat-cua/SKILL.md).

## What it can do

| Capability | Condition | Evidence |
| :--- | :--- | :--- |
| Read messages | ✅ Background | Uncover a strip of the window (4 pt is enough), then screenshot: pixel-identical to a foreground screenshot except the text caret |
| Open a chat | ✅ Background | Real pointer on row A, background click on row B opens B: WeChat uses the event coordinates, not the real pointer |
| Scroll chat history and the chat list | ✅ Background | Two options: 1) `wx_scroll.py` dispatches CoreGraphics scroll events with window ID + window-local coordinates via `CGEventPostToPid` (stays in background, pointer untouched; requires Accessibility permission for the script host; verified live on a fully covered WeChat 4.1.8 window for both the chat pane and chat list with zero foreground switch); 2) fallback to Cua `scroll` (background scroll + uncovered screenshot matched foreground) |
| Type or paste into the open chat | ✅ Background | `type_text` and paste both went into the open chat's input box |
| Send | ✅ Background, after you confirm | One test message sent in File Transfer: one Return, bubble appeared, foreground check matched |
| Send a file or image | ⚠️ Tested up to the input box | An image and a zip file were pasted into the box; not sent |
| Find by name and open | ✅ Background | `wx_find.py`: background-scrolls the left list and OCRs it, clicks only on an exact name match. Opened File Transfer 3 times out of 3; WeChat never became the frontmost app |
| WeChat's own search | ⚠️ Foreground only | Background-typed text reaches the search box, but the result popup appears only while WeChat is the frontmost app |

## Reading messages: why screenshots go stale and how to get a fresh one

WeChat for Mac is a Qt app. While its window is **fully covered** by other windows it stops painting, so a screenshot shows the last painted frame.

| Method | Result |
| :--- | :--- |
| Plain background screenshot | Stale |
| Resize by 1 pt and back | Stale |
| Move the window but keep it fully covered | Stale |
| Move the window so a strip is uncovered (4 pt is enough) | Fresh, and it keeps repainting |

So the skill uses `wx_uncover.py` to find the smallest move, uncovers a strip, takes the screenshot and moves the window back: about 1 second, no focus change. The screenshot then goes to macOS's built-in Vision OCR (`wx_ocr.sh`), exact at native resolution. If no strip can be uncovered, it falls back to bringing WeChat forward for a moment.

```shell
$ python3 skills/wechat-cua/scripts/wx_uncover.py --shot /tmp/wx.png
{"covered": true, "original": {"x": 529, "y": 131, ...}, "peek": {"x": 529, "y": 267, ...}, "fresh": true, ...}
$ sh skills/wechat-cua/scripts/wx_ocr.sh /tmp/wx.png 730 0 1828 1276
37 760  文件传输助手
758 1148  wechat-cua skill 测试消息 2026-12-02
```

The accessibility tree has only the window buttons and the menu bar, no chat content, so screenshots are the only way to read.

## Workflows

Each workflow in [SKILL.md](skills/wechat-cua/SKILL.md) lists the steps, the Cua Driver calls and how to verify:

1. Confirm the open chat
2. Find a person or group by name and open it (background list scroll + OCR; switch to Contacts for people not in the chat list)
3. Check for new messages (read the list only; opening a chat clears its unread badge)
4. Read the last N messages and summarize (scroll a screen, OCR a screen, de-duplicate)
5. Draft a reply and send it after you confirm (one Return, then verify)
6. Send a file or image (clipboard paste; your clipboard is saved in full and restored)
7. Work across several chats (confirm each one, stop on the first error)

Plus a recovery table: stale frames, text in the wrong chat, a click that did not land, name not found or duplicated, popups, logouts.

## Common problems and how this skill handles them

From issues on wxauto, pywechat, WeChatFerry and WeChat-MCP on GitHub, and discussions on X, V2EX and linux.do.

| Problem | What the skill does |
| :--- | :--- |
| Logged out or banned | Uses background clicks, scrolling, pasting and little typing; checks WeChat's pid and crash dumps before and after each step and stops on any change |
| Message sent to the wrong person | Reads the chat title from a fresh frame and matches it exactly before typing; shows you the title and text before sending |
| New messages not visible, stale screenshots | Uncovered screenshots, see above |
| WeChat 4.x on Mac exposes no UI structure | Does not rely on the accessibility tree; uses screenshots plus system OCR |
| Steals the mouse or the foreground | Everything runs in the background and the real pointer never moves; only WeChat's own search needs the foreground, and the skill does not use it by default |
| Two contacts with the same name | Stops and asks you |
| Popups in the way | Finds popup windows with `list_windows` and handles them separately |
| Input method drops characters | `type_text` types Chinese directly (a full sentence came out exact); long text goes through the clipboard |

## State check
Check the state before and after every action (the skill does this automatically):
```shell
$ sh skills/wechat-cua/scripts/wx_state.sh
20:25:14 pid=4242 dumps=6 front=Terminal
```
The four fields are: time, WeChat pid, crash-dump count, frontmost app. If the pid changes or the dump count grows, stop.

## Examples
> [!NOTE]
> Install Cua Driver and grant it Accessibility and Screen Recording first. These are MCP calls from an agent; the CLI takes the same arguments. x, y are pixel coordinates in the last screenshot.

**Log in to WeChat for Mac first**

```js
// Find the main window; note pid and window_id
list_windows({app: "WeChat"})

// Uncover a strip (frame from wx_uncover.py); screenshots are fresh from now on
set_window_frame({pid: 4242, window_id: 12345, x: 529, y: 267, width: 914, height: 638})
get_window_state({pid: 4242, window_id: 12345, include_accessibility_tree: false})

// Open a chat in the background; use wx_scroll.py for continuous trackpad scrolling
run_steps({pid: 4242, window_id: 12345, delivery_mode: "background",
  steps: [{tool: "click", args: {x: 300, y: 387}}]})
// Terminal: python3 skills/wechat-cua/scripts/wx_scroll.py up --pane chat --pixels 480
// Fallback to Cua scroll if the script host lacks Accessibility permission:
scroll({pid: 4242, window_id: 12345, x: 750, y: 460, direction: "up", amount: 10})

// Type into the open chat; press Return once only after you confirm the title and text
type_text({pid: 4242, window_id: 12345, text: "hello"})
press_key({pid: 4242, window_id: 12345, key: "return"})

// Move the window back
set_window_frame({pid: 4242, window_id: 12345, x: 529, y: 131, width: 914, height: 638})
```

**Find a chat by name and open it** (background, no search box):

```shell
python3 skills/wechat-cua/scripts/wx_find.py "文件传输助手" --open
# {"found": true, "matches": [{"text": "文件传输助手", "x": 274, "y": 781}], "screens": 4, "title": "文件传输助手", "title_ok": true}
```

Why not WeChat's own search box: background-typed text reaches it, but the result popup appears only while WeChat is the frontmost app, and background arrow keys or Return do not open a result.

## How it works

**How WeChat detects automation.** WeChat's main library imports `CGEventTapCreateForPid`, `CGEventGetIntegerValueField` and `proc_pidpath`: it can tap input events sent to itself, read each event's source process, and look up that program's path. In community reports, WeChat force-quits computer-use agents and logs them out mostly at the moment they type. In this repo's tests, background clicks, scrolling, typing, pasting and one Return to send did not cause a logout.

**How the background click works.** A Cua Driver background click has two parts:
1. Make WeChat believe its window is active without raising it (the traffic-light buttons turn from grey to colored).
2. Post the mouse events straight to WeChat's process (`SLEventPostToPid`), not through the real pointer, so your mouse does not move.

**How background trackpad scrolling works (`wx_scroll.py`).** Following [@unixzii](https://x.com/unixzii/status/2132849057978818857), `wx_scroll.py` uses CoreGraphics `CGEventCreateScrollWheelEvent2` (`kCGScrollEventUnitPixel`) with `CGEventPostToPid`: in `--mode auto`, it emits a ~0.55s, ~40-event phased trackpad sequence (`kCGScrollWheelEventIsContinuous=1`, `CGScrollPhase` `Began → Changed* → Ended`, plus optional `CGMomentumScrollPhase`) for the chat pane, and `ScrollPhase=0` continuous pixel events for the left chat list (measured on WeChat 4.1.8, where the left list ignores non-zero `ScrollPhase`). It also sets the target window number (`field 51`) and `CGEventSetWindowLocation` so events still land on the right pane even when WeChat is fully covered or has hidden auxiliary windows. WeChat stays in the background and the real pointer does not move; pair with `wx_uncover.py` to read the updated frame. Requirement: the terminal/host running `wx_scroll.py` must have macOS Accessibility (`PostEvent`) permission (otherwise exit code 6, and `wx_find.py` falls back to Cua `scroll`).

**Why typing goes to the open chat.** Likely cause: while a chat is open, keys posted to the process are handed to that chat's input box, wherever the caret is. On the Contacts page (no chat input box), background-typed text went into the search box. Foreground keystrokes take the normal system path to the control that has focus, so they reach the search box.

## Compared with WorkBuddy

Tencent's WorkBuddy computer-use plugin (MIT licensed) also drives WeChat in the background. The left column comes from static analysis of version 1.1.416 (symbols, imports and disassembly; it was not run; only confirmed items are listed). The right column is what this repo measured. None of its code or prompts are copied here.

| Capability | WorkBuddy (static analysis) | This skill (measured) |
| :--- | :--- | :--- |
| Fresh frame | Captures by window number (`CGWindowListCreateImage`); first posts "app activated" and window-focus events to the pid, then screenshots until it redraws. Whether this works on a covered WeChat was not measured | Uncovered screenshot, pixel-identical to the foreground. Cua's equivalent "activate without raising" (background click on the blank title area; traffic lights turn colored) leaves a fully covered window stale |
| Reading text | No OCR (Vision is not linked); in the default mode screenshots go only to a cloud model and the main agent never sees them | macOS's built-in Vision OCR; screenshots stay on the Mac |
| Click | Posted to the pid with the target window number, pointer untouched; screenshots compared before and after | Cua background click, the same kind of approach; checked with a fresh frame |
| Scroll | WeChat gets a plain pixel wheel posted to the pid after one mouse-move (not trackpad-style phased scrolling) | `wx_scroll.py` builds a continuous trackpad phase sequence (`ScrollPhase` / `MomentumPhase` + target coordinates) and posts via `CGEventPostToPid` without moving the pointer; falls back to Cua `scroll` if PostEvent permission is absent |
| Typing | AX value write or Unicode key events posted to the pid; the background path does not use the clipboard | Cua `type_text`, the same kind of approach; long text via the clipboard, restored in full afterwards |
| Return to send | Return is flagged separately as "not verifiable" and takes another delivery path | One background Return sent the message; checked with a fresh frame |
| Finding a contact | No dedicated tool; the cloud model directs "click search, type, click result" | Workflow 2: background list scroll + OCR, background click only on an exact name match |
| Confirm before sending | Only in the prompt, not enforced in code | Also a skill rule the agent must follow; each message confirmed separately |

## Why you don't need a VM

The other approach puts WeChat inside a macOS VM (Tart) and lets the agent take screenshots, click, scroll and paste over VNC ([source](https://github.com/lycfyi/yskills/blob/main/docs/vnc-agent-desktop.md)).

| | Host (this repo) | VM + VNC |
| :--- | :--- | :--- |
| Resources | Nothing extra | A VM (the source uses 4 cores / 8 GB) |
| Disruption | Reading, finding chats, clicks, scrolling and typing run in the background | Fully isolated; the host is untouched |
| Login | Your everyday WeChat | One account, one desktop login: signing in inside the VM logs the host out |
| Scrolling | Background, 10 notches at a time | Works but slowly: the source says one notch is about 1 px |
| Typing | Background into the open chat | Pastes Chinese from the clipboard |

For everyday use the host is lighter: no extra VM, no second login. To fully isolate your everyday WeChat, use a VM.

## FAQ

**Q: The screenshot did not change after a background scroll or typing?**
A: It most likely worked; WeChat was fully covered and did not repaint. Uncover a strip with `wx_uncover.py --shot` and take it again.

**Q: Can it auto-reply or mass-message?**
A: No. The skill presses Return only after you have seen the chat title and the text and said "send" for that message.

**Q: Does it work with WeChat for Windows?**
A: No. This repo targets WeChat for Mac 4.1.8 only.

## Notes
- **Confirm the open chat before typing.** Background typing goes into the open chat, not the search box you just clicked.
- **Confirm before sending.** The agent presses Return once, only after you have seen the chat title and the input box and agreed.
- **Trust only fresh frames.** A screenshot of a fully covered WeChat window is stale; uncover it or bring it forward before checking the title.
- **Screenshots contain your chats.** Think before sending them to a cloud model.
- Tested only on WeChat for Mac 4.1.8; a WeChat update may break this.

## Contact

Questions or new findings: open an [Issue](https://github.com/wousp112/wechat-cua/issues).

## Finally
If this helps you, please give it a Star. If you are researching the same problem, switch Unwatch to Watching (top right) to get notified when the findings are updated. Thank you!

## Disclaimer
This code is for learning and discussing macOS background input techniques only. Do not use it in production, for illegal purposes or commercially. Automating a personal WeChat account may violate WeChat's terms of service and get the account restricted or banned; you bear the risk. The author is not responsible for any legal disputes arising from its use.
