#!/bin/bash

set -euo pipefail

OUTCOME_DIR="/workspace/FP1/outcome"

if [ ! -d "$OUTCOME_DIR" ]; then
    echo "[ERROR] Directory not found: $OUTCOME_DIR"
    exit 1
fi

echo "[INFO] Cleaning $OUTCOME_DIR ..."

find "$OUTCOME_DIR" -mindepth 1 -delete

echo "[INFO] Clean finished."