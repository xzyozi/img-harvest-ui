"""エントリーポイント。`uv run python -m app.main` で起動する。"""

import logging
import tkinter as tk

from app.storage.settings import load_settings
from app.ui.main_window import MainWindow


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = tk.Tk()
    MainWindow(root, load_settings())
    root.mainloop()


if __name__ == "__main__":
    main()
