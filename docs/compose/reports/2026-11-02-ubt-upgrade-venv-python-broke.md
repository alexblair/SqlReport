# 2026-11-02 UBT 系统升级后 SqlReport 启动失败：根因与修复实录

状态：**已修复并验证**（采用方案 B：补回 python3.12 解释器 + 复原 venv）

## 1 现象

`python server.py` 报 `ModuleNotFoundError: No module named 'markdown'`（markdown_render.py:20），
链条 server.py → config.py → api_handler.py → report.py → render.py → markdown_render.py。

## 2 根因

仓库 venv 由 **Python 3.12** 创建，`pyvenv.cfg` 中 `include-system-site-packages = false`，
依赖（markdown 3.10.3 / pygments / redis / pytest / mysql-connector）只装在
`venv/lib/python3.12/site-packages`。

系统升级到 **Ubuntu 26.04 + Python 3.14** 后：

- `/usr/bin/python3 -> python3.14`，`/usr/bin/python3.12` 解释器被移除
- `dpkg -l` 只剩 `libpython3.12-stdlib/minimal`，`python3.12` 可执行包已不在
- venv 内 `bin/python3 -> /usr/bin/python3`（悬空指向 3.14）

于是激活 venv 实际跑 3.14，只会去 `venv/lib/python3.14/site-packages`（不存在）找包；
3.12 的 site-packages 被判为版本不匹配目录而忽略。**所有第三方依赖因此全部不可见**
（`venv/bin/pip` 报 `No module named 'pip'`，`import redis` 同样失败）。

结论：**代码无问题，是系统 Python 大版本切换导致 venv 失效**；`apt upgrade` 无法修复，
因为 venv 不会随系统 Python 自动重建。

## 3 执行方案 B 时踩的坑（重要）

首次按 main 池地址下载 `python3.12-venv` deb 失败：

```
dpkg-deb: error: 'python3.12-venv_3.12.3-1ubuntu0.17_amd64.deb' is not a Debian format archive
```

原因：**`python3.12-venv` 在 universe 池，不在 main 池**。
`pool/main/p/python3.12/` 下只有 `python3.12` 与 `python3.12-minimal`（这两个已装成功），
venv 包地址应为：

```
https://archive.ubuntu.com/ubuntu/pool/universe/p/python3.12/python3.12-venv_3.12.3-1ubuntu0.17_amd64.deb
```

另外两个环境约束：
- `/var/lib/dpkg` 为只读挂载，`dpkg -i` 需提权（danger-full-access）执行
- 提权执行的进程看不到 `/tmp`，deb 必须放在工作区内再安装

## 4 修复步骤（已执行）

```bash
cd /opdev/SqlReport/run-logs
curl -fsSL -o p312venv.deb \
  https://archive.ubuntu.com/ubuntu/pool/universe/p/python3.12/python3.12-venv_3.12.3-1ubuntu0.17_amd64.deb
dpkg -i p312venv.deb                     # 需提权，/var/lib/dpkg 只读

# 复原被改名的旧 venv 并重指解释器（原软链 python* -> /usr/bin/python3，已悬空）
ln -sfn /usr/bin/python3.12 venv.bak.3.12/bin/python3.12
ln -sfn python3.12          venv.bak.3.12/bin/python3
ln -sfn python3             venv.bak.3.12/bin/python
mv venv.bak.3.12 venv                    # 必须改回原名，否则 sys.prefix 与 shebang 失配
rm -f run-logs/*.deb
```

## 5 验证结果（证据）

| 检查 | 结果 |
|------|------|
| `venv/bin/python -V` | Python 3.12.3 |
| `import markdown,pygments,redis,mysql.connector,pytest` | 全部 OK（markdown 3.10.3 / pygments 2.21.0 / redis 8.1.0 / pytest 9.1.1） |
| `venv/bin/pip --version` | pip 26.2.1 |
| `import server`（原报错链） | 通过，无异常 |
| `markdown_render.render_markdown()` | 正常产出 HTML |
| `./test_env.sh start` | `[ OK ] 测试环境已启动`，`/login = 200`，`/ = 302` |
| `dpkg -l python3.12 python3.12-venv` | 均 `ii 3.12.3-1ubuntu0.17` |

## 6 预防

系统做大版本升级后，先跑一次 `venv/bin/python -V` 与 `venv/bin/python -c "import markdown"` 自检；
若解释器大版本变化，用 `python3 -m venv` 重建并 `pip install -r requirements.txt`，不要指望 apt 自动修复。
