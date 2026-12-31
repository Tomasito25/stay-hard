"""Permite ejecutar `python3 -m focus …` desde la carpeta del proyecto."""

import sys

from .cli import main

sys.exit(main())
