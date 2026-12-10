#!/usr/bin/env python3
"""把作业里已通过的代码重新提交到题库，让题库把题目标记为已解决。

用法:
    python ace_submit.py "http://47.120.23.84/group/assign/<groupId>/<assignId>"
    python ace_submit.py <作业链接> --dry-run        # 只看计划，不提交
    python ace_submit.py <作业链接> --yes            # 不再二次确认
    python ace_submit.py <作业链接> --only C1287,C1289
"""

import argparse
import json
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

STATUS_LABELS = {0: "判题中", 1: "通过", 2: "不通过", 3: "编译错误", 4: "系统错误"}
SUBMIT_TYPE_LABELS = {0: "普通", 1: "作业", 2: "题集", 3: "比赛"}


class ApiError(RuntimeError):
    pass


class OJClient:
    def __init__(self, base_url, token, tenant_id, cookie=""):
        self.base_url = base_url.rstrip("/")
        self.headers = {
            "Authorization": f"Bearer {token}",
            "tenant-id": str(tenant_id),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        }
        if cookie:
            self.headers["Cookie"] = cookie

    def request(self, method, path, query=None, body=None):
        url = self.base_url + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=self.headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise ApiError(f"HTTP {exc.code}: {detail[:200]}") from None
        except urllib.error.URLError as exc:
            raise ApiError(f"网络错误: {exc.reason}") from None
        if payload.get("code") != 0 or payload.get("ok") is False:
            raise ApiError(payload.get("msg") or json.dumps(payload, ensure_ascii=False)[:200])
        return payload.get("data")


def parse_assignment_url(url):
    match = re.search(r"/group/assign/(\d+)/(\d+)", url)
    if not match:
        sys.exit(f"无法从链接解析作业 ID: {url}")
    parsed = urllib.parse.urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}", match.group(1), match.group(2)


def load_auth(cookie_file, token, tenant_id):
    """优先用 --token；否则从浏览器导出的 cookie 文件里取 token 和 tenantId。"""
    cookie = ""
    if token:
        return token, tenant_id or "1", cookie
    try:
        with open(cookie_file, encoding="utf-8") as fh:
            cookie = fh.read().strip()
    except OSError:
        sys.exit(f"读取 cookie 文件失败: {cookie_file}（可用 --token 直接传 token）")
    values = {}
    for part in cookie.split(";"):
        if "=" in part:
            key, value = part.split("=", 1)
            values[key.strip()] = urllib.parse.unquote(value.strip()).strip('"')
    token = values.get("token")
    if not token:
        sys.exit(f"cookie 文件里没有 token 字段: {cookie_file}")
    return token, tenant_id or values.get("tenantId") or "1", cookie


def fetch_history(client, problem_id, page_size=50):
    records = []
    page = 1
    while True:
        data = client.request(
            "GET",
            "/api/jinji/submission/history",
            query={"problemId": problem_id, "scope": "mine", "current": page, "size": page_size},
        ) or {}
        records.extend(data.get("records") or [])
        if page >= int(data.get("pages") or 1):
            return records
        page += 1


def latest_accepted(records):
    accepted = [r for r in records if int(r.get("status") or 0) == 1]
    if not accepted:
        return None
    return max(accepted, key=lambda r: str(r.get("createTime") or ""))


def fetch_code(client, problem_id, record):
    if isinstance(record.get("code"), str) and record["code"].strip():
        return record["code"]
    detail = client.request(
        "GET",
        "/api/jinji/submission/history/detail",
        query={"id": record["id"], "problemId": problem_id, "scope": "mine"},
    ) or {}
    code = detail.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ApiError(f"提交记录 {record['id']} 没有取到代码")
    return code


def bank_status(client, problem):
    """题库列表接口返回 finished/attempted，用来判断题目是否已被标记解决。"""
    data = client.request(
        "GET",
        "/api/jinji/problem/page",
        query={"current": 1, "size": 10, "keyword": problem["num"]},
    ) or {}
    for record in data.get("records") or []:
        if str(record.get("id")) == str(problem["id"]):
            return bool(record.get("finished")), bool(record.get("attempted"))
    return None, None


def submit(client, problem_id, lang_id, lang_name, code):
    data = client.request(
        "POST",
        "/api/jinji/submission/judge",
        body={
            "problemId": str(problem_id),
            "language": lang_id,
            "languageName": lang_name,
            "code": code,
            "type": "submit",
            "randId": str(random.randint(100000, 999999)),
        },
    ) or {}
    submission_id = data.get("submissionId")
    if not submission_id:
        raise ApiError("提交请求没有返回 submissionId")
    return submission_id


