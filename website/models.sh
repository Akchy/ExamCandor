#!/bin/bash
# Keep the AI model running, one vLLM server on each GPU (ports 8000 and 8001). Stop with Ctrl+C.
# Not for use during checker/full_run.sh, which starts its own servers on the same ports.
export MODEL=${MODEL:-Qwen/Qwen3.6-35B-A3B-FP8} HF_HUB_OFFLINE=1 VLLM_NO_USAGE_STATS=1 CUDA_DEVICE_ORDER=PCI_BUS_ID
export PATH=$HOME/.venvs/vllm/bin:$PATH
for s in 0 1; do
  if (exec 3<> "/dev/tcp/127.0.0.1/800$s") 2> /dev/null; then echo "Port 800$s is in use. Is the full run still going?"; exit 1; fi
done
# Other programs use these GPUs too. Starting beside one would fail, or take the memory it needs.
if nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits | awk -F, '$1 > $2 * 0.08 {full = 1} END {exit !full}'; then
  echo "Another program is using a GPU."; exit 1
fi
# The worker sends this key with every request, so other accounts on this computer cannot use the model.
DATA=${EXAMCANDOR_DATA:-$(cd "$(dirname "$0")/.." && pwd)/data}
[ -s "$DATA/model.key" ] || (umask 077; mkdir -p "$DATA"; head -c 32 /dev/urandom | base64 | tr -d '/+=\n' > "$DATA/model.key")
VLLM_API_KEY=$(cat "$DATA/model.key"); export VLLM_API_KEY
[ ${#VLLM_API_KEY} -ge 32 ] || { echo "The key in $DATA/model.key could not be made or is too short."; exit 1; }
trap 'trap - TERM; kill 0' INT TERM EXIT
cd ~ || exit 1
for s in 0 1; do
  while true; do  # its log is dropped, because it can contain screen text
    CUDA_VISIBLE_DEVICES=$((1 - s)) vllm serve "$MODEL" --host 127.0.0.1 --port "800$s" --max-model-len 32768 \
      --gpu-memory-utilization 0.9 --limit-mm-per-prompt '{"image":16}' > /dev/null 2>&1
    echo "$(date '+%F %T') the server on port 800$s stopped, starting it again"; sleep 20
  done &
done
wait
