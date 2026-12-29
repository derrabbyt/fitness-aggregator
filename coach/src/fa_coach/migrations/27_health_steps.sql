-- Steps from the Apple Health export: the api sends a day's steps with the
-- steps during runs already left out, and how many it left out. Re-read the
-- whole MFP history once so past days get them too.
ALTER TABLE mfp_days ADD COLUMN run_steps_removed INTEGER NOT NULL DEFAULT 0;
UPDATE sync_state SET synced_through = NULL WHERE source = 'mfp';
