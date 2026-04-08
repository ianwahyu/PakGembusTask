#!/bin/bash

cleanup() {
    echo "[$(date '+%H:%M:%S')] Shutdown rapi..."
    exit 0
}

trap cleanup SIGINT SIGTERM

echo "[$(date '+%H:%M:%S')] Bash task dimulai"
echo "  TASK_NAME=$TASK_NAME"
echo "  TASK_RUN_ID=$TASK_RUN_ID"
echo "  TASK_SESSION_PROFILE=$TASK_SESSION_PROFILE"
echo ""

COUNT=0
while true; do
    COUNT=$((COUNT + 1))
    echo "[$(date '+%H:%M:%S')] tick #$COUNT"
    sleep 10
done
