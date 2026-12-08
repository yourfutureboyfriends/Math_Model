# Continuous ML learning

The existing provider supervisor validates and archives incoming observations. The neural learning scheduler now checks every six hours, plus a startup check after three minutes. Keep the backend running; a browser alone does not run the scheduler.

`ML_ONLINE_ENABLED=1` enables provider supervision and `ML_AUTO_LEARN=1` enables research learning (both default on). Restart the backend after configuration or scheduler changes.

The learning fingerprint covers configured model inputs and matured labels. Unchanged fingerprints do not trigger another fit. Changed inputs can trigger a weekly refit; newly matured labels allow daily refits. Failed checks back off for 24 hours. Workers and existing model promotion policies remain unchanged.

The Continuous financial data & learning panel shows learning state, known outcomes, next eligible check, last completion, and the last 100 durable decision/completion events. Eligibility is a lower bound: the next scheduled invocation may occur later. Events are operational history, not evidence of prediction improvement.

A completed research refit does not establish improved accuracy. Revised macro history is not a full first-release archive. Existing research promotion gates and the separately governed autonomous runtime still determine serving. This change does not automatically promote a research checkpoint, change trading behavior, or implement arbitrary code rewriting.
