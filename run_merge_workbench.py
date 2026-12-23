# -*- coding: utf-8 -*-
"""启动独立拼表验证工作台：python run_merge_workbench.py"""

import os

from merge_workbench.ui import run_app


if __name__ == "__main__":
    run_app(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "merge_workbench"))
