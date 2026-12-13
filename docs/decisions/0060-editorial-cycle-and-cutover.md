# ADR 0060 — Install bounded cycle and one-shot public cutover

The host cron can explicitly enable the editorial pilot using a protected
marker. Serialize against downstream analysis, backups and other editorial
cycles; use a time limit and low disk guard. Challenge recent passing drafts
before and after generating, with at most four paid reservations per cycle
and the existing six per UTC day. The additional provider pass is separate
but uses the same configured model.

A separate one-shot cutover marker allows the shared backend/frontend
switch to be activated only when at least three currently authorized
releases exist and the live public API and homepage validate after recreate.
Use existing images, not a new build, preserve a mode-600 environment
backup, restore the previous environment on failure, and require operator
inspection before retrying a failed cutover. No automatic raw-news fallback
after a successful cutover. This is a conservative launch operational
threshold, not a claim of full semantic calibration.
