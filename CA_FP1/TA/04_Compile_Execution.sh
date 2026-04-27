#!/bin/bash

set -u
set -o pipefail

STATUS_CSV="/workspace/FP1/outcome/fp1_submission_status.csv"
SRC_DIR="/workspace/SystemC/test_tool"
BUILD_DIR="${SRC_DIR}/build"
OUTCOME_DIR="/workspace/FP1/outcome"
SUBMISSION_DIR="/workspace/FP1/submission_example"
SYSTEMC_INCLUDE_DIR="/workspace/SystemC/include"
TARGET_STUDENT_HW="${SYSTEMC_INCLUDE_DIR}/student_hw.h"
DRAM_JSON_DIR="/workspace/SystemC/DRAM_json"
PATTERN_INPUT_BIN="/workspace/TA/pattern/input_tensor.bin"
DRAM_INPUT_BIN="${DRAM_JSON_DIR}/input_tensor.bin"
SIM_OUTPUT_BIN="${DRAM_JSON_DIR}/output_tensor.bin"

if [ ! -f "$STATUS_CSV" ]; then
    echo "[ERROR] Status CSV not found: $STATUS_CSV"
    exit 1
fi

if [ ! -f "$PATTERN_INPUT_BIN" ]; then
    echo "[ERROR] Pattern input not found: $PATTERN_INPUT_BIN"
    exit 1
fi

mkdir -p "$DRAM_JSON_DIR"

tail -n +2 "$STATUS_CSV" | while IFS=',' read -r GROUP SUBMITTED NAMINGERROR; do
    # 去掉 CRLF 與前後空白
    GROUP=$(echo "$GROUP" | tr -d '\r' | xargs)
    SUBMITTED=$(echo "$SUBMITTED" | tr -d '\r' | xargs)
    NAMINGERROR=$(echo "$NAMINGERROR" | tr -d '\r' | xargs)

    # 空行就跳過
    if [ -z "$GROUP" ]; then
        continue
    fi

    # 只處理 Submitted = O
    if [ "$SUBMITTED" != "O" ]; then
        echo "[SKIP] $GROUP (Submitted=$SUBMITTED)"
        continue
    fi

    # 只處理 naming 正確者
    # 這裡先假設 NamingError = X 代表「沒有 naming error」
    if [ "$NAMINGERROR" != "X" ]; then
        echo "[SKIP] $GROUP (NamingError=$NAMINGERROR)"
        continue
    fi

    # 從 CA_FP1_G01 取出 01 -> 1
    if [[ "$GROUP" =~ ^CA_FP1_G([0-9]+)$ ]]; then
        GROUP_ID="${BASH_REMATCH[1]}"          # 例如 01
        GROUP_NUM=$((10#${BASH_REMATCH[1]}))   # 例如 1
    else
        echo "[SKIP] Invalid group name format: $GROUP"
        continue
    fi

    GROUP_OUT_DIR="${OUTCOME_DIR}/${GROUP}"
    mkdir -p "$GROUP_OUT_DIR"
    GROUP_OUTPUT_BIN="${GROUP_OUT_DIR}/output_tensor.bin"
    # 預先清空，避免沿用到舊結果造成誤判
    : > "$GROUP_OUTPUT_BIN"

    # 該組 student_hw 檔案路徑
    STUDENT_HW_SRC="${SUBMISSION_DIR}/${GROUP}/student_hw_G${GROUP_ID}.h"

    echo "========================================"
    echo "[INFO] Processing $GROUP"
    echo "[INFO] FP1_GROUP_NUM=$GROUP_NUM"
    echo "[INFO] Copying ${STUDENT_HW_SRC} -> ${TARGET_STUDENT_HW}"
    echo "[INFO] Syncing pattern input ${PATTERN_INPUT_BIN} -> ${DRAM_INPUT_BIN}"
    echo "[INFO] Resetting simulator state under ${DRAM_JSON_DIR}"
    echo "========================================"

    # 檢查 student_hw_Gxx.h 是否存在
    if [ ! -f "$STUDENT_HW_SRC" ]; then
        echo "[ERROR] student_hw file not found: $STUDENT_HW_SRC" | tee "${GROUP_OUT_DIR}/sim.log"
        continue
    fi

    # 複製成固定檔名 student_hw.h，讓 hw_config_selector.h 吃到這份
    cp "$STUDENT_HW_SRC" "$TARGET_STUDENT_HW"
    if [ $? -ne 0 ]; then
        echo "[ERROR] Failed to copy $STUDENT_HW_SRC to $TARGET_STUDENT_HW" | tee "${GROUP_OUT_DIR}/sim.log"
        continue
    fi

    cp "$PATTERN_INPUT_BIN" "$DRAM_INPUT_BIN"
    if [ $? -ne 0 ]; then
        echo "[ERROR] Failed to sync pattern input to $DRAM_INPUT_BIN" | tee "${GROUP_OUT_DIR}/sim.log"
        continue
    fi

    rm -f "${DRAM_JSON_DIR}"/Tcore*_state.bin "$SIM_OUTPUT_BIN"

    # 重新設定該組的 FP1_GROUP_NUM
    cmake -S "$SRC_DIR" -B "$BUILD_DIR" -DFP1_GROUP_NUM="$GROUP_NUM"
    if [ $? -ne 0 ]; then
        echo "[ERROR] CMake configure failed for $GROUP" | tee "${GROUP_OUT_DIR}/sim.log"
        continue
    fi

    # 編譯 main
    cmake --build "$BUILD_DIR" -j --target main
    if [ $? -ne 0 ]; then
        echo "[ERROR] Build failed for $GROUP" | tee "${GROUP_OUT_DIR}/sim.log"
        continue
    fi

    # 執行 simulator，輸出到該組的 sim.log
    (
        cd "$BUILD_DIR" || exit 1
        ./main 2>&1 | tee "${GROUP_OUT_DIR}/sim.log"
    )

    if [ $? -ne 0 ]; then
        echo "[ERROR] Run failed for $GROUP"
        continue
    fi

    if [ ! -f "$SIM_OUTPUT_BIN" ]; then
        echo "[ERROR] Simulator output not found: $SIM_OUTPUT_BIN" | tee -a "${GROUP_OUT_DIR}/sim.log"
        continue
    fi

    # MODE=2 時 simulator 會從 output_tensor.bin 開頭寫 10 維輸出
    if ! dd if="$SIM_OUTPUT_BIN" of="$GROUP_OUTPUT_BIN" bs=4 count=10 status=none; then
        echo "[ERROR] Failed to extract group output to: $GROUP_OUTPUT_BIN" | tee -a "${GROUP_OUT_DIR}/sim.log"
        continue
    fi

    echo "[DONE] $GROUP finished"
    echo
done
