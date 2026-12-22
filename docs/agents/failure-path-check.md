# Failure-path check

One of the step-4 self-reviews ([`sdlc.md`](sdlc.md)): it looks for steps that fail, stop partway, run twice, get odd input, wait too long or clean up badly. Run it on the range the caller gives you, on the lines the diff adds, changes or removes and the functions they sit in. Report only; the caller fixes.

1. **List every step in the diff that can go wrong:** each read, write, publish and delete; each command and network call; each parse of data from outside the function; each wait or loop; each cleanup or signal handler; and each check that decides pass or fail. The list is done when every changed file, and every changed function, script, hook and CI step in it, has its steps on it, small ones included.
2. **Answer these for every step on the list**, from the code:
   - **It fails.** Is the error noticed at that step? What is left behind, and what does the next step or a later reader conclude from it?
   - **It stops partway.** The process is killed, cancelled, loses power or loses the reader of its output, just before or just after the step. What is left, and what puts it right?
   - **It happens twice, or alongside something else.** Two runs overlap, another process changes the data between two reads, or steps land in another order.
   - **It gets odd input.** Missing, empty, wrong type, very large, or valid but unusual: nested, quoted, or written in another allowed form. If two places read the same data, do both accept the same records?
   - **It waits.** Is the whole wait bounded by the clock, the pause and the last try included? Does the timeout message say what the last try saw, a failed probe included?
   - **It cleans up.** Does the cleanup undo all of what this run changed and nothing another process started since, and say so when it fails?
3. **Prove each answer that looks wrong:** run a small probe against the real code, outside the working tree, or trace the exact lines. Keep a finding only if you can name a concrete failing case. Probes use the repo's fakes and fixtures, never real cloud resources or this machine's system paths.
4. **Report** each finding as its location (`file:line`), the failing case, what goes wrong as a result, and whether you reproduced or traced it, most serious first. Then list the steps you found sound, one line each, so the caller can see what was covered.
