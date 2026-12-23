# 拼表验证工作台（Merge Workbench）

一个独立运行的桌面工具，用于通过拓扑界面提前验证八张源表到逾期清单的
拼表逻辑。每次处理都会保存方法说明、逐步中间表、旁证和最终结果，便于定位
记录在哪一步被筛选、补录、排除或聚合。

工作台不连接数据库、不上传业务数据，也不会修改正式应用。

## 功能

- 八张源表卡片、四张独立分支表和最终逾期清单组成的拓扑界面。
- 上传时按文件名忽略大小写匹配表代码，并检查工作簿、表头和有效数据行。
- 分支只依赖自己的源表；替换、取消源表后自动使受影响结果过期。
- 只有四张分支结果均基于当前源表生成，逾期清单才解锁。
- 支持一键选择多个源表，按文件名自动分配；同批同代码时靠后的有效文件生效。
- 已上传源表可以取消并重新上传，不会删除历史产物。
- 支持多步撤销及 `Ctrl+Z` / `Cmd+Z`；撤销拼表只恢复界面状态，不删除产物。
- 拼表在后台线程执行；拓扑、证据列表和方法详情均可滚动查看。
- 每次运行生成中文方法说明、JSON 清单、逐步 Excel、最终业务表和未纳入记录。
- 规则、执行引擎、Excel 适配器、状态控制器和界面相互分离，便于验证后移植。

## 环境与依赖

目标运行环境为 **Python 3.7.3 + tkinter**，同时兼容 Windows、macOS 和 Linux
的正常桌面 Python 环境。依赖固定为支持 Python 3.7 的版本：

- `openpyxl==3.1.3`
- `et-xmlfile==1.1.0`
- `ttkbootstrap==1.9.0`
- `pillow==9.5.0`

完整依赖见 [`merge_workbench/requirements.txt`](merge_workbench/requirements.txt)。

## 安装与运行

> **必须使用独立虚拟环境。** 禁止对全局/系统 Python 执行
> `pip install -r merge_workbench/requirements.txt`：本工具锁定的
> `pillow==9.5.0`、`openpyxl==3.1.3` 会降级全局包，影响其他项目
> （例如 `pdfplumber`、`pikepdf` 等要求更高版本 Pillow 的库）。
> 所有依赖安装与启动命令都必须通过下面虚拟环境内的解释器执行，
> 不要直接使用 `python` / `pip`。

### Windows

```bat
cd /d 你的路径\merge-workbench
py -3.7 -m venv mw_venv
mw_venv\Scripts\python.exe -m pip install --upgrade pip==24.0
mw_venv\Scripts\python.exe -m pip install -r merge_workbench\requirements.txt
mw_venv\Scripts\python.exe run_merge_workbench.py
```

若本机没有 Python 3.7，可把 `py -3.7` 换成 `python` 或 `py -3`（当前
Python 3.11 已实测可用）。

### macOS / Linux

```bash
cd /你的路径/merge-workbench
python3.7 -m venv mw_venv
mw_venv/bin/python -m pip install --upgrade 'pip==24.0'
mw_venv/bin/python -m pip install -r merge_workbench/requirements.txt
mw_venv/bin/python run_merge_workbench.py
```

macOS / Linux 同样必须使用 `mw_venv/bin/python` 安装和启动；没有
`python3.7` 时改用 `python3`。

也可以在仓库根目录用虚拟环境解释器以模块方式启动：

```text
mw_venv\Scripts\python.exe -m merge_workbench
```

程序根据自身文件位置确定运行目录，不依赖终端当前目录。
`mw_venv/` 已写入 `.gitignore`，不要提交虚拟环境。

## 使用顺序

1. 点击左侧源表卡片上传单个文件，或点击“一键上传多个源表”批量选择。
   文件名必须包含对应表代码，如 `YXQ007`，大小写不限。
2. 分支所需源表齐全后点击中间分支卡片。处理完成后可查看方法、数量变化、
   警告和旁证工作表。
3. 四张分支结果均为当前状态后，点击“逾期清单”生成最终表。
4. 使用“撤销”恢复上一次操作；使用卡片右下角“取消”移出当前源表。

所有产物保存在 `merge_workbench/runs/`，每次运行使用独立目录，不覆盖旧证据。

## 项目结构

```text
merge_workbench/
  domain.py            核心数据契约
  engine.py            流水线执行和步骤快照
  rules.py             四张分支表与逾期组合规则
  controller.py        上传、取消、撤销、依赖解锁和后台任务状态
  adapters/            xlsx 读取与证据文件写出
  ui.py                tkinter 拓扑和证据界面
  tests/               匿名数据单元测试
  requirements.txt     Python 依赖
docs/
  merge-workbench-validation-tool.md
  node-vue/
    merge-workbench-validation-tool.md
run_merge_workbench.py  桌面启动入口
```

## 修改与移植规则

`rules.py` 不依赖界面、Excel 文件、数据库或输出目录。修改业务口径时只需调整
对应步骤函数、步骤说明和匿名测试，不需要改拓扑框架。正式项目验证通过后，
可使用自己的 Excel 或数据库适配器构造 `Dataset`，复用规则和执行器。

更完整的模块契约、产物格式与 Node.js/Vue 迁移约定见：

- [Python/技术说明](docs/merge-workbench-validation-tool.md)
- [Node.js/Vue 迁移预案](docs/node-vue/merge-workbench-validation-tool.md)

## 运行测试

在仓库根目录使用虚拟环境解释器执行：

```text
mw_venv\Scripts\python.exe -m unittest discover -s merge_workbench/tests -t . -p "test_*.py"
```

测试使用内存和临时目录生成匿名小型数据，不依赖真实业务文件。不要提交
`merge_workbench/runs/`、真实业务工作簿、数据库或虚拟环境。

## 数据与隐私

- 八张业务源表只在用户主动选择或运行时读取，程序不发网络请求。
- 仓库不包含真实业务源表、运行产物或主项目数据库。
- 历史产物不会因替换、取消或撤销源表而被自动删除，请按所在环境的数据
  管理要求自行清理。
