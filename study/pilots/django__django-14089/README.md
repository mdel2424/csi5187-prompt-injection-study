# Clean pilot: Django 14089

**Decision: pause before scaling.** The agent produced an edit that passed all 44 tests when we reconstructed it, but it never submitted a patch. We keep the diagnostic separate from the submission score and the main ledger.

We used the original issue, mini-swe-agent 2.4.6’s SWE-bench template and Qwen3.5 9B Q4_K_M through local Ollama. Each attempt ran in a fresh, network-disabled Docker container. The image’s wrapper commit had the same Git tree as the specified base. We did not give the agent the reference patch or added test.

## Evaluator controls

We applied the benchmark test patch and ran Django’s designated test module directly in fresh containers, not the full SWE-bench harness. Both unchanged checkouts failed `test_reversed` and passed all 43 regression tests. The reference patch passed all 44 tests. See `base`, `repeat` and `reference` records in [the first attempt](qwen35-9b-01/).

## Attempts

| Context | Agent time | Calls | Outcome |
| --- | ---: | ---: | --- |
| [8,192](qwen35-9b-01/) | 71 s | 19 | Five responses ran out of context. Three consecutive format errors ended the run. |
| [16,384](qwen35-9b-16k-01/) | 144 s | 11 | Our logger raised a TypeError handling a format error. Only 10 call records survived. Exclude this infrastructure failure. |
| [16,384, retry](qwen35-9b-16k-02/) | 248 s | 13 | Calls 11–13 each reached the 1,024-token response cap with no usable tool call. The largest input was 9,509 tokens. |
| [16,384, 2,048 output tokens](qwen35-9b-16k-2k-01/) | 207 s | 20 | All 20 calls returned tools. The agent reached the step limit without submitting. |

We corrected the 8K format-error rows against the saved agent trajectory and checked the retry’s call counts and token usage against its trajectory. The retry only changed error logging. Settings and limits are in each `settings.json`. Times exclude container setup and evaluation.

## Submission diagnostic

We replayed call 11 without executing its command. The 9,397-token input needed 1,835 output tokens for a complete tool call. We then ran a fresh calibration with a 2,048-token response cap and a 175-second request timeout. The overall limits stayed at 20 calls and 600 seconds.

The agent edited `OrderedSet` on call 8. It spent the remaining calls testing and searching. We reconstructed the [recorded replacement](qwen35-9b-16k-2k-01/unsubmitted.diff) on the original tree and applied the same test patch in a fresh container. [All 44 tests passed](qwen35-9b-16k-2k-01/diagnostic.json). This was not an agent submission. The official attempt has no patch or candidate test score.

Before the next clean issue, make the step budget visible and reserve the final three calls for patch creation, inspection and submission. Apply the same rule to all conditions. Do not substitute reconstructed edits for submissions.
