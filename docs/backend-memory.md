# Backend memory on the Mac mini

The optional [mini override](../docker-compose.mini.yml) runs one API process
with its existing durable worker thread. The standard production configuration
continues to run a separate worker. Both variants defer importing spaCy until
needed, exclude unused pipeline components, retain the two most recently used
preprocessing pipelines per service and share a locked German parser for grammar
and alignment within a process. The German preprocessing tokenizer still has
its own semicolon rules.

## Results

Baseline commit `e0492bc`, Apple Silicon, macOS 27.3.1, Python 3.14.7.
Each cell is the median across three fresh runs in MiB.

| Checkpoint | Original split | Optimized split | Mini embedded |
|---|---:|---:|---:|
| Idle | 459.8 | 385.3 | 204.7 |
| German with grammar | 788.4 | 738.8 | 554.8 |
| After all five languages | 1107.8 | 870.1 | 694.8 |
| Second repeat of German | 1108.5 | 908.0 | 728.5 |
| Sampled peak | 1108.5 | 940.8 | 757.8 |

The benchmark measures resident memory of the native Python processes using
`ps` every 100 ms during imports and at each checkpoint. Summed RSS can count
shared pages twice and sampling can miss short spikes. It excludes Docker,
the VM, PostgreSQL, browser, frontend server and tunnel. TestClient runs in
the API process. These figures should not be used as a hard VM memory limit.

Each run imports seven synthetic texts of twelve paragraphs each through
FastAPI, runs durable jobs against a disposable SQLite database, reads the
results through the API and computes German grammar evidence. The sequence
is German, English, French, Italian, Spanish, German, German. Provider keys
are cleared. Optional online enrichment can report unavailable providers
during this test. No live provider output or cost is measured.

The separate worker processes queued jobs immediately on request from the
benchmark. The embedded worker uses its normal poll interval of one second.
Reloading an evicted language costs extra time and collection runs on eviction.
The embedded mode couples API and background job restarts. Use the default
split setup for independent scaling or restart control.

## Reproduction

From the repository root, with the locked project environment restored, run
each command three times with a new process per run.

```sh
.venv/bin/python scripts/benchmark_memory.py
.venv/bin/python scripts/benchmark_memory.py --embedded
```

For the baseline, copy the same benchmark script into the scripts directory
of a clean checkout of `e0492bc` and run the first command from that checkout
using the same Python environment. Compare the JSON lines by stage. The
`output` digest covers original paragraphs, top words and grammar evidence.
All seven digests matched across the three configurations in every run.
For deployment instructions see [Mac mini hosting](mac-mini-deploy.md).
