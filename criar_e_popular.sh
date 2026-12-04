#!/bin/bash
set -e
PYTHONPATH=. python3 data/criar_banco.py
PYTHONPATH=. python3 data/popular_banco.py