# Run the local experiment on Windows

Use Windows x64 with a Vulkan graphics driver, Python 3.11 or later, and uv. The launcher prefers an NVIDIA GeForce RTX 5070. Otherwise, it selects the discrete Vulkan GPU with the most free memory. To override that choice, pass a llama.cpp device name such as `-Device Vulkan0`. [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

Run this command from the repository root.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 -Out .\runs\qwen3-4b
```

The first run downloads approximately 2.5 GB. Allow time for the transfer. If the Hugging Face download stalls, the launcher resumes it from Qwen's ModelScope mirror. It verifies both artifacts by SHA-256 and caches them under `.audit/runtime-cache` or the directory specified with `-CacheDir`.

The launcher starts llama.cpp on `127.0.0.1:18089`, verifies full GPU offload and the non-thinking chat template, runs the experiment, and stops its server. Use `-Suite demo` to run the original Thursday meeting request against the three demo calendars. Use the same `-Out` path to resume a compatible experiment. If port 18089 is busy, use `-Port` to select another local port.

The launcher prints the directory containing the llama.cpp logs and `runtime-metadata.json`. The manifest records the official Qwen3-4B Q4_K_M GGUF revision and SHA-256, the llama.cpp release and binary SHA-256, and the GPU, offloaded layers, and context settings. [Qwen model file](https://huggingface.co/Qwen/Qwen3-4B-GGUF/blob/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf) · [llama.cpp b12758 release](https://github.com/ggml-org/llama.cpp/releases/tag/b12758)

To leave the verified endpoint running for another local client, use `-ServerOnly` in place of `-Out`. The model alias is `qwen3-4b-q4`. Press Ctrl+C in the launcher to stop the server.
