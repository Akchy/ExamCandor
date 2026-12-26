#!/bin/bash
# Check a whole exam on both GPUs, one vLLM server on each. Run the same command again to carry on.
#   setsid checker/full_run.sh RECORDINGS_DIR RUN_DIR > /dev/null 2>&1 &
# RUN_DIR gets the results and logs. STUDENT DATA: logs and results there contain names and screen text.
# RUN_DIR/status.log has counts only. `touch RUN_DIR/stop` ends it at the next check.
cd "$(dirname "$0")/.." || exit 1
umask 077
REC=$(realpath "$1"); mkdir -p "$2"; RUN=$(realpath "$2"); WORKERS=${WORKERS:-80}
exec 9> "$RUN/lock"; flock -n 9 || { echo "already running"; exit 1; }
export MODEL=${MODEL:-Qwen/Qwen3.6-35B-A3B-FP8}
export EXAMREVIEW_ENGINE=vllm EXAMREVIEW_MODEL=$MODEL EXAMREVIEW_RULE_MODEL=$MODEL EXAMREVIEW_DATA_DIR=$RUN
export EXAMREVIEW_VISION_HOSTS=http://127.0.0.1:8000,http://127.0.0.1:8001 OLLAMA_HOST=http://127.0.0.1:8000
say() { echo "$(date '+%F %T') $*" >> "$RUN/status.log"; }
PID=()
healthy() { curl -sf -m 20 "http://127.0.0.1:800$1/health" > /dev/null; }
serve() {  # the server with port 800$1, on the GPU that has that number the other way round: GPU 1 is 8000
  (cd ~; CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=$((1 - $1)) HF_HUB_OFFLINE=1 VLLM_NO_USAGE_STATS=1 \
    PATH=$HOME/.venvs/vllm/bin:$PATH exec vllm serve "$MODEL" --host 127.0.0.1 --port "800$1" --max-model-len 32768 \
    --gpu-memory-utilization 0.9 --limit-mm-per-prompt '{"image":16}' >> "$RUN/vllm-800$1.log" 2>&1 9>&-) &
  PID[$1]=$!
}
ensure() {
  for s in 0 1; do
    healthy $s && continue
    if [ -n "${PID[$s]}" ]; then kill "${PID[$s]}" 2> /dev/null; wait "${PID[$s]}" 2> /dev/null; sleep 20; fi
    say "starting server 800$s"; serve $s
  done
  for s in 0 1; do
    for _ in $(seq 180); do healthy $s && continue 2; sleep 5; done
    say "server 800$s did not start"; return 1
  done
}
finish() { [ -n "$EXAM" ] && kill "$EXAM" 2> /dev/null; kill "${PID[@]}" 2> /dev/null; wait; say "servers stopped"; }
trap finish EXIT
trap 'exit 1' INT TERM
rm -f "$RUN/stop"
for try in $(seq 20); do
  ensure || continue
  target=$(ls "$RUN/exams" 2> /dev/null | head -1); target=${target:-$REC}
  say "attempt $try"
  PYTHONPATH=checker PYTHONUNBUFFERED=1 .venv/bin/python -m examreview.cli exam "$target" --name full-run --workers "$WORKERS" >> "$RUN/run.log" 2>&1 9>&- &
  EXAM=$!
  while kill -0 $EXAM 2> /dev/null; do
    sleep 10
    if [ -e "$RUN/stop" ]; then say "stop asked"; exit 0; fi
    for s in 0 1; do  # the other server carries on alone meanwhile
      kill -0 "${PID[$s]}" 2> /dev/null || { say "server 800$s died, starting it again"; sleep 20; serve $s; }
    done
  done
  wait $EXAM; EXAM=
  state=$(.venv/bin/python -c "import json,glob,sys; print(json.load(open(glob.glob(sys.argv[1]+'/exams/*/exam.json')[0]))['status'])" "$RUN")
  say "attempt $try ended: $state"
  [ "$state" = completed ] && break
done
