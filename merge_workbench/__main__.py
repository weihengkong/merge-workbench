# -*- coding: utf-8 -*-
"""python -m merge_workbench"""

import os

from .ui import run_app


if __name__ == "__main__":
    run_app(os.path.dirname(os.path.abspath(__file__)))
