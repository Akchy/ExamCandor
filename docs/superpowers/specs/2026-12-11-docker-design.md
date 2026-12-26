# Docker: design

Approved by the user on 11 December 2026 and built, but not used so far: the GPU server had no Docker (`docs/docker.md`).

**Why.** The project moves to a temporary GPU server, where the models are compared. It must run in Docker.

**Approaches.** (1) Two containers under Docker Compose, scripts and model server: **chosen**, because each
can change without the other. (2) One container: rebuilt for every model change. (3) Only the scripts in
Docker: vLLM would still be installed by hand.

**What is built**

- Scripts container: `testset`, `run`, `score` and the tests. Not `watch-site`.
- Model container: vLLM by default, Ollama as an option. The model is chosen in one settings file.
- `run --engine vllm`. Ollama stays the default on this machine.
- Short setup guide.

**Must hold**

- Recordings are never built into an image. `data/` is attached when the container runs.
- Models are downloaded first. After that, neither container has internet access, and no port is open to
  other machines.
- Nothing here touches this machine's Ollama or EH_VLA.

**Not included.** Copying recordings: the user has not yet said whether they may leave this machine.
vLLM can only be fully tested on the new server.