def wait_result(client, submission_id, timeout=180, interval=1.5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = client.request("GET", f"/api/jinji/submission/progress/{submission_id}") or {}
        if int(data.get("status") or 0) != 0:
            return data
        time.sleep(interval)
    return None


def build_plan(client, problems, only, force):
    plan = []
    for problem in problems:
        if only and problem["num"] not in only and str(problem["id"]) not in only:
            continue
        entry = {"problem": problem, "skip": None, "record": None}
        try:
            finished, _ = bank_status(client, problem)
            entry["finished"] = finished
            record = latest_accepted(fetch_history(client, problem["id"]))
        except ApiError as exc:
            entry["skip"] = f"查询失败: {exc}"
            plan.append(entry)
            continue
        if record is None:
            entry["skip"] = "历史记录里没有通过的提交"
        elif finished and not force:
            entry["skip"] = "题库已标记为已解决"
        else:
            entry["record"] = record
        plan.append(entry)
    return plan


def print_plan(base_url, plan):
    print("\n=== 计划 ===")
    for entry in plan:
        problem = entry["problem"]
        head = f"{problem['num']} {problem['title']}"
        if entry["skip"]:
            print(f"  [跳过] {head} —— {entry['skip']}")
            continue
        record = entry["record"]
        kind = SUBMIT_TYPE_LABELS.get(int(record.get("submitType") or 0), "未知")
        print(
            f"  [提交] {head}\n"
            f"         来源提交 {record['id']}（{record.get('createTime')}，{kind}，"
            f"{record.get('languageName')}）\n"
            f"         目标 {base_url}/problems/{problem['id']}"
        )


def run(client, base_url, plan, delay):
    ok_count = 0
    fail_count = 0
    print("\n=== 执行 ===")
    for entry in plan:
        problem = entry["problem"]
        if entry["skip"]:
            continue
        record = entry["record"]
        head = f"{problem['num']} {problem['title']}"
        try:
            code = fetch_code(client, problem["id"], record)
            submission_id = submit(
                client, problem["id"], record.get("language"), record.get("languageName"), code
            )
            result = wait_result(client, submission_id)
            if result is None:
                print(f"  [超时] {head} —— 提交 {submission_id} 判题未在限定时间内结束")
                fail_count += 1
                continue
            status = int(result.get("status") or 0)
            finished, _ = bank_status(client, problem)
            mark = "题库已标记已解决" if finished else "题库仍未标记已解决"
            print(
                f"  [{'成功' if status == 1 else '失败'}] {head} —— "
                f"{STATUS_LABELS.get(status, status)}，得分 {result.get('score')}，"
                f"新提交 {submission_id}，{mark}"
            )
            if status == 1:
                ok_count += 1
            else:
                fail_count += 1
        except ApiError as exc:
            print(f"  [失败] {head} —— {exc}")
            fail_count += 1
        if delay:
            time.sleep(delay)
    return ok_count, fail_count


def main():
    parser = argparse.ArgumentParser(description="把作业中已通过的代码重新提交到题库")
    parser.add_argument("url", help="作业链接，例如 http://47.120.23.84/group/assign/<groupId>/<assignId>")
    parser.add_argument("--cookie-file", default="cookie.txt", help="浏览器导出的 cookie 文件（默认 cookie.txt）")
    parser.add_argument("--token", help="直接指定 token，优先于 cookie 文件")
    parser.add_argument("--tenant-id", help="租户 ID，默认取 cookie 里的 tenantId 或 1")
    parser.add_argument("--only", help="只处理指定题号或题目 ID，逗号分隔")
    parser.add_argument("--force", action="store_true", help="题库已标记已解决的题目也重新提交")
    parser.add_argument("--delay", type=float, default=3.0, help="两次提交之间的间隔秒数（默认 3）")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不提交")
    parser.add_argument("--yes", action="store_true", help="跳过提交前的确认")
    args = parser.parse_args()

    base_url, group_id, assign_id = parse_assignment_url(args.url)
    token, tenant_id, cookie = load_auth(args.cookie_file, args.token, args.tenant_id)
    client = OJClient(base_url, token, tenant_id, cookie)

    try:
        problems = client.request("GET", f"/api/jinji/ojGroupAssign/problems/{assign_id}") or []
    except ApiError as exc:
        sys.exit(f"获取作业题目失败: {exc}\n若提示凭证过期，请重新导出 cookie 到 {args.cookie_file}")
    if not problems:
        sys.exit("作业里没有题目")

    only = {item.strip() for item in args.only.split(",") if item.strip()} if args.only else None
    print(f"作业 {assign_id}（群组 {group_id}）共 {len(problems)} 题")
    plan = build_plan(client, problems, only, args.force)
    print_plan(base_url, plan)

    targets = [e for e in plan if not e["skip"]]
    if args.dry_run or not targets:
        print("\n未提交任何代码。")
        return
    if not args.yes:
        answer = input(f"\n将提交 {len(targets)} 道题，确认继续？[y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("已取消。")
            return

    ok_count, fail_count = run(client, base_url, plan, args.delay)
    print(f"\n完成：成功 {ok_count}，失败 {fail_count}，跳过 {len(plan) - len(targets)}")
    sys.exit(1 if fail_count else 0)


if __name__ == "__main__":
    main()
