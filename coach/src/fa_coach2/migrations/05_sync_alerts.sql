-- When the one "resolved" line of an alert was handed out (alerts.due_messages).
ALTER TABLE alerts ADD COLUMN resolved_sent_at TEXT;
