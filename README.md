# GPNU-OJ-Submit —— 自动把作业代码提交到题库

学校 OJ（竞极 Ace）有个问题：在作业里通过的题目，题库不会标记为「已解决」。
这个脚本会把作业中每道题**最新一次通过的代码**重新提交到题库，让题库正常打上已解决标记。

- 脚本：[oj_submit.py](oj_submit.py)
- 认证：运行目录下自备 `cookie.txt`（浏览器导出的 cookie，含 `token` 和 `tenantId`），该文件已被 `.gitignore` 忽略，不会进仓库

## 环境要求

- Python 3.8+，只用标准库，无需 `pip install`
- 能访问 OJ 的网络环境

## 快速开始

```bash
# 1. 先看计划，不提交任何代码
python oj_submit.py "http://47.120.23.84/group/assign/2102204465507569665/2125194383618265090" --dry-run

# 2. 确认无误后提交（会先询问确认）
python oj_submit.py "http://47.120.23.84/group/assign/2102204465507569665/2125194383618265090"

# 3. 跳过确认直接跑
python oj_submit.py "<作业链接>" --yes
```

作业链接就是网页上打开作业详情页的地址，格式为
`http://<OJ域名>/group/assign/<groupId>/<assignId>`。

## 参数

| 参数 | 说明 |
| --- | --- |
| `url` | 作业链接（必填） |
| `--dry-run` | 只打印计划，不提交 |
| `--yes` | 跳过提交前的确认 |
| `--only C1287,C1289` | 只处理指定题号或题目 ID，逗号分隔 |
| `--force` | 题库已标记「已解决」的题目也重新提交 |
| `--delay 3` | 两次提交之间的间隔秒数，默认 3 |
| `--cookie-file cookie.txt` | cookie 文件路径，默认 `cookie.txt` |
| `--token <token>` | 直接指定 token，优先于 cookie 文件 |
| `--tenant-id <id>` | 租户 ID，默认取 cookie 里的 `tenantId`，再默认 `1` |

## 工作流程

脚本直接调用 OJ 的 `/api/jinji` 接口，不依赖浏览器：

1. `GET ojGroupAssign/problems/{assignId}` —— 取作业里的全部题目，得到每道题的题库链接 `/problems/{id}`
2. `GET submission/history?problemId=..&scope=mine` —— 翻页拉取自己在该题的全部提交记录，
   取**最新且通过（status = 1）**的那一条，代码取记录里的 `code`
3. `POST submission/judge` —— 用**与原提交完全相同的语言**（`language` + `languageName`）重新提交到题库
4. `GET submission/progress/{submissionId}` —— 轮询判题结果
5. `GET problem/page?keyword=<题号>` —— 校验题库是否已把该题标记为已解决

默认会跳过两类题目：历史记录里没有通过记录的、题库已经标记为已解决的。

## 判题状态

| status | 含义 |
| --- | --- |
| 0 | 判题中 |
| 1 | 通过 |
| 2 | 不通过 |
| 3 | 编译错误 |
| 4 | 系统错误 |

退出码：全部成功为 `0`，有失败为 `1`。

## 常见问题

**提示凭证过期 / HTTP 500**

token 失效了。重新登录 OJ，从浏览器导出 cookie 覆盖 `cookie.txt`（需要包含 `token` 和 `tenantId` 字段），或者用 `--token` 直接传。

**输出中文乱码**

Windows 终端编码不是 UTF-8 时会乱码，可以加环境变量：

```bash
PYTHONIOENCODING=utf-8 python oj_submit.py "<作业链接>" --dry-run
```

**某道题被跳过**

- 「历史记录里没有通过的提交」：这道题你还没 AC 过，脚本不会提交
- 「题库已标记为已解决」：已经达到目的，加 `--force` 才会重提

## 注意

- 每一次运行都会在 OJ 账号下真实新增提交记录（普通提交，不影响作业成绩）
- 建议先用 `--dry-run` 看一遍计划再提交
- 脚本只重新提交**已经通过**的代码，不会改动代码内容，也不会替你写题
- `cookie.txt` 里是登录凭证，不要提交到任何公开仓库
